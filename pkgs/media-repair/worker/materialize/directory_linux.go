package materialize

import (
	"context"
	"crypto/sha256"
	"encoding/hex"
	"errors"
	"fmt"
	"io"
	"os"
	"path"
	"path/filepath"
	"slices"
	"sort"
	"strings"

	"github.com/booxter/nix-config/media-repair/internal/fileidentity"
	"github.com/booxter/nix-config/media-repair/worker/cuesheet"
	"github.com/booxter/nix-config/media-repair/worker/mediaevidence"
	"golang.org/x/sys/unix"
)

var (
	errNoSupportedAudio   = errors.New("source contains no supported audio")
	errDirectoryRead      = errors.New("read source directory")
	errDirectoryEntry     = errors.New("invalid source directory entry")
	errDirectorySymlink   = errors.New("source directory contains a symbolic link")
	errDirectorySpecial   = errors.New("source directory contains a special file")
	errDirectoryLimit     = errors.New("source directory exceeds limits")
	errDirectoryEntryInfo = errors.New("read source directory entry metadata")
	errDirectoryCopy      = errors.New("copy directory audio")
	errDirectoryProbe     = errors.New("probe directory audio")
	errDirectoryChanged   = errors.New("source directory changed")
	errDirectoryCue       = errors.New("invalid cue-backed audio image")
)

type directorySource struct {
	files       []directoryFile
	cueFiles    []directoryFile
	cue         *cuePlan
	fingerprint string
	bytes       int64
}

type cuePlan struct {
	images []imageSplit
	tracks map[string]cuesheet.TrackFile
}

type imageSplit struct {
	plan      cuesheet.Plan
	image     directoryFile
	directory string
}

type directoryFile struct {
	components []string
	relative   string
	snapshot   fileidentity.Snapshot
}

// Lidarr recognizes WavPack as .wv. Keep the original name for source and CUE lookups.
func (file directoryFile) workspaceName() string {
	ext := path.Ext(file.relative)
	if !strings.EqualFold(ext, ".wvp") {
		return file.relative
	}
	name := strings.TrimSuffix(file.relative, ext)
	if strings.EqualFold(path.Ext(name), ".wv") {
		return name
	}
	return name + ".wv"
}

func (executor *Executor) ExecuteDirectory(ctx context.Context, request Request) Response {
	if request.Operation != OperationMaterializeDirectory {
		return request.fail("invalid_operation")
	}
	if err := ctx.Err(); err != nil {
		return request.fail("timeout")
	}
	source, err := executor.scanDirectory(ctx, request.RootID, request.SourceComponents, request.SelectedFiles)
	if err != nil {
		return request.fail(reasonForDirectoryError(err))
	}
	rootPath, err := executor.files.Path(request.RootID)
	if err != nil {
		return request.fail(reasonForDirectoryError(err))
	}
	w, cached, err := openWorkspace(ctx, rootPath, request, source.fingerprint)
	if err != nil {
		return request.fail("workspace_error")
	}
	if cached != nil {
		return Response{Status: "ok", Success: cached}
	}
	artifacts, err := executor.copyAndProbeDirectory(
		ctx, request, source, w.partial, w.components, w.group,
	)
	if err != nil {
		_ = os.RemoveAll(w.partial)
		return request.fail(reasonForDirectoryError(err))
	}
	current, err := executor.scanDirectory(ctx, request.RootID, request.SourceComponents, request.SelectedFiles)
	if err != nil || current.fingerprint != source.fingerprint {
		_ = os.RemoveAll(w.partial)
		if err == nil {
			err = errDirectoryChanged
		} else {
			err = fmt.Errorf("%w: %v", errDirectoryChanged, err)
		}
		return request.fail(reasonForDirectoryError(err))
	}
	return w.publish(request, source.fingerprint, artifacts)
}

