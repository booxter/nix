package jobs

import (
	"bytes"
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"log/slog"
	"net/url"
	"path/filepath"
	"strings"
	"time"

	"github.com/booxter/nix-config/media-repair/internal/jobs/migrations"
	"github.com/booxter/nix-config/media-repair/internal/planning"
	"github.com/booxter/nix-config/media-repair/internal/servarr"
	"gorm.io/driver/sqlite"
	"gorm.io/gorm"
	"gorm.io/gorm/logger"
)

type Service string

const (
	Radarr Service = "radarr"
	Lidarr Service = "lidarr"
)

type State string

type Outcome string

const (
	OutcomeEvidenceChanged       Outcome = "evidence_changed"
	OutcomePlannerFailed         Outcome = "planner_failed"
	OutcomePlannerRetryScheduled Outcome = "planner_retry_scheduled"
	OutcomeOther                 Outcome = "other"
	OutcomeInterrupted           Outcome = "interrupted"
	OutcomeRuntimeMismatch       Outcome = "runtime_mismatch"
	OutcomeAlreadyReviewed       Outcome = "already_reviewed"
	OutcomeIncompleteDownload    Outcome = "incomplete_download"
	OutcomeQueueNotReady         Outcome = "queue_not_ready"
	OutcomeImportPending         Outcome = "import_pending"
	OutcomeInvalidCueSheet       Outcome = "invalid_cue_sheet"
)

const (
	Observed  State = "observed"
	Ready     State = "ready"
	Running   State = "running"
	Importing State = "importing"
	Imported  State = "imported"
	Blocked   State = "blocked"
	Failed    State = "failed"
	Removed   State = "removed"
	Removing  State = "removing"
)

type Job struct {
	ID         int64   `gorm:"primaryKey"`
	Service    Service `gorm:"uniqueIndex:queue_identity"`
	QueueID    int64   `gorm:"uniqueIndex:queue_identity"`
	DownloadID string  `gorm:"uniqueIndex:queue_identity"`
	Title      string
	// SourceFingerprint identifies the observed case used to authorize execution.
	// PlanningFingerprint ignores assessment noise so an unchanged planning
	// question can reuse its previous result.
	SourceFingerprint    string
	PlanningFingerprint  string
	StableSince          time.Time
	TrackedDownloadState string
	Evidence             json.RawMessage `gorm:"serializer:json"`
	Findings             []string        `gorm:"serializer:json"`
	CollectionError      string
	CollectionOutcome    Outcome
	Plan                 json.RawMessage  `gorm:"serializer:json"`
	PlanResult           *planning.Result `gorm:"serializer:json"`
	// The inbox reads the current question here. Each attempt keeps its own
	// question after the operator answers or the case changes.
	AttemptQuestion  *planning.Question `gorm:"serializer:json"`
	planning.Answer  `gorm:"embedded"`
	RetryAt          time.Time
	PlanningAttempts int
	PendingAction    string
	// A queued deletion pins the fingerprint approved by the operator. An
	// empty value means queue-only removal. Older requests have no value.
	RemovalFingerprint *string
	RemovalBlocklist   bool `gorm:"not null;default:false"`
	AutomaticCleanup   bool `gorm:"not null;default:false"`
	// Retain a successful DELETE acknowledgement while queue confirmation retries.
	RemovalAccepted bool
	Revision        int64
	InQueue         bool
	State           State
	Reason          string
	Outcome         Outcome
	UpdatedAt       time.Time `gorm:"autoUpdateTime:false"`
}

// Older jobs only have a text explanation. Keep it available until the next
// poll replaces it with fresh findings or a successful inspection.
func (job Job) InspectionProblem() string {
	if len(job.Findings) > 0 {
		return strings.Join(job.Findings, ", ")
	}
	return job.CollectionError
}

type Attempt struct {
	JobID            int64 `gorm:"primaryKey;autoIncrement:false"`
	Number           int64 `gorm:"primaryKey;autoIncrement:false"`
	State            State
	Plan             json.RawMessage `gorm:"serializer:json"`
	OutputPath       string
	ImportRequest    json.RawMessage `gorm:"serializer:json"`
	HistoryIDBefore  int64
	CommandID        int64
	ImportStartedAt  time.Time
	ImportTerminalAt time.Time
	ImportReceipt    *servarr.ImportReceipt `gorm:"serializer:json"`
	Question         *planning.Question     `gorm:"serializer:json"`
	Reason           string
	Outcome          Outcome
	StartedAt        time.Time
	UpdatedAt        time.Time `gorm:"autoUpdateTime:false"`
}

