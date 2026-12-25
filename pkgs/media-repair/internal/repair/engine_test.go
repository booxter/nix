package repair

import (
	"context"
	"encoding/json"
	"errors"
	"net/http"
	"path/filepath"
	"testing"
	"time"

	"github.com/booxter/nix-config/media-repair/internal/jobs"
	"github.com/booxter/nix-config/media-repair/internal/pipeline"
	"github.com/booxter/nix-config/media-repair/internal/planning"
	"github.com/booxter/nix-config/media-repair/internal/servarr"
	"go.opentelemetry.io/otel/codes"
	sdktrace "go.opentelemetry.io/otel/sdk/trace"
	"go.opentelemetry.io/otel/sdk/trace/tracetest"
)

func TestRecheckStopsBeforePreparingMedia(t *testing.T) {
	for _, service := range []jobs.Service{jobs.Radarr, jobs.Lidarr} {
		for _, test := range []struct {
			name     string
			findings []string
			err      error
			state    jobs.State
			outcome  jobs.Outcome
		}{
			{name: "incomplete download", findings: []string{"incomplete_download"}, state: jobs.Blocked, outcome: jobs.OutcomeIncompleteDownload},
			{name: "import already started", findings: []string{"unsupported_queue_state"}, state: jobs.Blocked, outcome: jobs.OutcomeQueueNotReady},
			{name: "inspection failed", err: errors.New("cannot inspect files"), state: jobs.Failed, outcome: jobs.OutcomeOther},
		} {
			t.Run(string(service)+"/"+test.name, func(t *testing.T) {
				engine, adapter, job := readyJobFixture(t, service)
				adapter.findings, adapter.inspectionError = test.findings, test.err
				if err := engine.Run(t.Context(), job.ID); err == nil {
					t.Fatal("expected recheck to stop the repair")
				}
				current, err := engine.Store.Get(t.Context(), job.ID)
				if err != nil || current.State != test.state || current.Outcome != test.outcome {
					t.Fatalf("job = %+v, error = %v", current, err)
				}
				if adapter.repairs != 0 || adapter.submissions != 0 {
					t.Fatal("recheck failure allowed media preparation or import")
				}
			})
		}
	}
}

func TestImportGracePrecedesSavedSelectionChecks(t *testing.T) {
	engine, adapter, job := fixture(t)
	now := job.StableSince.Add(time.Minute)
	engine.Now = func() time.Time { return now }
	engine.ImportGrace = 15 * time.Minute
	adapter.queueState = "importPending"
	adapter.authorizeError = &BlockedError{Reason: "source changed", Code: jobs.OutcomeEvidenceChanged}
	if err := engine.Run(t.Context(), job.ID); err == nil {
		t.Fatal("expected pending import to delay the repair")
	}
	current, err := engine.Store.Get(t.Context(), job.ID)
	if err != nil || current.State != jobs.Ready || current.Outcome != jobs.OutcomeImportPending {
		t.Fatalf("job = %+v, error = %v", current, err)
	}

	now = job.StableSince.Add(engine.ImportGrace)
	if err := engine.Run(t.Context(), job.ID); err == nil {
		t.Fatal("expected changed evidence to block the repair after grace")
	}
	current, err = engine.Store.Get(t.Context(), job.ID)
	if err != nil || current.State != jobs.Blocked || current.Outcome != jobs.OutcomeEvidenceChanged {
		t.Fatalf("job = %+v, error = %v", current, err)
	}
	if adapter.repairs != 0 || adapter.submissions != 0 {
		t.Fatal("changed evidence allowed media preparation or import")
	}
}

