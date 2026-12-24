package lidarrrepair

import (
	"context"
	"fmt"
	"time"

	"github.com/booxter/nix-config/media-repair/internal/controller"
	"github.com/booxter/nix-config/media-repair/internal/downloadsource"
	"github.com/booxter/nix-config/media-repair/internal/lidarr"
	"github.com/booxter/nix-config/media-repair/internal/planning"
	"github.com/booxter/nix-config/media-repair/internal/servarr"
	"github.com/booxter/nix-config/media-repair/internal/workspaces"
	"github.com/booxter/nix-config/media-repair/lidarrcontracts"
)

type Lidarr interface {
	ReadTrackFiles(context.Context, int64) (map[int64]servarr.LibraryFile, error)
	ReadProfile(context.Context, int64) (servarr.Profile, error)
	ReadQueue(context.Context) ([]lidarr.QueueRecord, error)
	RecoverAlbumIdentity(context.Context, string) (lidarr.AlbumIdentity, bool, error)
	ReadGrab(context.Context, lidarr.AlbumIdentity, string) (*servarr.HistoryRecord, error)
	ReadAlbum(context.Context, int64) (lidarr.Album, error)
	ReadReleaseTracks(context.Context, int64, int64) ([]lidarr.Track, error)
	ReadManualImports(context.Context, lidarr.ManualImportQuery) ([]lidarr.ManualImport, error)
}

type Planner interface {
	PlanLidarr(context.Context, lidarrcontracts.Case, planning.Options) (lidarrcontracts.Decision, error)
}

type ImportClient interface {
	RequestManualImport(context.Context, lidarr.ManualImportCommand) (servarr.Command, error)
	ReadManualImportCommand(context.Context, int64) (servarr.Command, error)
	ReadImportedTracks(context.Context, int64, string) ([]servarr.ImportedFile, error)
}

type Evidence struct {
	Correlation       controller.DownloadCorrelation
	Queue             lidarr.QueueRecord
	SourceKind        SourceKind
	SourcePath        string
	SourceFingerprint string
	WorkspaceRoot     string
	Case              lidarrcontracts.Case
	Bindings          []ImportBinding
	ImportedFiles     map[string]bool
	Recovered         bool
}

type EvidenceCollector struct {
	lidarr            Lidarr
	worker            Worker
	downloads         controller.DownloadResolver
	files             controller.FileInventoryReader
	workspaceLock     *workspaces.Lock
	collectionTimeout time.Duration

	now func() time.Time
}

func NewEvidenceCollector(client Lidarr, worker Worker, downloads controller.DownloadResolver, files controller.FileInventoryReader, collectionTimeout time.Duration) *EvidenceCollector {
	return &EvidenceCollector{
		lidarr: client, worker: worker, now: time.Now,
		downloads: downloads, files: files,
		workspaceLock: workspaces.NewLock(), collectionTimeout: collectionTimeout,
	}
}

// Even when the files come from a saved workspace, ask Lidarr which tracks
// are missing today and how it would import each file.
func (inspection albumInspection) collectEvidence(ctx context.Context, entry resolvedAlbum) (Evidence, error) {
	queue := entry.queue

	workspace, err := inspection.prepareWorkspace(ctx, queue, entry.source)
	if err != nil {
		return Evidence{}, err
	}

	input := collectionInput{
		client:      inspection.lidarr,
		album:       lidarr.AlbumIdentity{AlbumID: *queue.AlbumID, ArtistID: *queue.ArtistID},
		downloadID:  queue.DownloadID,
		importQuery: lidarr.ManualImportQuery{Folder: workspace.root, ArtistID: *queue.ArtistID},
	}
	var facts albumFacts
	if err := albumCollectors.Collect(ctx, input, &facts); err != nil {
		return Evidence{}, err
	}
	if err := ctx.Err(); err != nil {
		return Evidence{}, err
	}

	repairCase, bindings, err := assembleAlbum(inspection.now(), queue, workspace, facts)
	if err != nil {
		return Evidence{}, fmt.Errorf("assemble album case: %w", err)
	}
	return Evidence{
		Correlation: *entry.source.Correlation,
		Queue:       queue, Case: repairCase, Bindings: bindings,
		SourceKind: workspace.sourceKind, SourcePath: workspace.sourcePath,
		SourceFingerprint: workspace.fingerprint, WorkspaceRoot: workspace.root,
		Recovered: workspace.recovered,
	}, nil
}

func (inspection albumInspection) inspectSource(ctx context.Context, queue lidarr.QueueRecord) (downloadsource.Inspection, error) {
	var saved *downloadsource.SavedSource
	if inspection.previous != nil {
		var err error
		saved, err = inspection.previous.savedSource()
		if err != nil {
			return downloadsource.Inspection{}, err
		}
	}
	return downloadsource.Inspect(ctx, inspection.downloads, queue.DownloadSubject(), saved)
}