func (executor *Executor) scanDirectory(
	ctx context.Context,
	rootID string,
	sourceComponents []string,
	selectedFiles []string,
) (directorySource, error) {
	result := directorySource{}
	selection := make(map[string]bool, len(selectedFiles))
	for _, name := range selectedFiles {
		selection[name] = false
	}
	entries := 0
	var visit func([]string, []string) error
	visit = func(absoluteComponents, relativeComponents []string) (visitErr error) {
		if err := ctx.Err(); err != nil {
			return err
		}
		directory, err := executor.files.OpenDirectory(rootID, absoluteComponents)
		if err != nil {
			return err
		}
		defer func() {
			if err := directory.Close(); err != nil {
				visitErr = errors.Join(visitErr, fmt.Errorf("%w: %v", errDirectoryRead, err))
			}
		}()
		children, err := directory.ReadDir(-1)
		if err != nil {
			return fmt.Errorf("%w: %v", errDirectoryRead, err)
		}
		sort.Slice(children, func(left, right int) bool {
			return children[left].Name() < children[right].Name()
		})
		for _, child := range children {
			entries++
			if entries > maximumEntries {
				return errDirectoryLimit
			}
			name := child.Name()
			if name == "" || name == "." || name == ".." ||
				strings.ContainsAny(name, "/\x00") || len(name) > 255 {
				return errDirectoryEntry
			}
			var stat unix.Stat_t
			if err := unix.Fstatat(
				int(directory.Fd()), name, &stat, unix.AT_SYMLINK_NOFOLLOW,
			); err != nil {
				return fmt.Errorf("%w: %v", errDirectoryEntryInfo, err)
			}
			absolute := appendCopy(absoluteComponents, name)
			relative := appendCopy(relativeComponents, name)
			fileType := stat.Mode & unix.S_IFMT
			if fileType == unix.S_IFDIR {
				if _, err := safeArchiveName(name, false); err != nil {
					return errDirectoryEntry
				}
				if len(relative) > 64 {
					return errDirectoryLimit
				}
				if err := visit(absolute, relative); err != nil {
					return err
				}
				continue
			}
			if fileType == unix.S_IFLNK {
				return errDirectorySymlink
			}
			if fileType != unix.S_IFREG {
				return errDirectorySpecial
			}
			if selectedFiles != nil {
				path := strings.Join(relative, "/")
				if _, selected := selection[path]; !selected {
					continue
				}
				selection[path] = true
			}
			_, audio := audioExtensions[strings.ToLower(filepath.Ext(name))]
			isCue := cueCandidate(name)
			if !audio && !isCue {
				continue
			}
			if _, err := safeArchiveName(name, false); err != nil {
				return errDirectoryEntry
			}
			maximumBytes := int64(maximumFileBytes)
			if isCue {
				maximumBytes = cuesheet.MaximumBytes
			}
			if stat.Size <= 0 || stat.Size > maximumBytes ||
				result.bytes > maximumTotalBytes-stat.Size {
				return errDirectoryLimit
			}
			snapshot := fileidentity.Snapshot{
				Device: uint64(stat.Dev), Inode: stat.Ino, SizeBytes: stat.Size,
				MTimeNS: stat.Mtim.Sec*1_000_000_000 + stat.Mtim.Nsec,
			}
			result.bytes += stat.Size
			observed := directoryFile{
				components: absolute,
				relative:   strings.Join(relative, "/"),
				snapshot:   snapshot,
			}
			if audio {
				result.files = append(result.files, observed)
			} else {
				result.cueFiles = append(result.cueFiles, observed)
			}
		}
		return nil
	}
	if err := visit(sourceComponents, nil); err != nil {
		return directorySource{}, err
	}
	for _, found := range selection {
		if !found {
			return directorySource{}, errDirectoryChanged
		}
	}
	if len(result.files) == 0 {
		return directorySource{}, errNoSupportedAudio
	}
	plan, err := executor.readCuePlan(ctx, rootID, result.files, result.cueFiles)
	if err != nil {
		return directorySource{}, err
	}
	result.cue = plan
	result.fingerprint = directoryFingerprint(
		append(append([]directoryFile(nil), result.files...), result.cueFiles...),
	)
	if plan != nil && len(plan.images) > 0 {
		// Rebuild cached splits when their manifest format changes.
		sum := sha256.Sum256([]byte("cue-split/v2\x00" + result.fingerprint))
		result.fingerprint = "sha256:" + hex.EncodeToString(sum[:])
	}
	return result, nil
}

