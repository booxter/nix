package repairradarr

import (
	"context"
	"encoding/json"
	"fmt"

	"github.com/booxter/nix-config/media-repair/internal/casebuilder"
	"github.com/booxter/nix-config/media-repair/internal/controller"
	"github.com/booxter/nix-config/media-repair/internal/jobs"
	"github.com/booxter/nix-config/media-repair/internal/queuefinalize"
	"github.com/booxter/nix-config/media-repair/internal/radarr"
	"github.com/booxter/nix-config/media-repair/internal/repair"
)

func (adapter *Adapter) Observe(ctx context.Context, saved []jobs.Job) (repair.Observation, error) {
	return repair.QueuePoll[controller.RadarrQueueRecord, casebuilder.Assembly]{
		ReadQueue: adapter.Client.ReadQueue,
		FindComplete: func(ctx context.Context, queue []controller.RadarrQueueRecord) ([]queuefinalize.Entry, error) {
			return radarr.FinalizationCandidates(ctx, adapter.Client, queue)
		},
		NewJob: func(entry controller.RadarrQueueRecord) jobs.Job {
			return jobs.Job{
				QueueID: entry.ID, DownloadID: entry.DownloadID, Title: entry.Title,
				TrackedDownloadState: string(entry.TrackedDownloadState),
			}
		},
		Inspect:    adapter.inspectMovie,
		EncodeCase: encodeCase,
	}.Observe(ctx, saved)
}

func (adapter *Adapter) inspectMovie(ctx context.Context, entry controller.RadarrQueueRecord, saved json.RawMessage) CollectionResult {
	var previous *casebuilder.Assembly
	if len(saved) != 0 {
		var evidence Evidence
		if err := json.Unmarshal(saved, &evidence); err != nil {
			return CollectionResult{Err: fmt.Errorf("read saved movie case: %w", err)}
		}
		assembly := evidence.Assembly()
		previous = &assembly
	}
	return adapter.Inspector.Inspect(ctx, entry, previous)
}

func encodeCase(assembly casebuilder.Assembly) (jobs.InspectedCase, error) {
	data, err := json.Marshal(Evidence{Case: assembly.Request, Snapshot: assembly.LocalSnapshot})
	return jobs.InspectedCase{Fingerprint: assembly.Request.CaseID, Evidence: data}, err
}
