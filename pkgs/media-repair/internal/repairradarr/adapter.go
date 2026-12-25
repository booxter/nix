package repairradarr

import (
	"context"
	"encoding/json"
	"fmt"

	"github.com/booxter/nix-config/media-repair/contracts"
	"github.com/booxter/nix-config/media-repair/internal/casebuilder"
	"github.com/booxter/nix-config/media-repair/internal/controller"
	"github.com/booxter/nix-config/media-repair/internal/jobs"
	"github.com/booxter/nix-config/media-repair/internal/mediaoperation"
	"github.com/booxter/nix-config/media-repair/internal/repair"
	"github.com/booxter/nix-config/media-repair/internal/servarr"
)

type Client interface {
	ReadProfile(context.Context, int64) (servarr.Profile, error)
	ReadQueue(context.Context) ([]controller.RadarrQueueRecord, error)
	ReadMovie(context.Context, int64) (controller.RadarrMovie, error)
	RecoverMovieID(context.Context, string) (int64, bool, error)
	Blocklisted(context.Context, string) (bool, error)
	FinalizeQueue(context.Context, int64, servarr.QueueRemovalOptions) error
	RequestManualImport(context.Context, controller.RadarrManualImportCommand) (servarr.Command, error)
	ReadManualImportCommand(context.Context, int64) (servarr.Command, error)
	ReadImportedFiles(context.Context, int64, string) ([]servarr.ImportedFile, error)
}

type Media interface {
	Transform(context.Context, mediaoperation.Transform) (mediaoperation.Output, error)
}

type Evidence struct {
	Case     contracts.RepairCaseV3
	Snapshot casebuilder.LocalSnapshot
}

func (evidence Evidence) Assembly() casebuilder.Assembly {
	return casebuilder.Assembly{Request: evidence.Case, LocalSnapshot: evidence.Snapshot}
}

type Adapter struct {
	Inspector *Inspector
	Client    Client
	Media     Media
	Planner   Planner
}

func (adapter *Adapter) ImportSteps() repair.ImportFlow {
	return repair.ImportSteps[controller.RadarrQueueRecord, casebuilder.Assembly, authorizedRepair, controller.RadarrManualImportCommand]{
		Recheck:       adapter.recheckSteps(),
		Authorize:     adapter.authorize,
		PrepareImport: adapter.prepareImport,
		ReadHistory:   adapter.readImportHistory,
	}
}

func (adapter *Adapter) prepareImport(
	ctx context.Context,
	attempt jobs.Attempt,
	authorized authorizedRepair,
) (repair.ImportRequest[controller.RadarrManualImportCommand], error) {
	command, err := adapter.importCommand(ctx, attempt, authorized)
	if err != nil {
		return repair.ImportRequest[controller.RadarrManualImportCommand]{}, err
	}

	// A transform may take hours. Do not overwrite a newer library import.
	movie := authorized.source.LocalSnapshot.Observation.Movie
	if movie != nil {
		command.PreviousFileID = movie.File.ID
		if authorized.operation.ManualImport == nil {
			current, err := adapter.Client.ReadMovie(ctx, movie.ID)
			if err != nil {
				return repair.ImportRequest[controller.RadarrManualImportCommand]{}, err
			}
			if current.HasFile != movie.HasFile || current.File.ID != movie.File.ID {
				return repair.ImportRequest[controller.RadarrManualImportCommand]{}, &repair.BlockedError{
					Reason: "movie file changed during preparation", Code: jobs.OutcomeEvidenceChanged,
				}
			}
		}
	}
	return repair.ImportRequest[controller.RadarrManualImportCommand]{
		OutputPath: command.File.Path, Command: command,
	}, nil
}

func (adapter *Adapter) readImportHistory(ctx context.Context, command controller.RadarrManualImportCommand) ([]servarr.ImportedFile, error) {
	return adapter.Client.ReadImportedFiles(ctx, command.File.MovieID, command.File.DownloadID)
}

func (adapter *Adapter) importCommand(
	ctx context.Context,
	attempt jobs.Attempt,
	repair authorizedRepair,
) (controller.RadarrManualImportCommand, error) {
	fresh, authorized := repair.source, repair.operation
	if authorized.ManualImport != nil {
		command := *authorized.ManualImport
		if repair.profile != nil {
			selected := repair.selectedFiles()[0]
			for _, probe := range fresh.LocalSnapshot.Observation.Probes {
				if probe.FileID == selected && probe.Outcome.Evidence != nil {
					return repair.verifyReplacement(command, probe.Outcome.Evidence.VideoEvidence())
				}
			}
			return repair.verifyReplacement(command, controller.VideoEvidence{})
		}
		return command, nil
	}

	paths := make(map[controller.FileID]string)
	for _, path := range fresh.LocalSnapshot.Observation.Inventory.Paths {
		paths[path.FileID] = path.AbsolutePath
	}

	output, err := adapter.Media.Transform(ctx, mediaoperation.Transform{
		JobID: attempt.JobID, Attempt: attempt.Number, Paths: paths,
		Join: authorized.Join, Bluray: authorized.Remux, DVD: authorized.DVD,
	})
	if err != nil {
		return controller.RadarrManualImportCommand{}, err
	}

	queue := fresh.LocalSnapshot.Observation.Queue
	if queue.MovieID == nil {
		return controller.RadarrManualImportCommand{}, fmt.Errorf("queue item has no movie identity")
	}
	command, complete := controller.BuildRadarrPublishedFileImport(
		output.Path, *queue.MovieID, queue.DownloadID, fresh.LocalSnapshot.Observation.History,
	)
	if !complete {
		return controller.RadarrManualImportCommand{}, fmt.Errorf("movie has no matching grab metadata for import")
	}

	return repair.verifyReplacement(command, output.Video)
}

func (adapter *Adapter) Submit(ctx context.Context, request json.RawMessage) (int64, error) {
	var command controller.RadarrManualImportCommand
	if err := json.Unmarshal(request, &command); err != nil {
		return 0, err
	}

	result, err := adapter.Client.RequestManualImport(ctx, command)
	return result.ID, err
}

func (adapter *Adapter) ConfirmationSteps() repair.ConfirmationSteps {
	return repair.ConfirmationSteps{
		ReadImportEvidence:      adapter.readImportEvidence,
		ReadCommandStatus:       adapter.Client.ReadManualImportCommand,
		RequireCompletionResult: true,
	}
}

func (adapter *Adapter) readImportEvidence(ctx context.Context, data json.RawMessage) (repair.ImportEvidence, error) {
	var request controller.RadarrManualImportCommand
	if err := json.Unmarshal(data, &request); err != nil {
		return repair.ImportEvidence{}, err
	}

	history, err := adapter.readImportHistory(ctx, request)
	if err != nil {
		return repair.ImportEvidence{}, err
	}
	var currentID int64
	if request.PreviousFileID > 0 {
		movie, err := adapter.Client.ReadMovie(ctx, request.File.MovieID)
		if err != nil {
			return repair.ImportEvidence{}, err
		}
		if movie.HasFile {
			currentID = movie.File.ID
		}
	}
	return repair.ImportEvidence{
		History: history,
		Targets: []repair.ImportTarget{{
			PreviousFileID: request.PreviousFileID, CurrentFileID: currentID,
			DroppedPath: request.File.Path,
			Matches: func(imported servarr.ImportedFile) bool {
				return imported.MovieID == request.File.MovieID && imported.DownloadID == request.File.DownloadID
			},
		}},
	}, nil
}
