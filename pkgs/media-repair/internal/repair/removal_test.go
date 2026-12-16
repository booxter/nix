package repair

import (
	"context"
	"errors"
	"testing"
	"time"

	"github.com/booxter/nix-config/media-repair/internal/jobs"
	"github.com/booxter/nix-config/media-repair/internal/queuefinalize"
	"github.com/booxter/nix-config/media-repair/internal/servarr"
)

type removalQueue struct {
	entries           []queuefinalize.Entry
	retain            bool
	downloadPresent   bool
	blocklisted       bool
	fingerprint       string
	hidden            bool
	loseReply         bool
	confirmationError error
	queueError        error
	removals          int
}

func (queue *removalQueue) InspectRemoval(context.Context, jobs.QueueKey) (jobs.InspectedCase, error) {
	return jobs.InspectedCase{Fingerprint: queue.fingerprint}, nil
}

func (queue *removalQueue) RemovalEntry(ctx context.Context, key jobs.QueueKey) (queuefinalize.Entry, error) {
	return ReadQueueEntry(ctx, key, queue.readQueue, func(entry queuefinalize.Entry) jobs.QueueKey {
		return jobs.QueueKey{QueueID: entry.QueueID, DownloadID: entry.DownloadID}
	})
}

func (queue *removalQueue) readQueue(context.Context) ([]queuefinalize.Entry, error) {
	if queue.hidden {
		return nil, nil
	}
	return queue.entries, queue.queueError
}

func (queue *removalQueue) FinalizeQueue(_ context.Context, id int64, options servarr.QueueRemovalOptions) error {
	queue.removals++
	for index, entry := range queue.entries {
		if entry.QueueID == id {
			queue.blocklisted = options.Blocklist
			if options.RemoveFromClient {
				queue.downloadPresent = false
			}
			if queue.retain {
				queue.entries[index].QueueID++
			} else {
				queue.entries = append(queue.entries[:index], queue.entries[index+1:]...)
			}
			break
		}
	}
	if queue.loseReply {
		return context.DeadlineExceeded
	}
	queue.queueError = queue.confirmationError
	return nil
}

func TestRemovalCleansSABnzbdAndPreservesOtherDownloads(t *testing.T) {
	for _, test := range []struct {
		name         string
		protocol     string
		client       string
		wantRetained bool
	}{
		{"sabnzbd", "usenet", "SABnzbd", false},
		{"torrent", "torrent", "Transmission", true},
		{"other usenet", "usenet", "NZBGet", true},
		{"missing client", "usenet", "", true},
		{"wrong protocol", "torrent", "SABnzbd", true},
	} {
		t.Run(test.name, func(t *testing.T) {
			queue := &removalQueue{
				downloadPresent: true,
				fingerprint:     "movie",
				entries: []queuefinalize.Entry{{
					QueueID: 20, DownloadID: "download", SubjectID: 1,
					Status: "completed", TrackedDownloadStatus: "warning",
					Protocol: test.protocol, DownloadClient: test.client,
				}},
			}
			err := RemoveTracking(context.Background(), queue, jobs.Job{QueueID: 20, DownloadID: "download", RemovalFingerprint: new("movie")})
			if err != nil {
				t.Fatal(err)
			}
			if len(queue.entries) != 0 || queue.downloadPresent != test.wantRetained {
				t.Fatalf("queue = %+v, download retained = %t", queue.entries, queue.downloadPresent)
			}
		})
	}
}

func TestRemovalFollowsChangedQueueID(t *testing.T) {
	for _, retain := range []bool{false, true} {
		queue := &removalQueue{retain: retain, entries: []queuefinalize.Entry{
			{QueueID: 20, DownloadID: "download", Status: "completed", TrackedDownloadStatus: "warning", SubjectID: 1},
		}}
		err := RemoveTracking(context.Background(), queue, jobs.Job{QueueID: 10, DownloadID: "download", RemovalFingerprint: new("")})
		if (err != nil) != retain {
			t.Fatalf("retain=%t: removal result %v, queue %+v", retain, err, queue.entries)
		}
		if !retain && len(queue.entries) != 0 {
			t.Fatal("reported removal without deleting the current entry")
		}
	}
}