func cueCandidate(name string) bool {
	lower := strings.ToLower(name)
	return strings.HasSuffix(lower, ".cue") || strings.HasSuffix(lower, ".cue.txt")
}

func (executor *Executor) readCuePlan(
	ctx context.Context,
	rootID string,
	audioFiles []directoryFile,
	cueFiles []directoryFile,
) (*cuePlan, error) {
	if len(cueFiles) == 0 {
		return executor.readEmbeddedCuePlan(ctx, rootID, audioFiles)
	}
	if executor.cue == nil {
		return nil, fmt.Errorf("%w: cue handling is unavailable", errDirectoryCue)
	}
	var sheets []imageSheet
	for _, cueFile := range cueFiles {
		if err := ctx.Err(); err != nil {
			return nil, err
		}
		input, err := executor.files.Open(
			rootID, cueFile.components, cueFile.snapshot.StrictFingerprint(),
		)
		if err != nil {
			return nil, fmt.Errorf("%w: %v", errDirectoryCue, err)
		}
		plan, inspectErr := executor.cue.Inspect(ctx, input)
		verifyErr := executor.files.Verify(input, cueFile.snapshot.StrictFingerprint())
		closeErr := input.Close()
		if verifyErr != nil || closeErr != nil {
			return nil, fmt.Errorf(
				"%w: %v", errDirectoryCue, errors.Join(inspectErr, verifyErr, closeErr),
			)
		}
		optional := strings.HasSuffix(strings.ToLower(cueFile.relative), ".cue.txt")
		if inspectErr != nil {
			if optional {
				continue
			}
			// Existing audio files can be assessed individually when their only
			// sidecar cannot describe whole tracks. No cue tags or boundaries
			// enter that case; missing tools and file access failures still block.
			unusableSidecar := errors.Is(inspectErr, cuesheet.ErrParserRejected) ||
				errors.Is(inspectErr, cuesheet.ErrUnsupportedLayout)
			if len(cueFiles) == 1 && len(audioFiles) > 1 && unusableSidecar {
				return nil, nil
			}
			return nil, fmt.Errorf("%w: %v", errDirectoryCue, inspectErr)
		}
		if optional && len(plan.Files) > 0 && len(audioFiles) > 1 {
			// Dummy sidecars can retain filenames from before a rename.
			// Discard unusable whole-track mappings before applying cue tags.
			if _, err := matchCue(plan, cueFile.relative, audioFiles); err != nil {
				continue
			}
		}
		sheets = append(sheets, imageSheet{cueFile.relative, plan})
	}

	sheets, err := uniqueImageSheets(sheets, audioFiles)
	if err != nil {
		return nil, err
	}

	switch len(sheets) {
	case 0:
		return nil, nil
	case 1:
		return matchCue(sheets[0].plan, sheets[0].path, audioFiles)
	default:
		return matchDiscs(sheets, audioFiles)
	}
}

func matchCue(plan cuesheet.Plan, sheet string, audio []directoryFile) (*cuePlan, error) {
	if len(plan.Files) == 0 {
		if len(audio) != 1 {
			return nil, fmt.Errorf("%w: ambiguous image source", errDirectoryCue)
		}
		return &cuePlan{images: []imageSplit{{plan: plan, image: audio[0]}}}, nil
	}

	files := indexCueAudio(audio)
	tracks := make(map[string]cuesheet.TrackFile, len(plan.Files))
	for _, track := range plan.Files {
		name := strings.ReplaceAll(track.Name, "\\", "/")
		if !filepath.IsLocal(name) || path.Clean(name) != name {
			return nil, fmt.Errorf("%w: invalid file reference", errDirectoryCue)
		}
		file, found := files.resolve(path.Join(path.Dir(sheet), name))
		if !found {
			return nil, fmt.Errorf("%w: unmatched audio file", errDirectoryCue)
		}
		if _, exists := tracks[file.relative]; exists {
			return nil, fmt.Errorf("%w: repeated file reference", errDirectoryCue)
		}
		tracks[file.relative] = track
	}
	if len(tracks) != len(audio) {
		return nil, fmt.Errorf("%w: file count mismatch", errDirectoryCue)
	}
	return &cuePlan{tracks: tracks}, nil
}

