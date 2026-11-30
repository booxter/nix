package materialize

import (
	"context"
	"crypto/sha256"
	"encoding/json"
	"fmt"
	"os"
	"path"
	"path/filepath"
	"slices"
	"strings"

	"github.com/booxter/nix-config/media-repair/internal/fileidentity"
)

type openedArchive struct {
	source ArchiveSource
	file   *os.File
	stable string
	format string
}

func (executor *Executor) Execute(ctx context.Context, request Request) Response {
	if request.Operation != OperationMaterializeArchives {
		return request.fail("invalid_operation")
	}
	return executor.materializeArchives(ctx, request)
}

func (executor *Executor) materializeArchives(ctx context.Context, request Request) Response {
	if err := ctx.Err(); err != nil {
		return request.fail("timeout")
	}
	archives, err := executor.openArchives(request)
	if err != nil {
		return request.fail(reasonForError(err))
	}
	defer closeArchives(archives)
	identities := make([]ArchiveSource, len(archives))
	for index, archive := range archives {
		identities[index] = ArchiveSource{PathComponents: archive.source.PathComponents, Fingerprint: archive.stable}
	}
	data, err := json.Marshal(identities)
	if err != nil {
		return request.fail("invalid_archive")
	}
	fingerprint := fmt.Sprintf("sha256:%x", sha256.Sum256(data))
	root, err := executor.files.Path(request.RootID)
	if err != nil {
		return request.fail(reasonForError(err))
	}
	w, cached, err := openWorkspace(ctx, root, request, fingerprint)
	if err != nil {
		return request.fail("workspace_error")
	}
	if cached != nil {
		if err := executor.verifyArchives(archives); err != nil {
			return request.fail(reasonForError(err))
		}
		return Response{Status: "ok", Success: cached}
	}
	artifacts, err := executor.extractArchives(ctx, archives, w)
	if err == nil {
		err = executor.verifyArchives(archives)
	}
	if err != nil {
		_ = os.RemoveAll(w.partial)
		return request.fail(reasonForError(err))
	}
	return w.publish(request, fingerprint, artifacts)
}

func (executor *Executor) openArchives(request Request) ([]openedArchive, error) {
	sources := slices.Clone(request.Archives)
	slices.SortFunc(sources, func(left, right ArchiveSource) int {
		return strings.Compare(strings.Join(left.PathComponents, "/"), strings.Join(right.PathComponents, "/"))
	})
	var archives []openedArchive
	for _, source := range sources {
		archive, err := executor.openArchive(request.RootID, source)
		if err != nil {
			closeArchives(archives)
			return nil, err
		}
		archives = append(archives, archive)
	}
	return archives, nil
}

func (executor *Executor) openArchive(root string, source ArchiveSource) (_ openedArchive, resultErr error) {
	file, err := executor.files.Open(root, source.PathComponents, source.Fingerprint)
	if err != nil {
		return openedArchive{}, err
	}
	defer func() {
		if resultErr != nil {
			_ = file.Close()
		}
	}()
	info, err := file.Stat()
	if err != nil {
		return openedArchive{}, err
	}
	snapshot, err := fileidentity.FromFileInfo(info)
	if err != nil {
		return openedArchive{}, err
	}
	format := ArchiveFormat(source.PathComponents[len(source.PathComponents)-1])
	iso, err := IsISO9660(file, info.Size())
	if err != nil {
		return openedArchive{}, err
	}
	if iso {
		format = ".iso"
	}
	if format == "" {
		return openedArchive{}, fmt.Errorf("unsupported archive format")
	}
	return openedArchive{source: source, file: file, stable: snapshot.StableFingerprint(), format: format}, nil
}

func closeArchives(archives []openedArchive) {
	for _, archive := range archives {
		_ = archive.file.Close()
	}
}

func (executor *Executor) verifyArchives(archives []openedArchive) error {
	for _, archive := range archives {
		if err := executor.files.Verify(archive.file, archive.source.Fingerprint); err != nil {
			return err
		}
	}
	return nil
}

func (executor *Executor) extractArchives(ctx context.Context, archives []openedArchive, w workspace) ([]Artifact, error) {
	var artifacts []Artifact
	var bytes int64
	for _, archive := range archives {
		if err := ctx.Err(); err != nil {
			return nil, err
		}
		// The source's relative filename is a directory in the workspace.
		// Two images may both contain VIDEO_TS without sharing any files.
		components := archive.source.PathComponents
		directory := filepath.Join(append([]string{w.partial}, components...)...)
		if err := ensureWorkspaceDirectory(directory, w.group); err != nil {
			return nil, err
		}
		child := workspace{partial: directory, components: appendCopy(w.components, components...), group: w.group}
		var extracted []Artifact
		var err error
		switch archive.format {
		case ".tar":
			extracted, err = extractTar(ctx, archive.file, child)
		case "compressed-tar":
			extracted, err = extractCompressedTar(ctx, archive.file, child)
		case ".rar", ".iso":
			if executor.archives == nil {
				return nil, fmt.Errorf("archive extractor is unavailable")
			}
			extracted, err = executor.extractExternalArchive(ctx, archive.file, child)
		default:
			return nil, fmt.Errorf("unsupported archive format")
		}
		if err != nil {
			return nil, err
		}
		for _, artifact := range extracted {
			if len(artifacts) >= maximumEntries || bytes > maximumTotalBytes-artifact.SizeBytes {
				return nil, fmt.Errorf("archives exceed workspace limits")
			}
			bytes += artifact.SizeBytes
			artifact.RelativePath = strings.Join(appendCopy(components, artifact.RelativePath), "/")
			artifact.ArtifactID = ArtifactID(artifact.RelativePath, artifact.Fingerprint)
			artifacts = append(artifacts, artifact)
		}
	}
	return artifacts, nil
}

func safeArchiveName(name string, directory bool) (string, error) {
	if directory {
		name = strings.TrimSuffix(name, "/")
	}
	if name == "" || strings.ContainsAny(name, "\\\x00") || strings.HasPrefix(name, "/") {
		return "", fmt.Errorf("archive path is unsafe")
	}
	clean := path.Clean(name)
	if clean == "." || clean == ".." || strings.HasPrefix(clean, "../") || clean != name {
		return "", fmt.Errorf("archive path %q is unsafe", name)
	}
	for _, component := range strings.Split(clean, "/") {
		if component == "" || component == "." || component == ".." || len(component) > 255 {
			return "", fmt.Errorf("archive path %q is unsafe", name)
		}
	}
	return clean, nil
}
