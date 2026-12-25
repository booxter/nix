package jobs

import (
	"context"
	"encoding/json"
	"errors"
	"path/filepath"
	"testing"
	"time"

	"github.com/booxter/nix-config/media-repair/internal/planning"
)

func TestQueueAbsencePausesPendingWork(t *testing.T) {
	for _, service := range []Service{Radarr, Lidarr} {
		for _, state := range []State{Observed, Ready} {
			t.Run(string(service)+"/"+string(state), func(t *testing.T) {
				ctx := t.Context()
				store := openStore(t, filepath.Join(t.TempDir(), "jobs.db"))
				now := time.Now().UTC()
				job, err := store.Observe(ctx, Job{
					Service: service, QueueID: 10, DownloadID: "download",
					SourceFingerprint: "source", Evidence: json.RawMessage(`{"files":[]}`),
					Answer: planning.Answer{Guidance: "keep this instruction"},
				})
				if err != nil {
					t.Fatal(err)
				}
				job.State = state
				job.Plan = json.RawMessage(`{"action":"join_parts_v1"}`)
				job.Reason = "retry scheduled"
				job.RetryAt = now.Add(time.Minute)
				if err := store.FinishPlanning(ctx, job); err != nil {
					t.Fatal(err)
				}
				if state == Observed {
					if err := store.RequestReconsideration(ctx, job, job.Answer, now); err != nil {
						t.Fatal(err)
					}
				}
				before, err := store.Get(ctx, job.ID)
				if err != nil {
					t.Fatal(err)
				}

				if err := store.ReconcileQueue(ctx, service, nil, now); err != nil {
					t.Fatal(err)
				}
				due, err := store.DueRepairs(ctx, service, now.Add(time.Hour))
				if err != nil || len(due) != 0 {
					t.Fatalf("absent job became runnable: %+v, %v", due, err)
				}

				present := []QueueKey{{QueueID: 20, DownloadID: "download"}}
				if err := store.ReconcileQueue(ctx, service, present, now); err != nil {
					t.Fatal(err)
				}
				returned, err := store.Get(ctx, job.ID)
				if err != nil || !returned.InQueue || returned.QueueID != 20 ||
					returned.State != before.State || returned.Reason != before.Reason ||
					!returned.RetryAt.Equal(before.RetryAt) || returned.Guidance != before.Guidance ||
					returned.PendingAction != before.PendingAction || returned.Revision != before.Revision ||
					string(returned.Plan) != string(before.Plan) {
					t.Fatalf("return lost pending work: before=%+v, after=%+v, error=%v", before, returned, err)
				}
				due, err = store.DueRepairs(ctx, service, now.Add(time.Hour))
				if err != nil || len(due) != 1 || due[0].ID != job.ID {
					t.Fatalf("returned job did not resume: %+v, %v", due, err)
				}
			})
		}
	}
}

func TestQueueDisappearanceAndReturnPreserveRepairFailure(t *testing.T) {
	for _, state := range []State{Blocked, Failed} {
		t.Run(string(state), func(t *testing.T) {
			ctx := context.Background()
			store := openStore(t, filepath.Join(t.TempDir(), "jobs.db"))
			observation := Job{
				Service: Radarr, QueueID: 10, DownloadID: "download",
				SourceFingerprint: "source", Evidence: json.RawMessage(`{"files":[]}`),
			}
			job, err := store.Observe(ctx, observation)
			if err != nil {
				t.Fatal(err)
			}
			plan := json.RawMessage(`{"action":"join_parts_v1"}`)
			if err := finishTestPlan(ctx, store, job.ID, "source", plan, time.Now()); err != nil {
				t.Fatal(err)
			}
			attempt, err := store.Start(ctx, job.ID, time.Now())
			if err != nil {
				t.Fatal(err)
			}
			attempt.State = state
			attempt.Reason = "decision rejected: technical_checks_rejected"
			if err := store.UpdateAttempt(ctx, attempt); err != nil {
				t.Fatal(err)
			}

			if err := store.ReconcileQueue(ctx, Radarr, nil, time.Now()); err != nil {
				t.Fatal(err)
			}
			missing, err := store.Get(ctx, job.ID)
			if err != nil || missing.InQueue || missing.State != state || missing.Reason != attempt.Reason {
				t.Fatalf("disappearance lost failure: %+v, %v", missing, err)
			}

			present := []QueueKey{{QueueID: 20, DownloadID: "download"}}
			if err := store.ReconcileQueue(ctx, Radarr, present, time.Now()); err != nil {
				t.Fatal(err)
			}
			observation.QueueID = 20
			returned, err := store.Observe(ctx, observation)
			if err != nil || returned.ID != job.ID || !returned.InQueue ||
				returned.State != state || returned.Reason != attempt.Reason || string(returned.Plan) != string(plan) {
				t.Fatalf("return lost failure: %+v, %v", returned, err)
			}
			if _, err := store.Start(ctx, job.ID, time.Now()); !errors.Is(err, ErrConflict) {
				t.Fatalf("returned failure allowed an automatic retry: %v", err)
			}
			if err := store.RequestReconsideration(ctx, returned, planning.Answer{Guidance: "try again"}, time.Now()); err != nil {
				t.Fatalf("returned failure cannot be reconsidered: %v", err)
			}
		})
	}
}

