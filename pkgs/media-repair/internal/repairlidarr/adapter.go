package repairlidarr

import (
	"context"
	"encoding/json"
	"errors"

	"github.com/booxter/nix-config/media-repair/internal/jobs"
	"github.com/booxter/nix-config/media-repair/internal/lidarr"
	"github.com/booxter/nix-config/media-repair/internal/lidarrrepair"
	"github.com/booxter/nix-config/media-repair/internal/repair"
	"github.com/booxter/nix-config/media-repair/internal/servarr"
)

type Client interface {
	lidarrrepair.Lidarr
	lidarrrepair.ImportClient
	Blocklisted(context.Context, string) (bool, error)
	FinalizeQueue(context.Context, int64, servarr.QueueRemovalOptions) error
}

type Inspector interface {
	Inspect(context.Context, lidarr.QueueRecord, *lidarrrepair.Record) lidarrrepair.CollectionResult
}

type Adapter struct {
	Client    Client
	Inspector Inspector
	Planner   lidarrrepair.Planner
}

func (adapter *Adapter) ImportSteps() repair.ImportFlow {
	return repair.ImportSteps[lidarr.QueueRecord, lidarrrepair.Evidence, lidarrrepair.AuthorizedImport, lidarr.ManualImportCommand]{
		Recheck:       adapter.recheckSteps(),
		Authorize:     adapter.authorize,
		PrepareImport: adapter.prepareImport,
		ReadHistory:   adapter.readImportHistory,
	}
}

func (adapter *Adapter) recheckSteps() repair.RecheckSteps[lidarr.QueueRecord, lidarrrepair.Evidence] {
	return repair.RecheckSteps[lidarr.QueueRecord, lidarrrepair.Evidence]{
		ReadQueue: adapter.Client.ReadQueue,
		Key: func(entry lidarr.QueueRecord) jobs.QueueKey {
			return jobs.QueueKey{QueueID: entry.ID, DownloadID: entry.DownloadID}
		},
		ImportState: func(entry lidarr.QueueRecord) string { return entry.TrackedDownloadState },
		Inspect:     adapter.inspectAlbum,
	}
}

// Recheck the saved track selections against the files and library state
// Lidarr sees now. Only matching tracks may go into the import request.
func (adapter *Adapter) authorize(
	ctx context.Context,
	job jobs.Job,
	plan json.RawMessage,
	fresh lidarrrepair.Evidence,
) (lidarrrepair.AuthorizedImport, error) {
	var planned lidarrrepair.Record
	if err := json.Unmarshal(job.Evidence, &planned); err != nil {
		return lidarrrepair.AuthorizedImport{}, err
	}
	planned.Decision = plan

	authorized, accepted, err := lidarrrepair.AuthorizeImport(planned, fresh)
	if err != nil {
		blocked := &repair.BlockedError{Reason: err.Error()}
		var changed *lidarrrepair.EvidenceChangedError
		if errors.As(err, &changed) {
			blocked.Code = jobs.OutcomeEvidenceChanged
		}
		return lidarrrepair.AuthorizedImport{}, blocked
	}
	if !accepted {
		return lidarrrepair.AuthorizedImport{}, &repair.BlockedError{Reason: "no missing-track import authorized"}
	}
	return authorized, nil
}

func (adapter *Adapter) prepareImport(
	ctx context.Context,
	_ jobs.Attempt,
	authorized lidarrrepair.AuthorizedImport,
) (repair.ImportRequest[lidarr.ManualImportCommand], error) {
	return repair.ImportRequest[lidarr.ManualImportCommand]{
		OutputPath: authorized.WorkspaceRoot, Command: importCommand(authorized),
	}, nil
}

func (adapter *Adapter) readImportHistory(ctx context.Context, command lidarr.ManualImportCommand) ([]servarr.ImportedFile, error) {
	return adapter.Client.ReadImportedTracks(ctx, command.Files[0].AlbumID, "")
}

func importCommand(authorized lidarrrepair.AuthorizedImport) lidarr.ManualImportCommand {
	files := make([]lidarr.ManualImportCommandFile, len(authorized.Tracks))
	for index, track := range authorized.Tracks {
		files[index] = lidarr.ManualImportCommandFile{
			PreviousFileID:          track.PreviousFileID,
			Path:                    track.Path,
			ArtistID:                authorized.ArtistID,
			AlbumID:                 authorized.AlbumID,
			AlbumReleaseID:          authorized.ReleaseID,
			TrackID:                 track.TrackID,
			Quality:                 track.Quality,
			IndexerFlags:            track.IndexerFlags,
			DisableReleaseSwitching: track.DisableReleaseSwitching,
		}
	}

	return lidarr.ManualImportCommand{Files: files}
}

func (adapter *Adapter) Submit(ctx context.Context, data json.RawMessage) (int64, error) {
	var request lidarr.ManualImportCommand
	if err := json.Unmarshal(data, &request); err != nil {
		return 0, err
	}

	command, err := adapter.Client.RequestManualImport(ctx, request)
	return command.ID, err
}

func (adapter *Adapter) ConfirmationSteps() repair.ConfirmationSteps {
	return repair.ConfirmationSteps{
		ReadImportEvidence: adapter.readImportEvidence,
		ReadCommandStatus:  adapter.Client.ReadManualImportCommand,
	}
}

func (adapter *Adapter) readImportEvidence(ctx context.Context, data json.RawMessage) (repair.ImportEvidence, error) {
	var request lidarr.ManualImportCommand
	if err := json.Unmarshal(data, &request); err != nil {
		return repair.ImportEvidence{}, err
	}
	if len(request.Files) == 0 {
		return repair.ImportEvidence{}, nil
	}

	history, err := adapter.readImportHistory(ctx, request)
	if err != nil {
		return repair.ImportEvidence{}, err
	}

	targets := make([]repair.ImportTarget, 0, len(request.Files))
	var catalog map[int64]int64
	for _, file := range request.Files {
		if file.PreviousFileID > 0 && catalog == nil {
			tracks, err := adapter.Client.ReadReleaseTracks(ctx, file.AlbumID, file.AlbumReleaseID)
			if err != nil {
				return repair.ImportEvidence{}, err
			}
			catalog = make(map[int64]int64)
			for _, track := range tracks {
				if track.HasFile {
					catalog[track.ID] = track.TrackFileID
				}
			}
		}
		targets = append(targets, repair.ImportTarget{
			PreviousFileID: file.PreviousFileID, CurrentFileID: catalog[file.TrackID],
			DroppedPath: file.Path,
			// Lidarr's manual import omits download identity; the staged path
			// and track identify the receipt within this album's history.
			Matches: func(imported servarr.ImportedFile) bool { return imported.TrackID == file.TrackID },
		})
	}
	return repair.ImportEvidence{Targets: targets, History: history}, nil
}
