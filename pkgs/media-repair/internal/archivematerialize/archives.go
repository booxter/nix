package archivematerialize

import (
	"context"
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"fmt"
	"os"
	"path/filepath"
	"sort"
	"strings"

	"github.com/booxter/nix-config/media-repair/internal/controller"
	"github.com/booxter/nix-config/media-repair/internal/fileidentity"
	"github.com/booxter/nix-config/media-repair/internal/workerclient"
	"github.com/booxter/nix-config/media-repair/internal/workspaces"
	"github.com/booxter/nix-config/media-repair/worker/materialize"
)

type Worker interface {
	MaterializeArchives(
		context.Context, []workerclient.ArchiveInput, string,
	) (materialize.Success, error)
	ResolvePublishedPath(string, []string) (string, error)
}

type Materializer struct {
	worker Worker
}

type Source struct {
	Workspace workspaces.Snapshot
	Inventory controller.FileInventory
}

func New(worker Worker) (*Materializer, error) {
	if worker == nil {
		return nil, fmt.Errorf("archive materializer worker is required")
	}
	return &Materializer{worker: worker}, nil
}

func (instance *Materializer) Materialize(
	ctx context.Context,
	owner string,
	queueID int64,
	inventory controller.FileInventory,
) (Source, bool, error) {
	if instance == nil || instance.worker == nil {
		return Source{}, false, fmt.Errorf("archive materializer is not configured")
	}
	if queueID <= 0 {
		return Source{}, false, fmt.Errorf("queue ID must be positive")
	}
	archives, err := findArchives(inventory)
	if err != nil {
		return Source{}, false, err
	}
	if len(archives) == 0 {
		return Source{}, false, nil
	}
	workspaceID := archiveWorkspaceID(owner, queueID, archives)
	result, err := instance.worker.MaterializeArchives(ctx, archives, workspaceID)
	if err != nil {
		return Source{}, true, err
	}
	return instance.sourceFromResult(result)
}

// findArchives considers only complete files owned and selected by this download.
// A neighboring or deselected archive must not enter the repair workspace.
func findArchives(inventory controller.FileInventory) ([]workerclient.ArchiveInput, error) {
	paths := make(map[controller.FileID]string, len(inventory.Paths))
	for _, mapping := range inventory.Paths {
		if _, duplicate := paths[mapping.FileID]; duplicate {
			return nil, fmt.Errorf("archive inventory contains duplicate paths")
		}
		paths[mapping.FileID] = mapping.AbsolutePath
	}
	var archives []workerclient.ArchiveInput
	for _, file := range inventory.Files {
		if file.DownloadFile == nil || !file.DownloadFile.Selected ||
			file.DownloadFile.BytesCompleted != file.DownloadFile.LengthBytes {
			continue
		}
		if len(file.PathComponents) == 0 {
			continue
		}
		extension := strings.ToLower(filepath.Ext(file.PathComponents[len(file.PathComponents)-1]))
		if extension != ".tar" && extension != ".rar" && extension != ".iso" {
			continue
		}
		path, found := paths[file.ID]
		if !found {
			return nil, fmt.Errorf("archive candidate has no local path")
		}
		if len(archives) == materialize.MaxArchives {
			return nil, fmt.Errorf("download contains too many archives")
		}
		archives = append(archives, workerclient.ArchiveInput{Path: path, Snapshot: file.Fingerprint})
	}
	sort.Slice(archives, func(left, right int) bool { return archives[left].Path < archives[right].Path })
	return archives, nil
}

func (instance *Materializer) sourceFromResult(
	result materialize.Success,
) (Source, bool, error) {
	root, err := instance.worker.ResolvePublishedPath(result.RootID, result.WorkspaceComponents)
	if err != nil {
		return Source{}, true, fmt.Errorf("resolve materialized workspace: %w", err)
	}
	source := Source{
		Workspace: workspaces.Snapshot{Root: root},
		Inventory: controller.FileInventory{
			Files: make([]controller.InventoryFile, 0, len(result.Artifacts)),
			Paths: make([]controller.FilePathMapping, 0, len(result.Artifacts)),
		},
	}
	for _, artifact := range result.Artifacts {
		absolute, err := instance.worker.ResolvePublishedPath(result.RootID, artifact.PathComponents)
		if err != nil {
			return Source{}, true, fmt.Errorf("resolve materialized artifact: %w", err)
		}
		relative, err := filepath.Rel(root, absolute)
		if err != nil || !filepath.IsLocal(relative) || relative == "." || filepath.ToSlash(relative) != artifact.RelativePath {
			return Source{}, true, fmt.Errorf("published file does not match workspace path %q", artifact.RelativePath)
		}
		info, err := os.Lstat(absolute)
		if err != nil || !info.Mode().IsRegular() || info.Mode()&os.ModeSymlink != 0 {
			return Source{}, true, fmt.Errorf("materialized artifact is unavailable")
		}
		snapshot, err := fileidentity.FromFileInfo(info)
		if err != nil || snapshot.SizeBytes != artifact.SizeBytes {
			return Source{}, true, fmt.Errorf("materialized artifact changed")
		}
		fileID := controller.FileID(artifact.ArtifactID)
		source.Workspace.Files = append(source.Workspace.Files, workspaces.File{
			ID: artifact.ArtifactID, RelativePath: artifact.RelativePath,
			SizeBytes: artifact.SizeBytes, Fingerprint: artifact.Fingerprint,
		})
		source.Inventory.Files = append(source.Inventory.Files, controller.InventoryFile{
			ID:             fileID,
			PathComponents: strings.Split(artifact.RelativePath, "/"),
			Fingerprint:    snapshot,
			DownloadFile: &controller.DownloadFileReference{
				LengthBytes: artifact.SizeBytes, BytesCompleted: artifact.SizeBytes, Selected: true,
			},
		})
		source.Inventory.Paths = append(source.Inventory.Paths, controller.FilePathMapping{
			FileID: fileID, AbsolutePath: absolute,
		})
	}
	if len(source.Inventory.Files) == 0 {
		return Source{}, true, fmt.Errorf("materialized workspace is empty")
	}
	return source, true, nil
}

func archiveWorkspaceID(owner string, queueID int64, archives []workerclient.ArchiveInput) string {
	type source struct {
		Path        string
		Fingerprint string
	}
	identity := struct {
		Owner   string
		QueueID int64
		Sources []source
	}{Owner: owner, QueueID: queueID}
	for _, archive := range archives {
		identity.Sources = append(identity.Sources, source{archive.Path, archive.Snapshot.StableFingerprint()})
	}
	sort.Slice(identity.Sources, func(left, right int) bool { return identity.Sources[left].Path < identity.Sources[right].Path })
	data, _ := json.Marshal(identity)
	digest := sha256.Sum256(data)
	return "archive:" + hex.EncodeToString(digest[:])
}
