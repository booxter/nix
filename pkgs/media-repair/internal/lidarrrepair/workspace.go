package lidarrrepair

import (
	"context"
	"fmt"
	"path/filepath"
	"strings"

	"github.com/booxter/nix-config/media-repair/internal/archivematerialize"
	"github.com/booxter/nix-config/media-repair/internal/controller"
	"github.com/booxter/nix-config/media-repair/internal/downloadsource"
	"github.com/booxter/nix-config/media-repair/internal/fileidentity"
	"github.com/booxter/nix-config/media-repair/internal/lidarr"
	"github.com/booxter/nix-config/media-repair/lidarrcontracts"
	"github.com/booxter/nix-config/media-repair/worker/materialize"
)

type Worker interface {
	ResolvePublishedPath(string, []string) (string, error)
	MaterializeTarAudio(context.Context, string, fileidentity.Snapshot, string) (materialize.Success, error)
	MaterializeRARAudio(context.Context, string, fileidentity.Snapshot, string) (materialize.Success, error)
	MaterializeDirectoryAudio(context.Context, string, string, []string) (materialize.Success, error)
}

// Files remain in case order whether prepared now or recovered from a saved case.
type albumWorkspace struct {
	root        string
	files       []lidarrcontracts.Artifact
	sourceKind  SourceKind
	sourcePath  string
	fingerprint string
	recovered   bool
}

func (inspection albumInspection) prepareWorkspace(ctx context.Context, queue lidarr.QueueRecord, source downloadsource.Inspection) (albumWorkspace, error) {
	if source.Recovered {
		return restoreWorkspace(queue, *inspection.previous)
	}
	inventory, err := inspection.files.Inventory(ctx, *source.Correlation)
	if err != nil {
		return albumWorkspace{}, fmt.Errorf("inventory download files: %w", err)
	}
	archive, err := archivematerialize.FindArchive(inventory)
	if err != nil {
		return albumWorkspace{}, err
	}
	if archive != nil {
		return inspection.prepareArchive(ctx, queue.ID, *archive)
	}
	var selected []string
	if source.Correlation.Download.ContentOwnership == controller.DownloadContentManifest {
		selected = []string{}
		for _, file := range inventory.Files {
			if file.DownloadFile != nil && file.DownloadFile.Selected {
				selected = append(selected, strings.Join(file.PathComponents, "/"))
			}
		}
	}
	materialized, err := inspection.worker.MaterializeDirectoryAudio(
		ctx, queue.OutputPath, directoryWorkspaceID(queue.ID, queue.OutputPath), selected,
	)
	if err != nil {
		return albumWorkspace{}, fmt.Errorf("materialize directory evidence: %w", err)
	}
	return inspection.workerWorkspace(SourceDirectoryAudio, queue.OutputPath, materialized)
}

func (collector *EvidenceCollector) prepareArchive(ctx context.Context, queueID int64, archive archivematerialize.Archive) (albumWorkspace, error) {
	workspace := workspaceID(queueID, archive.Snapshot.StableFingerprint())
	var materialized materialize.Success
	var err error
	kind := SourceTarAudio
	if archive.Extension == ".tar" {
		materialized, err = collector.worker.MaterializeTarAudio(ctx, archive.Path, archive.Snapshot, workspace)
	} else {
		kind = SourceRARAudio
		materialized, err = collector.worker.MaterializeRARAudio(ctx, archive.Path, archive.Snapshot, workspace)
	}
	if err != nil {
		return albumWorkspace{}, fmt.Errorf("materialize archive evidence: %w", err)
	}
	return collector.workerWorkspace(kind, archive.Path, materialized)
}

// Lidarr uses full paths while the planner sees relative names. Check that
// both refer to the same files published by the worker.
func (collector *EvidenceCollector) workerWorkspace(kind SourceKind, sourcePath string, materialized materialize.Success) (albumWorkspace, error) {
	expected := materialize.OperationMaterializeTar
	if kind == SourceDirectoryAudio {
		expected = materialize.OperationMaterializeDirectory
	} else if kind == SourceRARAudio {
		expected = materialize.OperationMaterializeRAR
	}
	if materialized.Operation != expected {
		return albumWorkspace{}, fmt.Errorf("worker returned the wrong materialization operation")
	}
	root, err := collector.worker.ResolvePublishedPath(materialized.RootID, materialized.WorkspaceComponents)
	if err != nil {
		return albumWorkspace{}, fmt.Errorf("resolve materialized workspace: %w", err)
	}
	files := make([]lidarrcontracts.Artifact, len(materialized.Artifacts))
	for i, artifact := range materialized.Artifacts {
		path, err := collector.worker.ResolvePublishedPath(materialized.RootID, artifact.PathComponents)
		if err != nil {
			return albumWorkspace{}, fmt.Errorf("resolve materialized artifact: %w", err)
		}
		relative, err := filepath.Rel(root, path)
		if err != nil || relative == "." || !filepath.IsLocal(relative) || filepath.ToSlash(relative) != artifact.RelativePath {
			return albumWorkspace{}, fmt.Errorf("published file does not match workspace path %q", artifact.RelativePath)
		}
		files[i] = contractArtifact(artifact, caseArtifactID(i))
	}
	return albumWorkspace{
		root: root, files: files, sourceKind: kind, sourcePath: sourcePath,
		fingerprint: materialized.SourceFingerprint,
	}, nil
}

// Generic source and file verification has already succeeded. Recheck the
// album identity before refreshing Lidarr's catalog and import assessments.
func restoreWorkspace(queue lidarr.QueueRecord, planned Record) (albumWorkspace, error) {
	plannedCase, err := lidarrcontracts.DecodeCase(planned.Case)
	if err != nil {
		return albumWorkspace{}, err
	}
	if queue.AlbumID == nil || plannedCase.Album.AlbumID != *queue.AlbumID ||
		queue.ArtistID == nil || plannedCase.Album.ArtistID != *queue.ArtistID {
		return albumWorkspace{}, fmt.Errorf("stored Lidarr case does not match the current album")
	}
	for _, binding := range planned.Bindings {
		if binding.DownloadID != queue.DownloadID {
			return albumWorkspace{}, fmt.Errorf("stored Lidarr binding changed download identity")
		}
	}
	return albumWorkspace{
		root: planned.WorkspaceRoot, files: plannedCase.Artifacts,
		sourceKind: planned.SourceKind, sourcePath: planned.SourcePath,
		fingerprint: planned.SourceFingerprint, recovered: true,
	}, nil
}