func TestFailedAttemptRecordsItsErrorInTrace(t *testing.T) {
	engine, adapter, job := fixture(t)
	recorder := tracetest.NewSpanRecorder()
	provider := sdktrace.NewTracerProvider(sdktrace.WithSpanProcessor(recorder))
	defer provider.Shutdown(context.Background())
	engine.Tracer = provider.Tracer("test")
	adapter.prepareError = context.DeadlineExceeded
	if err := engine.Run(context.Background(), job.ID); !errors.Is(err, context.DeadlineExceeded) {
		t.Fatalf("error: %v", err)
	}
	spans := recorder.Ended()
	if len(spans) != 1 {
		t.Fatalf("attempt spans: got %d, want 1", len(spans))
	}
	if spans[0].Status().Code != codes.Error {
		t.Fatalf("attempt status: %v", spans[0].Status())
	}
	if len(spans[0].Events()) != 1 {
		t.Fatalf("exception events: %v", spans[0].Events())
	}
	if spans[0].EndTime().Before(spans[0].StartTime()) {
		t.Fatal("invalid attempt duration")
	}
}

func TestRepairImportsAndKeepsUIStateCurrent(t *testing.T) {
	engine, adapter, job := fixture(t)
	ctx := context.Background()
	if err := engine.Run(ctx, job.ID); err != nil {
		t.Fatal(err)
	}
	assertState(t, engine, job.ID, jobs.Importing)
	attempt, err := engine.Store.LatestAttempt(ctx, job.ID)
	if err != nil {
		t.Fatal(err)
	}
	if attempt.CommandID != 12 || attempt.HistoryIDBefore != 7 || attempt.OutputPath != "/repaired/movie.mkv" {
		t.Fatalf("missing import recovery evidence: %+v", attempt)
	}
	// History still proves the import after Servarr drops the command.
	adapter.command = servarr.Command{}
	adapter.imported = []servarr.ImportedFile{importReceipt(engine.Now())}
	if err := engine.Run(ctx, job.ID); err != nil {
		t.Fatal(err)
	}
	assertState(t, engine, job.ID, jobs.Imported)
	if err := engine.Run(ctx, job.ID); err != nil {
		t.Fatal(err)
	}
	if adapter.repairs != 1 || adapter.submissions != 1 {
		t.Fatal("repeated completed repair")
	}
}

func TestUncertainSubmissionIsReconciledAfterRestartWithoutResubmission(t *testing.T) {
	engine, adapter, job := fixture(t)
	ctx := context.Background()
	adapter.submitError = context.DeadlineExceeded
	if err := engine.Run(ctx, job.ID); err == nil {
		t.Fatal("lost submission error")
	}
	assertState(t, engine, job.ID, jobs.Importing)
	// Servarr can remove the queue entry before Repairr sees import history.
	if err := engine.Store.ReconcileQueue(ctx, job.Service, nil, engine.Now()); err != nil {
		t.Fatal(err)
	}
	service := &waitingService{fakeAdapter: *adapter}
	restarted := Scheduler{
		Store: engine.Store, Name: job.Service, Service: service, Now: engine.Now,
		Disabled: func() (bool, error) { return true, nil },
	}
	if err := restarted.advance(ctx); err != nil {
		t.Fatal(err)
	}
	assertState(t, engine, job.ID, jobs.Importing)
	service.imported = []servarr.ImportedFile{importReceipt(engine.Now())}
	if err := restarted.advance(ctx); err != nil {
		t.Fatal(err)
	}
	assertState(t, engine, job.ID, jobs.Imported)
	if service.submissions != 1 {
		t.Fatal("repeated uncertain POST")
	}
}

func TestInterruptedRepairRechecksBeforeSubmitting(t *testing.T) {
	for _, service := range []jobs.Service{jobs.Radarr, jobs.Lidarr} {
		t.Run(string(service), func(t *testing.T) {
			engine, adapter, job := readyJobFixture(t, service)
			ctx := t.Context()
			if _, err := engine.Store.Start(ctx, job.ID, engine.Now()); err != nil {
				t.Fatal(err)
			}
			// A crashed worker may have left a partial output.
			if err := engine.Run(ctx, job.ID); err != nil {
				t.Fatal(err)
			}
			retry, err := engine.Store.Get(ctx, job.ID)
			if err != nil || retry.State != jobs.Ready || retry.AttemptQuestion != nil {
				t.Fatalf("recovered job = %+v, error = %v", retry, err)
			}
			adapter.authorizeError = &BlockedError{Reason: "source changed"}
			if err := engine.Run(ctx, job.ID); err == nil {
				t.Fatal("retried without checking the changed source")
			}
			assertState(t, engine, job.ID, jobs.Blocked)
			if adapter.repairs != 0 || adapter.submissions != 0 {
				t.Fatal("used interrupted output")
			}
		})
	}
}