func TestQueueIDChangePreservesJobAndPendingDelete(t *testing.T) {
	ctx := context.Background()
	store := openStore(t, filepath.Join(t.TempDir(), "jobs.db"))
	job, err := store.Observe(ctx, Job{Service: Lidarr, QueueID: 10, DownloadID: "download", Answer: planning.Answer{Guidance: "keep guidance"}})
	if err != nil {
		t.Fatal(err)
	}
	if err := store.RequestRemoval(ctx, job, false, time.Now()); err != nil {
		t.Fatal(err)
	}
	present := []QueueKey{{QueueID: 20, DownloadID: "download"}}
	if err := store.ReconcileQueue(ctx, Lidarr, present, time.Now()); err != nil {
		t.Fatal(err)
	}
	observed, err := store.Observe(ctx, Job{Service: Lidarr, QueueID: 20, DownloadID: "download"})
	if err != nil || observed.ID != job.ID || observed.PendingAction != Delete || observed.Guidance != "keep guidance" {
		t.Fatalf("job changed during reassociation: %+v, %v", observed, err)
	}

	requested, err := store.StartRemoval(ctx, job.ID, time.Now())
	if err != nil {
		t.Fatal(err)
	}
	if err := store.FinishRemoval(ctx, requested, nil, time.Now()); err != nil {
		t.Fatal(err)
	}
	if err := store.ReconcileQueue(ctx, Lidarr, present, time.Now()); err != nil {
		t.Fatal(err)
	}
	reappeared, err := store.Get(ctx, job.ID)
	if err != nil || !reappeared.InQueue || reappeared.State != Blocked {
		t.Fatalf("present download stayed removed: %+v, %v", reappeared, err)
	}
	if err := store.RequestRemoval(ctx, reappeared, false, time.Now()); err != nil {
		t.Fatalf("cannot retry deletion: %v", err)
	}
}

func TestMissingQueueEntryStillCompletesPendingRemoval(t *testing.T) {
	ctx := context.Background()
	store := openStore(t, filepath.Join(t.TempDir(), "jobs.db"))
	now := time.Now().UTC()
	job, err := store.Observe(ctx, Job{Service: Radarr, QueueID: 10})
	if err != nil {
		t.Fatal(err)
	}
	if err := store.RequestRemoval(ctx, job, false, now); err != nil {
		t.Fatal(err)
	}
	requested, err := store.StartRemoval(ctx, job.ID, now)
	if err != nil {
		t.Fatal(err)
	}
	if err := store.FinishRemoval(ctx, requested, errors.New("lost response"), now); err != nil {
		t.Fatal(err)
	}
	if err := store.ReconcileQueue(ctx, Radarr, nil, now); err != nil {
		t.Fatal(err)
	}
	due, err := store.DueRemovals(ctx, Radarr, now.Add(time.Hour))
	if err != nil || len(due) != 1 || due[0] != job.ID {
		t.Fatalf("removal no longer scheduled for confirmation: %v, %v", due, err)
	}
}

func TestSharedDownloadKeepsOnlySurvivingRowsActive(t *testing.T) {
	for _, service := range []Service{Radarr, Lidarr} {
		t.Run(string(service), func(t *testing.T) {
			ctx := t.Context()
			store := openStore(t, filepath.Join(t.TempDir(), "jobs.db"))
			var saved []Job
			for _, id := range []int64{10, 20, 30, 40} {
				job, err := store.Observe(ctx, Job{Service: service, QueueID: id, DownloadID: "shared"})
				if err != nil {
					t.Fatal(err)
				}
				saved = append(saved, job)
			}

			for _, remaining := range []int{2, 1, 4} {
				present := QueueKeys(saved[:remaining])
				if err := store.ReconcileQueue(ctx, service, present, time.Now()); err != nil {
					t.Fatal(err)
				}
				for i, original := range saved {
					job, err := store.Get(ctx, original.ID)
					if err != nil || job.InQueue != (i < remaining) || job.QueueKey() != original.QueueKey() {
						t.Fatalf("%d rows left, original row %d: %+v, %v", remaining, original.QueueID, job, err)
					}
				}
			}
		})
	}
}

func TestQueueReconciliationDoesNotMergeAlbumJobs(t *testing.T) {
	ctx := context.Background()
	store := openStore(t, filepath.Join(t.TempDir(), "jobs.db"))
	for _, id := range []int64{10, 20} {
		if _, err := store.Observe(ctx, Job{Service: Lidarr, QueueID: id, DownloadID: "download"}); err != nil {
			t.Fatal(err)
		}
	}
	present := []QueueKey{{QueueID: 30, DownloadID: "download"}}
	if err := store.ReconcileQueue(ctx, Lidarr, present, time.Now()); err == nil {
		t.Fatal("ambiguous albums were reassociated")
	}
	listed, err := store.List(ctx, Lidarr)
	if err != nil || len(listed) != 2 || listed[0].QueueID != 10 || listed[1].QueueID != 20 {
		t.Fatalf("ambiguous reconciliation changed jobs: %+v, %v", listed, err)
	}
	present = []QueueKey{{QueueID: 10, DownloadID: "download"}, {QueueID: 20, DownloadID: "download"}}
	if err := store.ReconcileQueue(ctx, Lidarr, present, time.Now()); err != nil {
		t.Fatalf("distinct known album rows rejected: %v", err)
	}
}
