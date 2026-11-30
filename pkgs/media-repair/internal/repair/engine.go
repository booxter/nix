package repair

import (
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"log/slog"
	"time"

	"github.com/booxter/nix-config/media-repair/internal/jobs"
	"github.com/booxter/nix-config/media-repair/internal/planning"
	"go.opentelemetry.io/otel"
	"go.opentelemetry.io/otel/attribute"
	"go.opentelemetry.io/otel/codes"
	"go.opentelemetry.io/otel/trace"
)

// Adapter owns media validation and the service-specific import command. The
// engine owns persistence and never repeats an uncertain external submission.
type Adapter interface {
	ImportSteps() ImportFlow
	Submit(context.Context, json.RawMessage) (int64, error)
	ConfirmationSteps() ConfirmationSteps
}

type PreparedImport struct {
	OutputPath      string
	Request         json.RawMessage
	HistoryIDBefore int64
}

type BlockedError struct {
	Reason   string
	Code     jobs.Outcome
	Question *planning.Question
}

func (failure *BlockedError) Error() string { return failure.Reason }

type Engine struct {
	Store       *jobs.Store
	Adapter     Adapter
	Now         func() time.Time
	Tracer      trace.Tracer
	ImportGrace time.Duration
}

// The service scheduler runs one job at a time. An active attempt seen here
// therefore belongs to a previous run, not a concurrent execution.
func (engine *Engine) Run(ctx context.Context, id int64) error {
	job, err := engine.Store.Get(ctx, id)
	if err != nil {
		return err
	}

	if job.State == jobs.Ready {
		attempt, err := engine.Store.Start(ctx, id, engine.Now())
		if err != nil {
			return err
		}

		return engine.execute(ctx, job, attempt)
	}

	if job.State != jobs.Running && job.State != jobs.Importing {
		return nil
	}

	attempt, err := engine.Store.LatestAttempt(ctx, id)
	if err != nil {
		return err
	}
	if attempt.State == jobs.Running {
		attempt.Outcome = jobs.OutcomeInterrupted
		return engine.finish(ctx, attempt, jobs.Failed, "repair interrupted before import; reconsider to retry")
	}

	return engine.reconcile(ctx, attempt)
}

func (engine *Engine) execute(ctx context.Context, job jobs.Job, attempt jobs.Attempt) error {
	tracer := engine.Tracer
	if tracer == nil {
		tracer = otel.Tracer("repairr")
	}
	ctx, span := tracer.Start(ctx, "repair attempt", trace.WithAttributes(
		attribute.Int64("job", job.ID),
		attribute.Int64("attempt", attempt.Number),
		attribute.String("servarr.service", string(job.Service)),
	))
	defer span.End()

	logger := slog.Default().With(
		"job", job.ID,
		"attempt", attempt.Number,
		"trace_id", span.SpanContext().TraceID().String(),
		"span_id", span.SpanContext().SpanID().String(),
	)
	logger.InfoContext(ctx, "repair attempt started")

	if err := engine.repairAndSubmit(ctx, job, attempt); err != nil {
		span.RecordError(err)
		span.SetStatus(codes.Error, err.Error())
		logger.ErrorContext(ctx, "repair attempt failed", "error", err)
		return err
	}

	logger.InfoContext(ctx, "repair submitted for import")
	return nil
}

func (engine *Engine) repairAndSubmit(ctx context.Context, job jobs.Job, attempt jobs.Attempt) error {
	grace := ImportGracePeriod{Duration: engine.ImportGrace, Now: engine.Now}
	prepared, err := engine.Adapter.ImportSteps().prepare(ctx, job, attempt, grace)
	if err != nil {
		var retryable *preparationRetry
		if errors.As(err, &retryable) {
			attempt.State = jobs.Failed
			attempt.Reason = err.Error()
			attempt.Outcome = retryable.outcome
			attempt.UpdatedAt = engine.Now().UTC()
			retryAt := retryable.at
			if retryAt.IsZero() {
				retryAt = attempt.UpdatedAt.Add(time.Minute)
			}
			return errors.Join(err, engine.Store.RetryPreparation(context.WithoutCancel(ctx), attempt, retryAt))
		}

		state := jobs.Failed
		var blocked *BlockedError
		if errors.As(err, &blocked) {
			state = jobs.Blocked
			attempt.Outcome = blocked.Code
			attempt.Question = blocked.Question
		} else if errors.Is(err, context.Canceled) || ctx.Err() == context.Canceled {
			attempt.Outcome = jobs.OutcomeInterrupted
		}

		return errors.Join(err, engine.finish(context.WithoutCancel(ctx), attempt, state, err.Error()))
	}

	// Persist intent before POST: losing its response must never make the
	// import appear safe to submit again after a restart.
	attempt.OutputPath = prepared.OutputPath
	attempt.ImportRequest = prepared.Request
	attempt.HistoryIDBefore = prepared.HistoryIDBefore
	attempt.State = jobs.Importing
	attempt.ImportStartedAt = engine.Now().UTC()
	attempt.UpdatedAt = attempt.ImportStartedAt
	if err := engine.Store.UpdateAttempt(ctx, attempt); err != nil {
		return err
	}

	commandID, submitErr := engine.Adapter.Submit(ctx, attempt.ImportRequest)
	if submitErr != nil {
		attempt.Reason = fmt.Sprintf("import submission uncertain: %v", submitErr)
	} else {
		attempt.CommandID = commandID
	}

	attempt.UpdatedAt = engine.Now().UTC()
	if err := engine.Store.UpdateAttempt(context.WithoutCancel(ctx), attempt); err != nil {
		return errors.Join(submitErr, err)
	}

	return errors.Join(submitErr, engine.reconcile(ctx, attempt))
}

func (engine *Engine) reconcile(ctx context.Context, attempt jobs.Attempt) error {
	err := engine.checkImport(ctx, &attempt)
	if err != nil {
		attempt.Reason = fmt.Sprintf("checking import: %v", err)
	}

	attempt.UpdatedAt = engine.Now().UTC()
	return errors.Join(err, engine.Store.UpdateAttempt(context.WithoutCancel(ctx), attempt))
}

func (engine *Engine) finish(ctx context.Context, attempt jobs.Attempt, state jobs.State, reason string) error {
	attempt.State = state
	attempt.Reason = reason
	if attempt.Outcome == "" {
		attempt.Outcome = jobs.OutcomeOther
	}
	if attempt.Outcome == jobs.OutcomeInterrupted {
		attempt.Question = planning.ResumeRepair()
	}
	attempt.UpdatedAt = engine.Now().UTC()
	return engine.Store.UpdateAttempt(ctx, attempt)
}