func TestAutomaticCleanupKeepsReleaseAvailable(t *testing.T) {
	engine, _, job := readyJobFixture(t, jobs.Lidarr)
	if err := engine.Store.RequestCleanup(t.Context(), job, engine.Now()); err != nil {
		t.Fatal(err)
	}
	request, err := engine.Store.StartRemoval(t.Context(), job.ID, engine.Now())
	if err != nil {
		t.Fatal(err)
	}
	queue := &removalQueue{entries: []queuefinalize.Entry{{
		QueueID: job.QueueID, DownloadID: job.DownloadID, SubjectID: 1,
		Status: "completed", TrackedDownloadStatus: "warning",
	}}}
	if err := RemoveTracking(t.Context(), queue, request); err != nil {
		t.Fatal(err)
	}
	if queue.blocklisted || len(queue.entries) != 0 {
		t.Fatalf("unexpected cleanup: %+v", queue)
	}
}

func TestAbsentUninspectedDownloadCompletesOnlyAutomaticCleanup(t *testing.T) {
	ctx := t.Context()
	engine, _, _ := readyJobFixture(t, jobs.Radarr)
	queue := &removalQueue{}
	scheduler := &Scheduler{
		Store: engine.Store, Name: jobs.Radarr, Now: engine.Now,
		Service: &removalService{queue: queue},
	}

	job, err := engine.Store.Observe(ctx, jobs.Job{Service: jobs.Radarr, QueueID: 7, DownloadID: "absent"})
	if err != nil {
		t.Fatal(err)
	}
	if err := engine.Store.RequestRemoval(ctx, job, false, engine.Now()); err != nil {
		t.Fatal(err)
	}

	cleanup, err := engine.Store.Observe(ctx, jobs.Job{Service: jobs.Radarr, QueueID: 8, DownloadID: "gone"})
	if err != nil {
		t.Fatal(err)
	}
	if err := engine.Store.RequestCleanup(ctx, cleanup, engine.Now()); err != nil {
		t.Fatal(err)
	}

	if err := scheduler.removeRequested(ctx); !errors.Is(err, errQueueItemAbsent) {
		t.Fatalf("expected an absent operator target, got %v", err)
	}
	waiting := readRemovalJob(t, scheduler, job.ID)
	if waiting.State != jobs.Blocked || waiting.PendingAction != jobs.Delete {
		t.Fatalf("lost operator request: %+v", waiting)
	}
	removed := readRemovalJob(t, scheduler, cleanup.ID)
	if removed.State != jobs.Removed || removed.PendingAction != "" || removed.InQueue || queue.removals != 0 {
		t.Fatalf("unexpected cleanup result: %+v", removed)
	}
}

func TestAutomaticCleanupPropagatesQueueReadFailure(t *testing.T) {
	job := jobs.Job{QueueID: 10, DownloadID: "download", AutomaticCleanup: true}
	queue := &removalQueue{queueError: context.DeadlineExceeded}
	if err := RemoveTracking(t.Context(), queue, job); !errors.Is(err, context.DeadlineExceeded) {
		t.Fatalf("queue read failure returned %v", err)
	}
}

func TestLegacyRemovalWaitsForAVisibleQueueEntry(t *testing.T) {
	job := jobs.Job{QueueID: 10, DownloadID: "download"}
	queue := &removalQueue{entries: []queuefinalize.Entry{
		{QueueID: 10, DownloadID: "download", Status: "completed", TrackedDownloadStatus: "warning", SubjectID: 1},
	}}
	var notice *jobs.RemovalNeedsConfirmation
	if err := RemoveTracking(context.Background(), queue, job); !errors.As(err, &notice) || len(queue.entries) != 1 {
		t.Fatalf("legacy request with no saved approval: %v, queue %+v", err, queue.entries)
	}
	queue.entries = nil
	if err := RemoveTracking(context.Background(), queue, job); err == nil {
		t.Fatal("absence completed an unacknowledged removal")
	}
}

