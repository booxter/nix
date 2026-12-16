package lidarrrepair

import (
	"context"
	"fmt"
	"path/filepath"
	"strings"

	"github.com/booxter/nix-config/media-repair/internal/archivematerialize"
	"github.com/booxter/nix-config/media-repair/internal/controller"
	"github.com/booxter/nix-config/media-repair/internal/downloadsource"
	"github.com/booxter/nix-config/media-repair/internal/lidarr"
	"github.com/booxter/nix-config/media-repair/internal/workerclient"
	"github.com/booxter/nix-config/media-repair/lidarrcontracts"
	"github.com/booxter/nix-config/media-repair/worker/materialize"
)

type Worker interface {
	ResolvePublishedPath(string, []string) (string, error)
	MaterializeArchives(context.Context, []workerclient.ArchiveInput, string) (materialize.Success, error)
	MaterializeDirectoryAudio(context.Context, string, string, []string) (materialize.Success, error)
}

// Files remain in case order whether prepared now or recovered from a saved case.
type albumWorkspace struct {
	root        string
	files       []lidarrcontracts.Artifact
	cueSegments map[string]string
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
	archives, err := archivematerialize.New(inspection.worker)
	if err != nil {
		return albumWorkspace{}, err
	}
	extracted, found, err := archives.Materialize(ctx, "lidarr", queue.ID, inventory)
	if err != nil {
		return albumWorkspace{}, fmt.Errorf("materialize archive: %w", err)
	}
	if found {
		return inspection.prepareArchiveAudio(ctx, queue, extracted)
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

func (collector *EvidenceCollector) prepareArchiveAudio(ctx context.Context, queue lidarr.QueueRecord, source archivematerialize.Source) (albumWorkspace, error) {
	// Archive extraction preserves the tree. The same audio preparation used for
	// directory downloads selects tracks and handles external or embedded CUEs.
	root := source.Workspace.Root
	materialized, err := collector.worker.MaterializeDirectoryAudio(ctx, root, directoryWorkspaceID(queue.ID, root), nil)
	if err != nil {
		return albumWorkspace{}, fmt.Errorf("materialize archive evidence: %w", err)
	}
	return collector.workerWorkspace(SourceArchiveAudio, queue.OutputPath, materialized)
}

// Lidarr uses full paths while the planner sees relative names. Check that
// both refer to the same files published by the worker.
func (collector *EvidenceCollector) workerWorkspace(kind SourceKind, sourcePath string, materialized materialize.Success) (albumWorkspace, error) {
	if materialized.Operation != materialize.OperationMaterializeDirectory {
		return albumWorkspace{}, fmt.Errorf("worker returned the wrong materialization operation")
	}
	root, err := collector.worker.ResolvePublishedPath(materialized.RootID, materialized.WorkspaceComponents)
	if err != nil {
		return albumWorkspace{}, fmt.Errorf("resolve materialized workspace: %w", err)
	}
	files := make([]lidarrcontracts.Artifact, len(materialized.Artifacts))
	segments := make(map[string]string)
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
		if artifact.CueSegment != "" {
			segments[files[i].ArtifactID] = artifact.CueSegment
		}
	}
	return albumWorkspace{
		root: root, files: files, sourceKind: kind, sourcePath: sourcePath,
		fingerprint: materialized.SourceFingerprint, cueSegments: segments,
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
		fingerprint: planned.SourceFingerprint, recovered: true, cueSegments: planned.cueSegments(),
	}, nil
}
