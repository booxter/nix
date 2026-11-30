package materialize

import (
	"bytes"
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"os"
	"os/exec"
	"path/filepath"
	"sort"
	"strings"

	"github.com/booxter/nix-config/media-repair/internal/fileidentity"
)

var (
	errArchiveListing   = errors.New("invalid archive listing")
	errArchiveExtract   = errors.New("archive extraction failed")
	errArchiveContent   = errors.New("invalid extracted archive content")
	errArchiveEncrypted = errors.New("encrypted archive")
)

const maximumArchiveListingBytes = 8 << 20

type ExternalArchiveExtractor struct {
	lsar string
	unar string
}

func NewArchiveExtractor(lsar, unar string) (*ExternalArchiveExtractor, error) {
	for name, executable := range map[string]string{"lsar": lsar, "unar": unar} {
		if executable == "" || !filepath.IsAbs(executable) || filepath.Clean(executable) != executable {
			return nil, fmt.Errorf("%s executable must be an absolute clean path", name)
		}
	}
	return &ExternalArchiveExtractor{lsar: lsar, unar: unar}, nil
}

type archiveListing struct {
	FormatVersion int            `json:"lsarFormatVersion"`
	Contents      []archiveEntry `json:"lsarContents"`
}

type archiveEntry struct {
	FileName    string      `json:"XADFileName"`
	FileSize    *int64      `json:"XADFileSize"`
	IsDirectory archiveFlag `json:"XADIsDirectory"`
	IsLink      archiveFlag `json:"XADIsLink"`
	IsEncrypted archiveFlag `json:"XADIsEncrypted"`
}

// lsar emits these flags as either JSON booleans or the numbers 0 and 1,
// depending on the archive parser. Reject other values rather than guessing.
type archiveFlag bool

func (flag *archiveFlag) UnmarshalJSON(data []byte) error {
	switch string(bytes.TrimSpace(data)) {
	case "true", "1":
		*flag = true
	case "false", "0":
		*flag = false
	default:
		return fmt.Errorf("invalid archive flag")
	}
	return nil
}

func (extractor *ExternalArchiveExtractor) Extract(
	ctx context.Context,
	archive *os.File,
	destination string,
) error {
	if extractor == nil || archive == nil || destination == "" {
		return errArchiveExtract
	}
	listingData, err := runArchiveCommand(
		ctx, extractor.lsar, archive, maximumArchiveListingBytes, "-j", "-nr",
	)
	if err != nil {
		return fmt.Errorf("%w: %v", errArchiveListing, err)
	}
	if err := validateArchiveListing(listingData); err != nil {
		return err
	}
	if _, err := runArchiveCommand(
		ctx, extractor.unar, archive, 64<<10,
		"-q", "-D", "-s", "-nr", "-o", destination,
	); err != nil {
		return fmt.Errorf("%w: %v", errArchiveExtract, err)
	}
	return nil
}

func runArchiveCommand(
	ctx context.Context,
	executable string,
	archive *os.File,
	maximumOutput int64,
	arguments ...string,
) ([]byte, error) {
	if _, err := archive.Seek(0, io.SeekStart); err != nil {
		return nil, err
	}
	arguments = append(arguments, "/proc/self/fd/3")
	command := exec.CommandContext(ctx, executable, arguments...)
	command.ExtraFiles = []*os.File{archive}
	var output bytes.Buffer
	stdout := &limitWriter{target: &output, remaining: maximumOutput}
	command.Stdout = stdout
	var stderr bytes.Buffer
	command.Stderr = &limitWriter{target: &stderr, remaining: 64<<10 - 1}
	if err := command.Run(); err != nil {
		return nil, fmt.Errorf("%w: %s", err, strings.TrimSpace(stderr.String()))
	}
	if stdout.exceeded {
		return nil, fmt.Errorf("command output exceeds limit")
	}
	return output.Bytes(), nil
}

type limitWriter struct {
	target    io.Writer
	remaining int64
	exceeded  bool
}

func (writer *limitWriter) Write(data []byte) (int, error) {
	if writer.target == nil {
		writer.target = io.Discard
	}
	if writer.remaining <= 0 {
		writer.exceeded = true
		return len(data), nil
	}
	writable := min(int64(len(data)), writer.remaining)
	_, _ = writer.target.Write(data[:writable])
	writer.remaining -= writable
	if writable != int64(len(data)) {
		writer.exceeded = true
	}
	return len(data), nil
}

