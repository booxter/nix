package repair

import (
	"context"
	"fmt"

	"github.com/booxter/nix-config/media-repair/internal/jobs"
	"github.com/booxter/nix-config/media-repair/internal/queuefinalize"
	"github.com/booxter/nix-config/media-repair/internal/servarr"
)

type QueueRemover interface {
	Blocklisted(context.Context, string) (bool, error)
	RemovalEntry(context.Context, jobs.QueueKey) (queuefinalize.Entry, error)
	InspectRemoval(context.Context, jobs.QueueKey) (jobs.InspectedCase, error)
	FinalizeQueue(context.Context, int64, servarr.QueueRemovalOptions) error
}

func RemoveTracking(ctx context.Context, client QueueRemover, job jobs.Job) error {
	selected, err := client.RemovalEntry(ctx, job.QueueKey())
	if err == errQueueItemAbsent {
		// Require two successful queue reads separated by the removal retry
		// interval. A poll that sees the row again resets the wait.
		if !job.AutomaticCleanup && !job.RemovalAccepted && job.Outcome != jobs.OutcomeRemovalAbsent {
			return jobs.ErrRemovalAbsent
		}
		return verifyBlocklist(ctx, client, job)
	}
	if err != nil {
		return err
	}
	if !selected.Eligible() {
		return fmt.Errorf("queue identity or completion status changed; removal not performed")
	}

	key := jobs.QueueKey{QueueID: selected.QueueID, DownloadID: selected.DownloadID}
	if err := checkRemovalSource(ctx, client, key, job.RemovalFingerprint); err != nil {
		return err
	}

	// Preserve torrents for seeding; only SABnzbd owns disposable download output.
	options := servarr.QueueRemovalOptions{
		RemoveFromClient: selected.Protocol == "usenet" && selected.DownloadClient == "SABnzbd",
		Blocklist:        job.RemovalBlocklist,
	}
	if err := client.FinalizeQueue(ctx, selected.QueueID, options); err != nil {
		return err
	}
	_, err = client.RemovalEntry(ctx, key)
	if err == errQueueItemAbsent {
		err = verifyBlocklist(ctx, client, job)
		if err == nil {
			return nil
		}
	} else if err == nil {
		err = fmt.Errorf("queue removal accepted but the item is still present")
	}
	return &jobs.RemovalAcceptedError{Err: err}
}

func verifyBlocklist(ctx context.Context, client QueueRemover, job jobs.Job) error {
	if !job.RemovalBlocklist {
		return nil
	}
	found, err := client.Blocklisted(ctx, job.DownloadID)
	if err != nil {
		return err
	}
	if !found {
		return jobs.ErrBlocklistUnconfirmed
	}
	return nil
}

// Run on every attempt, including retries after restart. A read failure can
// be retried. A different case needs a new decision from the operator.
func checkRemovalSource(ctx context.Context, client QueueRemover, key jobs.QueueKey, approved *string) error {
	if approved == nil {
		return &jobs.RemovalNeedsConfirmation{}
	}
	if *approved == "" {
		return nil
	}
	current, err := client.InspectRemoval(ctx, key)
	if err != nil {
		return err
	}
	if current.Fingerprint != *approved {
		return &jobs.RemovalNeedsConfirmation{Current: &current}
	}
	return nil
}