type InputProjection func(Service, json.RawMessage) (planning.Inputs, error)

type Store struct {
	db      *gorm.DB
	project InputProjection
}

// Open expects its parent directory to be private and on local storage.
func Open(path string, project InputProjection) (*Store, error) {
	if project == nil {
		return nil, fmt.Errorf("planning input projection is required")
	}
	location := url.URL{Scheme: "file", Path: filepath.Clean(path)}
	location.RawQuery = url.Values{
		"_journal_mode": {"WAL"},
		"_synchronous":  {"FULL"},
		"_busy_timeout": {"5000"},
		"_txlock":       {"immediate"},
	}.Encode()
	db, err := gorm.Open(sqlite.Open(location.String()), &gorm.Config{
		Logger: logger.Default.LogMode(logger.Silent),
	})
	if err != nil {
		return nil, err
	}

	connection, err := db.DB()
	if err != nil {
		return nil, err
	}
	connection.SetMaxOpenConns(1)

	if err := migrations.Run(db, project.fingerprint); err != nil {
		connection.Close()
		return nil, fmt.Errorf("migrate repair database: %w", err)
	}
	return &Store{db: db, project: project}, nil
}

func (project InputProjection) fingerprint(service string, evidence []byte) (string, error) {
	inputs, err := project(Service(service), evidence)
	if err != nil {
		return "", err
	}
	return inputs.Fingerprint(), nil
}

func (store *Store) Close() error {
	connection, err := store.db.DB()
	if err != nil {
		return err
	}
	return connection.Close()
}

func (store *Store) Observe(ctx context.Context, observed Job) (Job, error) {
	var job Job
	err := store.db.WithContext(ctx).Transaction(func(tx *gorm.DB) error {
		identity := Job{Service: observed.Service, QueueID: observed.QueueID, DownloadID: observed.DownloadID}
		err := tx.Where(&identity, "Service", "QueueID", "DownloadID").First(&job).Error
		if errors.Is(err, gorm.ErrRecordNotFound) {
			job = observed
			if observed.Evidence != nil {
				inputs, err := store.planningInputs(observed)
				if err != nil {
					return err
				}
				job.PlanningFingerprint = inputs.Fingerprint()
			}
			job.ID = 0
			job.State = Observed
			job.StableSince = observed.UpdatedAt
			job.InQueue = true
			return tx.Create(&job).Error
		}
		if err != nil {
			return err
		}

		job.Title = observed.Title
		// Queue progress can change while a ready plan keeps its original evidence.
		job.TrackedDownloadState = observed.TrackedDownloadState
		// A blocked import ends the wait requested by authorization.
		// Other retries, including queue removal, keep their own deadlines.
		if job.State == Ready && job.PendingAction == "" && job.Outcome == OutcomeImportPending && observed.TrackedDownloadState == "importBlocked" {
			job.RetryAt = time.Time{}
			job.Reason = ""
			job.Outcome = ""
		}
		job.UpdatedAt = observed.UpdatedAt
		job.InQueue = true
		job.Findings = observed.Findings
		job.CollectionError = observed.CollectionError
		job.CollectionOutcome = observed.CollectionOutcome
		if !active(job.State) && observed.Evidence != nil {
			changed, changes, err := store.observePlanning(&job, observed)
			if err != nil {
				return err
			}
			// A poll may refresh the visible case during removal. Keep the
			// retry deadline or the outstanding confirmation until it is resolved.
			removalPending := job.PendingAction == Delete || job.PendingAction == ConfirmRemoval
			// An answer applies to the source that stopped this attempt, even
			// when its replacement would give the planner the same inputs.
			if !changed && job.AttemptQuestion != nil && job.SourceFingerprint != observed.SourceFingerprint {
				changed = true
				changes = append(changes, "source changed since the repair stopped")
			}
			terminal := job.State == Removed || (job.State == Imported && job.Service != Lidarr)
			if changed && !terminal && !removalPending {
				job.Plan = nil
				job.PlanResult = nil
				job.AttemptQuestion = nil
				job.State = Observed
				job.Reason = strings.Join(changes, ", ")
				job.Outcome = ""
				job.StableSince = observed.UpdatedAt
				job.RetryAt = time.Time{}
				job.PlanningAttempts = 0
				if err := restorePlanning(tx, &job); err != nil {
					return err
				}
				slog.InfoContext(ctx, "planning inputs changed", "service", job.Service,
					"job", job.ID, "changes", strings.Join(changes, ", "))
			}
			// A ready plan belongs to its original full evidence. Import execution
			// revalidates it; assessment noise must not silently replace that case.
			if job.State != Ready || changed {
				// The operator picked from the files or releases offered in that case.
				if job.SourceFingerprint != observed.SourceFingerprint {
					job.SelectedFileID = ""
					job.SelectedReleaseID = 0
				}
				job.SourceFingerprint = observed.SourceFingerprint
				job.Evidence = observed.Evidence
			}
		}

		return tx.Save(&job).Error
	})
	return job, err
}

