package repair

import (
	"context"
	"encoding/json"
	"fmt"
	"time"

	"github.com/booxter/nix-config/media-repair/internal/jobs"
	"github.com/booxter/nix-config/media-repair/internal/servarr"
)

type ConfirmationSteps struct {
	ReadImportEvidence func(context.Context, json.RawMessage) (ImportEvidence, error)
	ReadCommandStatus  func(context.Context, int64) (servarr.Command, error)
	// Radarr includes a result with a completed command. Lidarr can omit it.
	RequireCompletionResult bool
}

// Adapters identify the requested movie or tracks. The engine matches paths,
// enforces freshness, and requires a receipt for every requested import.
type ImportTarget struct {
	PreviousFileID int64
	CurrentFileID  int64
	DroppedPath    string
	Matches        func(servarr.ImportedFile) bool
}

// For replacements, history and the catalog must agree on a new file.
func (target ImportTarget) confirmsFile(file servarr.ImportedFile) bool {
	if target.PreviousFileID == 0 {
		return true
	}
	id := file.MovieFileID
	if file.TrackID > 0 {
		id = file.TrackFileID
	}
	return id > 0 && id != target.PreviousFileID && id == target.CurrentFileID
}

type ImportEvidence struct {
	Targets []ImportTarget
	History []servarr.ImportedFile
}

func (evidence ImportEvidence) confirmedFiles(attempt jobs.Attempt) ([]servarr.ImportedFile, error) {
	if len(evidence.Targets) == 0 {
		return nil, fmt.Errorf("stored import has no selected files")
	}
	// Servarr can drop fractional seconds from history. Accept the exact
	// second boundary but keep rejecting explicitly earlier subsecond times.
	startSecond := attempt.ImportStartedAt.Truncate(time.Second)
	confirmed := make([]servarr.ImportedFile, 0, len(evidence.Targets))
	for _, target := range evidence.Targets {
		var selected servarr.ImportedFile
		found := false
		for _, imported := range evidence.History {
			if imported.HistoryID <= attempt.HistoryIDBefore {
				continue
			}
			if imported.OccurredAt.Before(attempt.ImportStartedAt) && !imported.OccurredAt.Equal(startSecond) {
				continue
			}
			if imported.DroppedPath != target.DroppedPath || !target.Matches(imported) || !target.confirmsFile(imported) {
				continue
			}
			if !found || imported.HistoryID < selected.HistoryID {
				selected, found = imported, true
			}
		}
		if !found {
			return nil, nil
		}
		confirmed = append(confirmed, selected)
	}
	return confirmed, nil
}

// History confirms the import even when the submission response was lost.
// Check command status only while we are still waiting for a receipt.
func (engine *Engine) checkImport(ctx context.Context, attempt *jobs.Attempt) error {
	steps := engine.Adapter.ConfirmationSteps()
	evidence, err := steps.ReadImportEvidence(ctx, attempt.ImportRequest)
	if err != nil {
		return err
	}
	files, err := evidence.confirmedFiles(*attempt)
	if err != nil {
		return err
	}
	if len(files) != 0 {
		attempt.State = jobs.Imported
		attempt.ImportReceipt = &servarr.ImportReceipt{Files: files}
		attempt.Reason = ""
		return nil
	}
	if attempt.CommandID == 0 {
		attempt.Reason = "import submission uncertain; checking history without resubmitting"
		return nil
	}

	command, err := steps.ReadCommandStatus(ctx, attempt.CommandID)
	if err != nil {
		return err
	}
	disposition, err := servarr.ClassifyImportCommand("Servarr", command, steps.RequireCompletionResult)
	if err != nil {
		return err
	}
	if disposition == servarr.ImportCommandPending {
		return nil
	}

	// History can lag behind a finished command. A long-running command gets
	// the same grace period because the clock starts when we see it finish.
	now := engine.Now().UTC()
	if attempt.ImportTerminalAt.IsZero() {
		attempt.ImportTerminalAt = now
	}
	attempt.Reason = "command finished; waiting for import history"
	if now.Sub(attempt.ImportTerminalAt) >= 30*time.Second {
		attempt.State = jobs.Failed
		attempt.Reason = fmt.Sprintf("import command %d finished without matching import history: %s", command.ID, command.Message)
	}
	return nil
}
