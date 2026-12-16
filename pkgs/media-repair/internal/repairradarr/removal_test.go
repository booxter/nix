package repairradarr

import (
	"context"
	"errors"
	"slices"
	"testing"

	"github.com/booxter/nix-config/media-repair/internal/controller"
	"github.com/booxter/nix-config/media-repair/internal/jobs"
	"github.com/booxter/nix-config/media-repair/internal/servarr"
)

type removalClient struct {
	Client
	queue    []controller.RadarrQueueRecord
	conflict error
}

func (client *removalClient) ReadQueue(context.Context) ([]controller.RadarrQueueRecord, error) {
	return slices.Clone(client.queue), nil
}

func (client *removalClient) RecoverMovieID(context.Context, string) (int64, bool, error) {
	return 0, false, client.conflict
}

func (client *removalClient) FinalizeQueue(_ context.Context, id int64, _ servarr.QueueRemovalOptions) error {
	client.queue = slices.DeleteFunc(client.queue, func(record controller.RadarrQueueRecord) bool {
		return record.ID == id
	})
	return nil
}

func TestConflictingHistoryOnlyBlocksItsOwnRemoval(t *testing.T) {
	client := &removalClient{
		conflict: errors.New("conflicting movie IDs"),
		queue: []controller.RadarrQueueRecord{
			{ID: 1, DownloadID: "ambiguous", Status: "completed", TrackedDownloadStatus: "warning"},
			{ID: 2, DownloadID: "known", MovieID: new(int64(42)), Status: "completed", TrackedDownloadStatus: "warning"},
		},
	}
	adapter := Adapter{Client: client}
	known := jobs.Job{QueueID: 2, DownloadID: "known", RemovalFingerprint: new("")}
	if err := adapter.Remove(t.Context(), known); err != nil {
		t.Fatal(err)
	}

	ambiguous := jobs.Job{QueueID: 1, DownloadID: "ambiguous", RemovalFingerprint: new("")}
	if err := adapter.Remove(t.Context(), ambiguous); !errors.Is(err, client.conflict) {
		t.Fatalf("ambiguous removal returned %v", err)
	}
	if len(client.queue) != 1 || client.queue[0].ID != 1 {
		t.Fatalf("remaining queue = %+v", client.queue)
	}
}
