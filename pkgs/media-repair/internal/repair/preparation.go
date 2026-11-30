package repair

import (
	"context"
	"encoding/json"
	"fmt"
	"slices"
	"strings"

	"github.com/booxter/nix-config/media-repair/internal/jobs"
	"github.com/booxter/nix-config/media-repair/internal/pipeline"
	"github.com/booxter/nix-config/media-repair/internal/servarr"
)

type ImportRequest[Command any] struct {
	OutputPath string
	Command    Command
}

// Keep repeatable reads separate from media preparation. Temporary read
// failures can retry the saved plan; a failed media operation must stop.
type ImportSteps[Entry, Case, Approved, Command any] struct {
	Recheck       RecheckSteps[Entry, Case]
	Authorize     func(context.Context, jobs.Job, json.RawMessage, Case) (Approved, error)
	PrepareImport func(context.Context, jobs.Attempt, Approved) (ImportRequest[Command], error)
	ReadHistory   func(context.Context, Command) ([]servarr.ImportedFile, error)
}

// The engine can run either service's steps without knowing its media types.
type ImportFlow interface {
	prepare(context.Context, jobs.Job, jobs.Attempt, ImportGracePeriod) (PreparedImport, error)
}

func (steps ImportSteps[Entry, Case, Approved, Command]) prepare(ctx context.Context, job jobs.Job, attempt jobs.Attempt, grace ImportGracePeriod) (PreparedImport, error) {
	entry, fresh, err := steps.Recheck.Read(ctx, job.QueueKey(), job.Evidence)
	if err != nil {
		return PreparedImport{}, retryableRead(err)
	}
	// Let the service finish its own import before evaluating a saved selection.
	if err := grace.CheckImportState(steps.Recheck.ImportState(entry), job.StableSince); err != nil {
		return PreparedImport{}, err
	}

	approved, err := steps.Authorize(ctx, job, attempt.Plan, fresh)
	if err != nil {
		return PreparedImport{}, retryableRead(err)
	}

	request, err := steps.PrepareImport(ctx, attempt, approved)
	if err != nil {
		return PreparedImport{}, err
	}

	history, err := steps.ReadHistory(ctx, request.Command)
	if err != nil {
		return PreparedImport{}, retryableRead(err)
	}

	data, err := json.Marshal(request.Command)
	if err != nil {
		return PreparedImport{}, err
	}
	return PreparedImport{
		OutputPath: request.OutputPath, Request: data,
		HistoryIDBefore: servarr.HighestHistoryID(history),
	}, nil
}

// RecheckSteps is shared by import authorization and removal confirmation.
// Inspection may reuse saved file evidence, but must read current library state.
type RecheckSteps[Entry, Case any] struct {
	ReadQueue   func(context.Context) ([]Entry, error)
	Key         func(Entry) jobs.QueueKey
	ImportState func(Entry) string
	Inspect     func(context.Context, Entry, json.RawMessage) pipeline.Result[Case]
}

func (steps RecheckSteps[Entry, Case]) Read(ctx context.Context, key jobs.QueueKey, saved json.RawMessage) (Entry, Case, error) {
	var zero Case
	entry, err := ReadQueueEntry(ctx, key, steps.ReadQueue, steps.Key)
	if err != nil {
		return entry, zero, err
	}
	result := steps.Inspect(ctx, entry, saved)
	if err := ctx.Err(); err != nil {
		return entry, zero, err
	}
	if result.Err != nil {
		return entry, zero, result.Err
	}
	if err := CheckEligibility(result.Findings); err != nil {
		return entry, zero, err
	}
	if result.Case == nil {
		return entry, zero, fmt.Errorf("inspection returned no case")
	}
	return entry, *result.Case, nil
}

// Recheck the queue before acting on a saved job. An absent download waits
// for another observation; an ambiguous identity stops the repair.
func ReadQueueEntry[Entry any](
	ctx context.Context,
	key jobs.QueueKey,
	readQueue func(context.Context) ([]Entry, error),
	keyOf func(Entry) jobs.QueueKey,
) (Entry, error) {
	var zero Entry
	entries, err := readQueue(ctx)
	if err != nil {
		return zero, err
	}

	keys := make([]jobs.QueueKey, len(entries))
	for i, entry := range entries {
		keys[i] = keyOf(entry)
	}
	index, err := jobs.MatchQueue(key, keys)
	if err != nil {
		return zero, &BlockedError{Reason: err.Error()}
	}
	if index < 0 {
		return zero, errQueueItemAbsent
	}
	return entries[index], nil
}

// A queued download can become ineligible while its plan waits to run.
// Keep the inspection findings as the operator-visible reason for stopping.
func CheckEligibility(findings []string) error {
	if len(findings) == 0 {
		return nil
	}
	return &BlockedError{Reason: strings.Join(findings, ", "), Code: eligibilityOutcome(findings)}
}

// A download still in progress can become eligible on a later poll.
func eligibilityOutcome(findings []string) jobs.Outcome {
	if slices.Contains(findings, string(jobs.OutcomeIncompleteDownload)) {
		return jobs.OutcomeIncompleteDownload
	}
	return jobs.OutcomeQueueNotReady
}