func TestCanceledPreparationRetriesFromScratch(t *testing.T) {
	for _, phase := range []string{"authorization", "transform", "history"} {
		t.Run(phase, func(t *testing.T) {
			engine, adapter, job := fixture(t)
			failure := map[string]*error{
				"authorization": &adapter.authorizeError,
				"transform":     &adapter.prepareError,
				"history":       &adapter.preparationHistoryError,
			}[phase]
			*failure = context.Canceled
			if err := engine.Run(t.Context(), job.ID); !errors.Is(err, context.Canceled) {
				t.Fatal("expected cancellation", err)
			}
			*failure = nil
			if err := engine.Run(t.Context(), job.ID); err != nil {
				t.Fatal(err)
			}
			assertState(t, engine, job.ID, jobs.Importing)
			if adapter.submissions != 1 || (phase != "authorization" && adapter.repairs != 2) {
				t.Fatalf("prepared %d times, submitted %d times", adapter.repairs, adapter.submissions)
			}
		})
	}
}

func TestInterruptionLimitSurvivesPollsAndResetsForNewPlan(t *testing.T) {
	engine, adapter, job := fixture(t)
	ctx := t.Context()
	adapter.prepareError = context.Canceled
	for i := 1; i <= 4; i++ {
		if err := engine.Run(ctx, job.ID); !errors.Is(err, context.Canceled) {
			t.Fatalf("attempt %d: %v", i, err)
		}
		current, err := engine.Store.Observe(ctx, job)
		if err != nil {
			t.Fatal(err)
		}
		if i <= 3 && (current.State != jobs.Ready || current.AttemptQuestion != nil) {
			t.Fatalf("stopped early after %d interruptions: %+v", i, current)
		}
	}
	stopped, err := engine.Store.Get(ctx, job.ID)
	if err != nil || stopped.State != jobs.Failed || stopped.AttemptQuestion == nil ||
		stopped.AttemptQuestion.Kind != planning.Retry || adapter.submissions != 0 {
		t.Fatalf("expected operator review: %+v, %v", stopped, err)
	}

	// A different source may offer the same operations to the planner.
	job.SourceFingerprint = "replacement"
	current, err := engine.Store.Observe(ctx, job)
	if err != nil || current.AttemptQuestion != nil {
		t.Fatalf("replacement inherited the resume question: %+v, %v", current, err)
	}
	if err := engine.Store.RequestReconsideration(ctx, stopped, stopped.Answer, engine.Now()); !errors.Is(err, jobs.ErrConflict) {
		t.Fatalf("stale resume request: %v", err)
	}
	current.Plan = json.RawMessage(`{"action":"join","files":["replacement"]}`)
	current.State = jobs.Ready
	if err := engine.Store.FinishPlanning(ctx, current); err != nil {
		t.Fatal(err)
	}
	if err := engine.Run(ctx, job.ID); !errors.Is(err, context.Canceled) {
		t.Fatal(err)
	}
	current, err = engine.Store.Get(ctx, job.ID)
	if err != nil || current.State != jobs.Ready || current.AttemptQuestion != nil {
		t.Fatalf("new plan inherited exhausted retries: %+v, %v", current, err)
	}
}

