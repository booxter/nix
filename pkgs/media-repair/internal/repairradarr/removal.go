package repairradarr

import (
	"context"

	"github.com/booxter/nix-config/media-repair/internal/jobs"
	"github.com/booxter/nix-config/media-repair/internal/queuefinalize"
	"github.com/booxter/nix-config/media-repair/internal/radarr"
	"github.com/booxter/nix-config/media-repair/internal/repair"
	"github.com/booxter/nix-config/media-repair/internal/servarr"
)

func (adapter *Adapter) Remove(ctx context.Context, job jobs.Job) error {
	return repair.RemoveTracking(ctx, adapter, job)
}

func (adapter *Adapter) FinalizeQueue(ctx context.Context, id int64, options servarr.QueueRemovalOptions) error {
	return adapter.Client.FinalizeQueue(ctx, id, options)
}

func (adapter *Adapter) InspectRemoval(ctx context.Context, key jobs.QueueKey) (jobs.InspectedCase, error) {
	_, assembly, err := adapter.recheckSteps().Read(ctx, key, nil)
	if err != nil {
		return jobs.InspectedCase{}, err
	}
	return encodeCase(assembly)
}

func (adapter *Adapter) RemovalQueue(ctx context.Context) ([]queuefinalize.Entry, error) {
	queue, err := adapter.Client.ReadQueue(ctx)
	if err != nil {
		return nil, err
	}

	entries := make([]queuefinalize.Entry, 0, len(queue))
	for _, record := range queue {
		record, err := radarr.ResolveQueueMovie(ctx, adapter.Client, record)
		if err != nil {
			return nil, err
		}

		entries = append(entries, radarr.FinalizationEntry(record))
	}

	return entries, nil
}