func (executor *Executor) readEmbeddedCuePlan(
	ctx context.Context,
	rootID string,
	audioFiles []directoryFile,
) (*cuePlan, error) {
	if len(audioFiles) != 1 {
		return nil, nil
	}
	extension := strings.ToLower(filepath.Ext(audioFiles[0].relative))
	if extension != ".wv" && extension != ".wvp" {
		return nil, nil
	}
	if executor.cue == nil {
		return nil, fmt.Errorf("%w: cue handling is unavailable", errDirectoryCue)
	}
	image := audioFiles[0]
	input, err := executor.files.Open(rootID, image.components, image.snapshot.StrictFingerprint())
	if err != nil {
		return nil, fmt.Errorf("%w: %v", errDirectoryCue, err)
	}
	plan, found, inspectErr := executor.cue.InspectEmbedded(ctx, input)
	verifyErr := executor.files.Verify(input, image.snapshot.StrictFingerprint())
	closeErr := input.Close()
	if inspectErr != nil || verifyErr != nil || closeErr != nil {
		return nil, fmt.Errorf(
			"%w: %v", errDirectoryCue, errors.Join(inspectErr, verifyErr, closeErr),
		)
	}
	if !found {
		return nil, nil
	}
	if len(plan.Files) == 1 {
		// An embedded cue describes its containing WavPack recording, even
		// when its FILE directive names the original WAV.
		return &cuePlan{tracks: map[string]cuesheet.TrackFile{image.relative: plan.Files[0]}}, nil
	}
	return &cuePlan{images: []imageSplit{{plan: plan, image: image}}}, nil
}

func directoryFingerprint(files []directoryFile) string {
	hash := sha256.New()
	for _, file := range files {
		_, _ = io.WriteString(hash, file.relative)
		_, _ = hash.Write([]byte{0})
		// Invalidate cached copies that Lidarr could not recognize.
		if name := file.workspaceName(); name != file.relative {
			_, _ = io.WriteString(hash, name)
			_, _ = hash.Write([]byte{0})
		}
		_, _ = io.WriteString(hash, file.snapshot.StableFingerprint())
		_, _ = hash.Write([]byte{0})
	}
	return "sha256:" + hex.EncodeToString(hash.Sum(nil))
}

func (executor *Executor) copyAndProbeDirectory(
	ctx context.Context,
	request Request,
	source directorySource,
	workspacePath string,
	workspaceComponents []string,
	groupID int,
) ([]Artifact, error) {
	if source.cue != nil && len(source.cue.images) > 0 {
		var artifacts []Artifact
		remaining := int64(maximumTotalBytes)
		for _, image := range source.cue.images {
			tracks, err := executor.splitAndProbeDirectory(ctx, request, image, workspacePath, workspaceComponents, groupID, remaining)
			if err != nil {
				return nil, err
			}
			for _, track := range tracks {
				remaining -= track.SizeBytes
			}
			artifacts = append(artifacts, tracks...)
		}
		return artifacts, nil
	}
	artifacts := make([]Artifact, 0, len(source.files))
	for _, sourceFile := range source.files {
		if err := ctx.Err(); err != nil {
			return nil, err
		}
		input, err := executor.files.Open(
			request.RootID, sourceFile.components, sourceFile.snapshot.StrictFingerprint(),
		)
		if err != nil {
			return nil, err
		}
		artifact, copyErr := copyDirectoryFile(
			input, workspacePath, workspaceComponents, sourceFile, groupID,
		)
		verifyErr := executor.files.Verify(input, sourceFile.snapshot.StrictFingerprint())
		closeErr := input.Close()
		if copyErr != nil || verifyErr != nil || closeErr != nil {
			return nil, fmt.Errorf(
				"%w: %v", errDirectoryCopy, errors.Join(copyErr, verifyErr, closeErr),
			)
		}
		evidence, err := executor.prober.Probe(
			ctx, filepath.Join(workspacePath, filepath.FromSlash(artifact.RelativePath)),
		)
		if err != nil {
			return nil, fmt.Errorf("%w: %v", errDirectoryProbe, err)
		}
		if artifact.RelativePath != sourceFile.relative && !slices.Contains(evidence.Format.Names, "wv") {
			return nil, fmt.Errorf("%w: expected WavPack audio", errDirectoryProbe)
		}
		if source.cue != nil {
			addCueTags(&evidence, source.cue.tracks[sourceFile.relative])
		}
		artifact.Evidence = new(mediaevidence.FromProbe(evidence))
		artifacts = append(artifacts, artifact)
	}
	return artifacts, nil
}