func TestRepairRejectionAndFailureNeverSubmitImports(t *testing.T) {
	for _, test := range []struct {
		name                    string
		authorizeError          error
		prepareError            error
		preparationHistoryError error
		state                   jobs.State
	}{
		{name: "incompatible sources", authorizeError: &BlockedError{Reason: "mixed time bases"}, state: jobs.Blocked},
		{name: "media command failed", prepareError: errors.New("ffmpeg failed"), state: jobs.Failed},
		{name: "media command timed out", prepareError: context.DeadlineExceeded, state: jobs.Failed},
		{name: "authorization rejected", authorizeError: &servarr.HTTPError{StatusCode: http.StatusBadRequest}, state: jobs.Failed},
		{name: "history rejected", preparationHistoryError: &servarr.HTTPError{StatusCode: http.StatusBadRequest}, state: jobs.Failed},
	} {
		t.Run(test.name, func(t *testing.T) {
			engine, adapter, job := fixture(t)
			adapter.authorizeError = test.authorizeError
			adapter.prepareError = test.prepareError
			adapter.preparationHistoryError = test.preparationHistoryError
			if err := engine.Run(context.Background(), job.ID); err == nil {
				t.Fatal("expected the attempt to stop")
			}
			assertState(t, engine, job.ID, test.state)
			if test.authorizeError != nil && adapter.repairs != 0 {
				t.Fatal("prepared media for a rejected plan")
			}
			if adapter.submissions != 0 {
				t.Fatal("imported rejected output")
			}
		})
	}
}

func TestHistoryOutageDoesNotMakeImportRetryable(t *testing.T) {
	engine, adapter, job := fixture(t)
	ctx := context.Background()
	now := engine.Now()
	engine.Now = func() time.Time { return now }
	adapter.command.Status = servarr.CommandCompleted
	adapter.command.Result = servarr.CommandResultSuccessful
	adapter.historyError = context.DeadlineExceeded
	if err := engine.Run(ctx, job.ID); err == nil {
		t.Fatal("lost history error")
	}
	assertState(t, engine, job.ID, jobs.Importing)
	planned, err := engine.Store.Get(ctx, job.ID)
	if err != nil {
		t.Fatal(err)
	}
	planned.State = jobs.Ready
	planned.UpdatedAt = engine.Now()
	if err := engine.Store.FinishPlanning(ctx, planned); !errors.Is(err, jobs.ErrConflict) {
		t.Fatalf("uncertain import became retryable: %v", err)
	}
	// Even after a long outage, allow history time to catch up from the
	// first poll that sees the finished command.
	now = now.Add(time.Hour)
	adapter.historyError = nil
	if err := engine.Run(ctx, job.ID); err != nil {
		t.Fatal(err)
	}
	assertState(t, engine, job.ID, jobs.Importing)

	now = now.Add(30 * time.Second)
	if err := engine.Run(ctx, job.ID); err != nil {
		t.Fatal(err)
	}
	assertState(t, engine, job.ID, jobs.Failed)
}

type fakeAdapter struct {
	store           *jobs.Store
	jobID           int64
	repairs         int
	submissions     int
	imported        []servarr.ImportedFile
	targets         []ImportTarget
	command         servarr.Command
	queue           []jobs.QueueKey
	queueState      string
	findings        []string
	inspectionError error

	authorizeError          error
	prepareError            error
	preparationHistoryError error
	submitError             error
	historyError            error
}

func (adapter *fakeAdapter) ImportSteps() ImportFlow {
	return ImportSteps[jobs.QueueKey, string, string, json.RawMessage]{
		Recheck: RecheckSteps[jobs.QueueKey, string]{
			ReadQueue:   func(context.Context) ([]jobs.QueueKey, error) { return adapter.queue, nil },
			Key:         func(key jobs.QueueKey) jobs.QueueKey { return key },
			ImportState: func(jobs.QueueKey) string { return adapter.queueState },
			Inspect: func(context.Context, jobs.QueueKey, json.RawMessage) pipeline.Result[string] {
				if adapter.inspectionError != nil || len(adapter.findings) != 0 {
					return pipeline.Result[string]{Err: adapter.inspectionError, Findings: adapter.findings}
				}
				path := "/repaired/movie.mkv"
				return pipeline.Result[string]{Case: &path}
			},
		},
		Authorize: adapter.authorize, PrepareImport: adapter.prepareImport,
		ReadHistory: adapter.readImportHistory,
	}
}

func (adapter *fakeAdapter) authorize(_ context.Context, _ jobs.Job, _ json.RawMessage, fresh string) (string, error) {
	return fresh, adapter.authorizeError
}