func validateArchiveListing(data []byte) error {
	var listing archiveListing
	// lsar intentionally exposes format-specific keys. Decode once into a loose
	// envelope, then strictly validate the fields that define extraction safety.
	var envelope struct {
		FormatVersion int               `json:"lsarFormatVersion"`
		Contents      []json.RawMessage `json:"lsarContents"`
	}
	if err := json.Unmarshal(data, &envelope); err != nil {
		return fmt.Errorf("%w: %v", errArchiveListing, err)
	}
	listing.FormatVersion = envelope.FormatVersion
	listing.Contents = make([]archiveEntry, len(envelope.Contents))
	for index, raw := range envelope.Contents {
		if err := json.Unmarshal(raw, &listing.Contents[index]); err != nil {
			return fmt.Errorf("%w: entry %d: %v", errArchiveListing, index, err)
		}
	}
	if listing.FormatVersion != 2 || len(listing.Contents) == 0 ||
		len(listing.Contents) > maximumEntries {
		return errArchiveListing
	}
	seen := make(map[string]struct{}, len(listing.Contents))
	var total int64
	for _, entry := range listing.Contents {
		name, err := safeArchiveName(entry.FileName, bool(entry.IsDirectory))
		if err != nil {
			return fmt.Errorf("%w: %v", errArchiveListing, err)
		}
		if _, duplicate := seen[name]; duplicate {
			return fmt.Errorf("%w: duplicate path", errArchiveListing)
		}
		seen[name] = struct{}{}
		if entry.IsEncrypted {
			return errArchiveEncrypted
		}
		if entry.IsLink {
			return fmt.Errorf("%w: link entry", errArchiveListing)
		}
		if entry.IsDirectory {
			continue
		}
		if entry.FileSize == nil || *entry.FileSize < 0 || *entry.FileSize > maximumFileBytes ||
			total > maximumTotalBytes-*entry.FileSize {
			return fmt.Errorf("%w: expansion exceeds limits", errArchiveListing)
		}
		total += *entry.FileSize
	}
	return nil
}

func collectExtractedFiles(
	ctx context.Context,
	quarantine string,
	workspacePath string,
	workspaceComponents []string,
	groupID int,
) ([]Artifact, error) {
	artifacts := make([]Artifact, 0)
	entries := 0
	var total int64
	err := filepath.WalkDir(quarantine, func(path string, entry os.DirEntry, walkErr error) error {
		if walkErr != nil {
			return walkErr
		}
		if err := ctx.Err(); err != nil {
			return err
		}
		if path == quarantine {
			return nil
		}
		entries++
		if entries > maximumEntries {
			return errArchiveContent
		}
		relative, err := filepath.Rel(quarantine, path)
		if err != nil {
			return errArchiveContent
		}
		name, err := safeArchiveName(filepath.ToSlash(relative), entry.IsDir())
		if err != nil {
			return fmt.Errorf("%w: %v", errArchiveContent, err)
		}
		info, err := entry.Info()
		if err != nil {
			return fmt.Errorf("%w: %v", errArchiveContent, err)
		}
		if info.Mode()&os.ModeSymlink != 0 || (!info.IsDir() && !info.Mode().IsRegular()) {
			return errArchiveContent
		}
		if info.IsDir() {
			return ensureWorkspaceDirectory(filepath.Join(workspacePath, filepath.FromSlash(name)), groupID)
		}
		if info.Size() < 0 || info.Size() > maximumFileBytes || total > maximumTotalBytes-info.Size() {
			return errArchiveContent
		}
		total += info.Size()
		artifact, err := copyExtractedFile(
			path, workspacePath, workspaceComponents, name, info.Size(), groupID,
		)
		if err != nil {
			return err
		}
		artifacts = append(artifacts, artifact)
		return nil
	})
	if err != nil {
		return nil, err
	}
	if len(artifacts) == 0 {
		return nil, fmt.Errorf("%w: no files", errArchiveContent)
	}
	sort.Slice(artifacts, func(left, right int) bool {
		return artifacts[left].RelativePath < artifacts[right].RelativePath
	})
	return artifacts, nil
}

func (executor *Executor) extractExternalArchive(ctx context.Context, archive *os.File, w workspace) ([]Artifact, error) {
	// Keep untrusted extraction outside its destination tree so a member name
	// cannot overlap the directory being walked while it is copied.
	quarantine, err := os.MkdirTemp(filepath.Dir(w.partial), ".archive-extract-")
	if err != nil {
		return nil, fmt.Errorf("%w: %v", errWorkspace, err)
	}
	defer os.RemoveAll(quarantine)
	if err := executor.archives.Extract(ctx, archive, quarantine); err != nil {
		return nil, err
	}
	artifacts, err := collectExtractedFiles(ctx, quarantine, w.partial, w.components, w.group)
	if err != nil {
		return nil, err
	}
	if err := os.RemoveAll(quarantine); err != nil {
		return nil, fmt.Errorf("%w: %v", errWorkspace, err)
	}
	return artifacts, nil
}

func copyExtractedFile(
	sourcePath string,
	workspacePath string,
	workspaceComponents []string,
	name string,
	size int64,
	groupID int,
) (Artifact, error) {
	input, err := os.Open(sourcePath)
	if err != nil {
		return Artifact{}, err
	}
	defer input.Close()
	source := directoryFile{
		relative: name,
		snapshot: fileSnapshot(size),
	}
	return copyDirectoryFile(input, workspacePath, workspaceComponents, source, groupID)
}

func fileSnapshot(size int64) fileidentity.Snapshot {
	return fileidentity.Snapshot{SizeBytes: size}
}