func (store *Store) Get(ctx context.Context, id int64) (Job, error) {
	var job Job
	err := store.db.WithContext(ctx).First(&job, id).Error
	return job, err
}

func (store *Store) List(ctx context.Context, service Service) ([]Job, error) {
	var jobs []Job
	err := store.db.WithContext(ctx).Where(&Job{Service: service}).Order("id").Find(&jobs).Error
	return jobs, err
}

func (store *Store) Start(ctx context.Context, id int64, at time.Time) (Attempt, error) {
	var attempt Attempt
	err := store.db.WithContext(ctx).Transaction(func(tx *gorm.DB) error {
		var job Job
		if err := tx.First(&job, id).Error; err != nil {
			return err
		}
		if job.State != Ready || job.PendingAction != "" || at.Before(job.RetryAt) {
			return ErrConflict
		}

		var previous Attempt
		err := tx.Where(&Attempt{JobID: id}).Order("number DESC").First(&previous).Error
		if err != nil && !errors.Is(err, gorm.ErrRecordNotFound) {
			return err
		}
		attempt = Attempt{
			JobID:     id,
			Number:    previous.Number + 1,
			State:     Running,
			Plan:      job.Plan,
			StartedAt: at.UTC(),
			UpdatedAt: at.UTC(),
		}
		if err := tx.Create(&attempt).Error; err != nil {
			return err
		}

		job.State = Running
		job.AttemptQuestion = nil
		job.Reason = ""
		job.Outcome = ""
		job.RetryAt = time.Time{}
		job.UpdatedAt = at
		return tx.Save(&job).Error
	})
	return attempt, err
}

// The attempt and its UI-visible job change together. Persist Importing before
// contacting Servarr so recovery checks for an import before resubmitting it.
func (store *Store) UpdateAttempt(ctx context.Context, attempt Attempt) error {
	return store.updateAttempt(ctx, attempt, time.Time{})
}

// RetryPreparation closes a failed preparation attempt and keeps its plan ready.
func (store *Store) RetryPreparation(ctx context.Context, attempt Attempt, retryAt time.Time) error {
	return store.updateAttempt(ctx, attempt, retryAt)
}