func (executor *Executor) splitAndProbeDirectory(
	ctx context.Context,
	request Request,
	plan imageSplit,
	workspacePath string,
	workspaceComponents []string,
	groupID int,
	remaining int64,
) ([]Artifact, error) {
	image, err := executor.files.Open(
		request.RootID, plan.image.components, plan.image.snapshot.StrictFingerprint(),
	)
	if err != nil {
		return nil, fmt.Errorf("%w: %v", errDirectoryCopy, err)
	}
	defer image.Close()
	destination := filepath.Join(workspacePath, plan.directory)
	if plan.directory != "" {
		if err := ensureWorkspaceDirectory(destination, groupID); err != nil {
			return nil, err
		}
	}
	// Generated FLAC bytes depend on tags and the encoder. Identify each
	// recording by its original image and the interval passed to FFmpeg.
	hash := sha256.New()
	size := plan.image.snapshot.SizeBytes
	if _, err := io.CopyN(hash, io.NewSectionReader(image, 0, size), size); err != nil {
		return nil, fmt.Errorf("%w: hash cue image: %v", errDirectoryRead, err)
	}
	imageID := hex.EncodeToString(hash.Sum(nil))
	outputs, splitErr := executor.cue.Split(ctx, image, plan.plan, destination)
	verifyErr := executor.files.Verify(image, plan.image.snapshot.StrictFingerprint())
	if splitErr != nil || verifyErr != nil {
		return nil, fmt.Errorf("%w: %v", errDirectoryCue, errors.Join(splitErr, verifyErr))
	}
	segments := plan.plan.Segments
	if len(outputs) != len(segments) {
		return nil, fmt.Errorf("%w: split output count changed", errDirectoryCue)
	}
	artifacts := make([]Artifact, 0, len(outputs))
	var total int64
	for i, name := range outputs {
		if _, err := safeArchiveName(name, false); err != nil || strings.Contains(name, "/") {
			return nil, fmt.Errorf("%w: unsafe split output", errDirectoryCue)
		}
		output := filepath.Join(destination, name)
		info, err := os.Lstat(output)
		if err != nil || !info.Mode().IsRegular() || info.Mode()&os.ModeSymlink != 0 ||
			info.Size() <= 0 || info.Size() > maximumFileBytes ||
			total > remaining-info.Size() {
			return nil, fmt.Errorf("%w: invalid split output", errDirectoryCue)
		}
		total += info.Size()
		if err := os.Chmod(output, 0o640); err != nil {
			return nil, fmt.Errorf("%w: %v", errDirectoryCopy, err)
		}
		if err := os.Chown(output, -1, groupID); err != nil {
			return nil, fmt.Errorf("%w: %v", errDirectoryCopy, err)
		}
		artifact, err := generatedArtifact(output, path.Join(plan.directory, name), workspaceComponents, info.Size())
		if err != nil {
			return nil, fmt.Errorf("%w: %v", errDirectoryCopy, err)
		}
		end := int64(-1)
		if i+1 < len(segments) {
			end = segments[i+1].Start.Microseconds()
		}
		artifact.CueSegment = fmt.Sprintf("cue:%s:%d:%d", imageID, segments[i].Start.Microseconds(), end)
		evidence, err := executor.prober.Probe(ctx, output)
		if err != nil {
			return nil, fmt.Errorf("%w: %v", errDirectoryProbe, err)
		}
		artifact.Evidence = new(mediaevidence.FromProbe(evidence))
		artifacts = append(artifacts, artifact)
	}
	return artifacts, nil
}