func (adapter *fakeAdapter) prepareImport(_ context.Context, _ jobs.Attempt, path string) (ImportRequest[json.RawMessage], error) {
	adapter.repairs++
	return ImportRequest[json.RawMessage]{OutputPath: path, Command: json.RawMessage(`{"path":"/repaired/movie.mkv"}`)}, adapter.prepareError
}

func (adapter *fakeAdapter) readImportHistory(context.Context, json.RawMessage) ([]servarr.ImportedFile, error) {
	return []servarr.ImportedFile{{HistoryID: 7}}, adapter.preparationHistoryError
}

func (adapter *fakeAdapter) Submit(ctx context.Context, request json.RawMessage) (int64, error) {
	job, err := adapter.store.Get(ctx, adapter.jobID)
	if err != nil {
		return 0, err
	}
	attempt, err := adapter.store.LatestAttempt(ctx, job.ID)
	if err != nil {
		return 0, err
	}
	if job.State != jobs.Importing || string(attempt.ImportRequest) != string(request) {
		return 0, errors.New("submission preceded durable import intent")
	}
	adapter.submissions++
	return 12, adapter.submitError
}

func (adapter *fakeAdapter) ConfirmationSteps() ConfirmationSteps {
	return ConfirmationSteps{
		ReadImportEvidence: func(context.Context, json.RawMessage) (ImportEvidence, error) {
			return ImportEvidence{Targets: adapter.targets, History: adapter.imported}, adapter.historyError
		},
		ReadCommandStatus: func(_ context.Context, id int64) (servarr.Command, error) {
			if id != adapter.command.ID {
				return servarr.Command{}, errors.New("unknown import command")
			}
			return adapter.command, nil
		},
	}
}

func fixture(t *testing.T) (*Engine, *fakeAdapter, jobs.Job) {
	t.Helper()
	return readyJobFixture(t, jobs.Radarr)
}

func readyJobFixture(t *testing.T, service jobs.Service) (*Engine, *fakeAdapter, jobs.Job) {
	t.Helper()
	store, err := jobs.Open(filepath.Join(t.TempDir(), "jobs.db"), testInputs)
	if err != nil {
		t.Fatal(err)
	}
	t.Cleanup(func() {
		if err := store.Close(); err != nil {
			t.Error(err)
		}
	})
	ctx := context.Background()
	job, err := store.Observe(ctx, jobs.Job{
		Service: service, QueueID: 42, DownloadID: "download", SourceFingerprint: "source",
		Evidence: json.RawMessage(`{"files":"source"}`), UpdatedAt: time.Now().UTC(),
	})
	if err != nil {
		t.Fatal(err)
	}
	job.State = jobs.Ready
	job.Plan = json.RawMessage(`{"action":"join"}`)
	job.UpdatedAt = time.Now()
	if err := store.FinishPlanning(ctx, job); err != nil {
		t.Fatal(err)
	}
	adapter := &fakeAdapter{
		store: store, jobID: job.ID,
		command: servarr.Command{ID: 12, Status: servarr.CommandQueued},
		queue:   []jobs.QueueKey{job.QueueKey()},
		targets: []ImportTarget{{
			DroppedPath: "/repaired/movie.mkv",
			Matches:     func(file servarr.ImportedFile) bool { return file.MovieFileID == 42 },
		}},
	}
	return &Engine{Store: store, Adapter: adapter, Now: time.Now}, adapter, job
}

func importReceipt(at time.Time) servarr.ImportedFile {
	return servarr.ImportedFile{
		HistoryID: 8, MovieFileID: 42, DroppedPath: "/repaired/movie.mkv", OccurredAt: at,
	}
}

func assertState(t *testing.T, engine *Engine, id int64, state jobs.State) {
	t.Helper()
	ctx := context.Background()
	job, err := engine.Store.Get(ctx, id)
	if err != nil || job.State != state {
		t.Fatalf("job: %+v, %v; want %s", job, err, state)
	}
	attempt, err := engine.Store.LatestAttempt(ctx, id)
	if err != nil || attempt.State != state {
		t.Fatalf("attempt: %+v, %v; want %s", attempt, err, state)
	}
}