func (store *Store) updateAttempt(ctx context.Context, attempt Attempt, retryAt time.Time) error {
	return store.db.WithContext(ctx).Transaction(func(tx *gorm.DB) error {
		var previous Attempt
		if err := tx.Where(&Attempt{JobID: attempt.JobID, Number: attempt.Number}).First(&previous).Error; err != nil {
			return err
		}
		if !active(previous.State) || (!retryAt.IsZero() && previous.State != Running) {
			return ErrConflict
		}

		wasPreparing := previous.State == Running
		previous.State = attempt.State
		previous.Reason = attempt.Reason
		previous.Outcome = attempt.Outcome
		previous.Question = attempt.Question
		previous.UpdatedAt = attempt.UpdatedAt
		previous.OutputPath = attempt.OutputPath
		previous.ImportReceipt = attempt.ImportReceipt
		previous.ImportRequest = attempt.ImportRequest
		previous.HistoryIDBefore = attempt.HistoryIDBefore
		previous.CommandID = attempt.CommandID
		previous.ImportStartedAt = attempt.ImportStartedAt
		previous.ImportTerminalAt = attempt.ImportTerminalAt
		if err := tx.Save(&previous).Error; err != nil {
			return err
		}

		var job Job
		if err := tx.First(&job, attempt.JobID).Error; err != nil {
			return err
		}
		job.State = attempt.State
		job.Reason = attempt.Reason
		job.Outcome = attempt.Outcome
		job.AttemptQuestion = attempt.Question
		job.UpdatedAt = attempt.UpdatedAt
		if wasPreparing && attempt.State == Failed && attempt.Outcome == OutcomeInterrupted {
			if err := resumeInterrupted(tx, &job); err != nil {
				return err
			}
		}
		if !retryAt.IsZero() {
			job.State = Ready
			job.Reason = "retry scheduled: " + attempt.Reason
			job.RetryAt = retryAt
		}
		return tx.Save(&job).Error
	})
}

const maxInterruptionRetries = 3

// Only a preparation stopped before durable import intent can be restarted.
// Ready goes through the normal queue, source and authorization checks again.
func resumeInterrupted(tx *gorm.DB, job *Job) error {
	attempts, err := readAttempts(tx, job.ID)
	if err != nil {
		return err
	}
	if len(attempts) == 0 {
		return nil
	}
	last := attempts[len(attempts)-1]
	if last.State != Failed || last.Outcome != OutcomeInterrupted ||
		!last.ImportStartedAt.IsZero() || len(last.ImportRequest) != 0 || last.CommandID != 0 ||
		len(job.Plan) == 0 || !bytes.Equal(last.Plan, job.Plan) {
		return nil
	}
	// Attempts survive restarts. Transient read failures neither consume nor
	// replenish the budget, and a different plan starts a new sequence.
	interruptions := 0
	for i := len(attempts) - 1; i >= 0 && bytes.Equal(attempts[i].Plan, job.Plan); i-- {
		if attempts[i].Outcome == OutcomeInterrupted {
			interruptions++
		}
	}
	if interruptions > maxInterruptionRetries {
		if last.Question == nil {
			last.Question = planning.ResumeRepair()
			last.Question.Text = fmt.Sprintf("All %d automatic retries were interrupted before import. Try again?", maxInterruptionRetries)
			if err := tx.Save(&last).Error; err != nil {
				return err
			}
		}
		job.AttemptQuestion = last.Question
		return nil
	}

	job.State = Ready
	job.AttemptQuestion = nil
	job.RetryAt = time.Time{}
	job.Reason = fmt.Sprintf("Preparation was interrupted. Repairr will recheck the files before retry %d of %d.", interruptions, maxInterruptionRetries)
	return nil
}

func (store *Store) Attempts(ctx context.Context, id int64) ([]Attempt, error) {
	return readAttempts(store.db.WithContext(ctx), id)
}

func readAttempts(db *gorm.DB, id int64) ([]Attempt, error) {
	var attempts []Attempt
	err := db.Where(&Attempt{JobID: id}).Order("number").Find(&attempts).Error
	return attempts, err
}

// Read one snapshot so a client sees a confirmed job and its receipt together.
func (store *Store) JobWithAttempts(ctx context.Context, id int64) (Job, []Attempt, error) {
	var job Job
	var attempts []Attempt
	err := store.db.WithContext(ctx).Transaction(func(tx *gorm.DB) error {
		if err := tx.First(&job, id).Error; err != nil {
			return err
		}
		var err error
		attempts, err = readAttempts(tx, id)
		return err
	})
	return job, attempts, err
}

func (store *Store) LatestAttempt(ctx context.Context, id int64) (Attempt, error) {
	var attempt Attempt
	err := store.db.WithContext(ctx).Where(&Attempt{JobID: id}).Order("number DESC").First(&attempt).Error
	return attempt, err
}

var ErrConflict = errors.New("job changed or operation is not valid in its current state")
var ErrNotFound = gorm.ErrRecordNotFound

func active(state State) bool {
	return state == Running || state == Importing || state == Removing
}