func generatedArtifact(
	filename string,
	relative string,
	workspaceComponents []string,
	size int64,
) (Artifact, error) {
	input, err := os.Open(filename)
	if err != nil {
		return Artifact{}, err
	}
	hash := sha256.New()
	written, copyErr := io.Copy(hash, input)
	closeErr := input.Close()
	if copyErr != nil || closeErr != nil || written != size {
		return Artifact{}, errors.Join(copyErr, closeErr, fmt.Errorf("short generated file"))
	}
	fingerprint := "sha256:" + hex.EncodeToString(hash.Sum(nil))
	return Artifact{
		ArtifactID:     ArtifactID(relative, fingerprint),
		PathComponents: appendCopy(workspaceComponents, strings.Split(relative, "/")...),
		RelativePath:   relative, SizeBytes: size, Fingerprint: fingerprint,
	}, nil
}

func copyDirectoryFile(
	input *os.File,
	workspacePath string,
	workspaceComponents []string,
	source directoryFile,
	groupID int,
) (Artifact, error) {
	relative := source.workspaceName()
	destination := filepath.Join(workspacePath, filepath.FromSlash(relative))
	if err := ensureWorkspaceDirectory(filepath.Dir(destination), groupID); err != nil {
		return Artifact{}, err
	}
	output, err := os.OpenFile(destination, os.O_WRONLY|os.O_CREATE|os.O_EXCL, 0o640)
	if err != nil {
		return Artifact{}, err
	}
	hash := sha256.New()
	written, copyErr := io.Copy(io.MultiWriter(output, hash), input)
	closeErr := output.Close()
	if copyErr != nil || closeErr != nil || written != source.snapshot.SizeBytes {
		return Artifact{}, errors.Join(copyErr, closeErr, fmt.Errorf("short source file"))
	}
	if err := os.Chmod(destination, 0o640); err != nil {
		return Artifact{}, err
	}
	if err := os.Chown(destination, -1, groupID); err != nil {
		return Artifact{}, err
	}
	digest := hex.EncodeToString(hash.Sum(nil))
	fingerprint := "sha256:" + digest
	components := appendCopy(workspaceComponents, strings.Split(relative, "/")...)
	return Artifact{
		ArtifactID: ArtifactID(relative, fingerprint), PathComponents: components,
		RelativePath: relative, SizeBytes: written,
		Fingerprint: fingerprint,
	}, nil
}

func reasonForDirectoryError(err error) string {
	switch {
	case errors.Is(err, errNoSupportedAudio):
		return FailureNoSupportedAudio
	case errors.Is(err, errDirectoryRead):
		return "directory_read_failed"
	case errors.Is(err, errDirectoryEntry):
		return "invalid_directory_entry"
	case errors.Is(err, errDirectorySymlink):
		return "directory_contains_symlink"
	case errors.Is(err, errDirectorySpecial):
		return "directory_contains_special_file"
	case errors.Is(err, errDirectoryLimit):
		return "directory_limit_exceeded"
	case errors.Is(err, errDirectoryEntryInfo):
		return "directory_entry_info_failed"
	case errors.Is(err, errDirectoryCopy):
		return "copy_failed"
	case errors.Is(err, errDirectoryProbe):
		return "probe_failed"
	case errors.Is(err, errDirectoryChanged):
		return "source_changed"
	case errors.Is(err, errDirectoryCue):
		return FailureInvalidCueSheet
	}
	return sourceFailureReason(err, "invalid_directory")
}