func TestAcknowledgedRemovalSurvivesConfirmationOutage(t *testing.T) {
	for _, app := range []jobs.Service{jobs.Radarr, jobs.Lidarr} {
		t.Run(string(app), func(t *testing.T) {
			scheduler, queue, job := removalFixture(t, app)
			queue.confirmationError = context.DeadlineExceeded
			if err := scheduler.removeRequested(t.Context()); err == nil {
				t.Fatal("lost queue confirmation error")
			}
			waiting := readRemovalJob(t, scheduler, job.ID)
			if waiting.State != jobs.Blocked || waiting.PendingAction != jobs.Delete || queue.removals != 1 {
				t.Fatalf("confirmation outage lost pending removal: %+v", waiting)
			}

			queue.queueError = nil
			scheduler.Now = func() time.Time { return waiting.RetryAt }
			if err := scheduler.removeRequested(t.Context()); err != nil {
				t.Fatal(err)
			}
			removed := readRemovalJob(t, scheduler, job.ID)
			if removed.State != jobs.Removed || removed.PendingAction != "" || queue.removals != 1 {
				t.Fatalf("acknowledged removal was repeated or not confirmed: %+v", removed)
			}
		})
	}
}

func TestUnacknowledgedRemovalWaitsForReturn(t *testing.T) {
	for _, app := range []jobs.Service{jobs.Radarr, jobs.Lidarr} {
		for _, failure := range []string{"hidden queue", "lost reply"} {
			t.Run(string(app)+"/"+failure, func(t *testing.T) {
				scheduler, queue, job := removalFixture(t, app)
				entries := append([]queuefinalize.Entry(nil), queue.entries...)
				queue.hidden = failure == "hidden queue"
				queue.loseReply = failure == "lost reply"
				for range 2 {
					if err := scheduler.removeRequested(t.Context()); err == nil {
						t.Fatal("absence completed an unacknowledged removal")
					}
					waiting := readRemovalJob(t, scheduler, job.ID)
					if waiting.State != jobs.Blocked || waiting.PendingAction != jobs.Delete {
						t.Fatalf("lost removal request: %+v", waiting)
					}
					scheduler.Now = func() time.Time { return waiting.RetryAt }
				}
				previousRemovals := queue.removals
				queue.hidden, queue.loseReply = false, false
				queue.entries = entries
				if err := scheduler.removeRequested(t.Context()); err != nil {
					t.Fatal(err)
				}
				removed := readRemovalJob(t, scheduler, job.ID)
				if removed.State != jobs.Removed || removed.PendingAction != "" ||
					queue.removals != previousRemovals+1 {
					t.Fatalf("returned item was not removed: %+v", removed)
				}
			})
		}
	}
}

type removalService struct {
	waitingService
	queue *removalQueue
}

func (service *removalService) Remove(ctx context.Context, job jobs.Job) error {
	return RemoveTracking(ctx, service.queue, job)
}

func removalFixture(t *testing.T, app jobs.Service) (*Scheduler, *removalQueue, jobs.Job) {
	t.Helper()
	engine, _, job := readyJobFixture(t, app)
	queue := &removalQueue{fingerprint: job.SourceFingerprint, entries: []queuefinalize.Entry{{
		QueueID: job.QueueID, DownloadID: job.DownloadID, SubjectID: 1,
		Status: "completed", TrackedDownloadStatus: "warning",
	}}}
	if err := engine.Store.RequestRemoval(t.Context(), job, false, engine.Now()); err != nil {
		t.Fatal(err)
	}
	return &Scheduler{
		Store: engine.Store, Name: app, Now: engine.Now,
		Service: &removalService{queue: queue},
	}, queue, job
}

func readRemovalJob(t *testing.T, scheduler *Scheduler, id int64) jobs.Job {
	t.Helper()
	job, err := scheduler.Store.Get(t.Context(), id)
	if err != nil {
		t.Fatal(err)
	}
	return job
}

func TestRemovalRejectsAmbiguousChangedQueueID(t *testing.T) {
	queue := &removalQueue{entries: []queuefinalize.Entry{
		{QueueID: 20, DownloadID: "download", Status: "completed", TrackedDownloadStatus: "warning", SubjectID: 1},
		{QueueID: 30, DownloadID: "download", Status: "completed", TrackedDownloadStatus: "warning", SubjectID: 2},
	}}
	err := RemoveTracking(context.Background(), queue, jobs.Job{QueueID: 10, DownloadID: "download"})
	if err == nil || len(queue.entries) != 2 {
		t.Fatalf("ambiguous download removed: %v, %+v", err, queue.entries)
	}
}
