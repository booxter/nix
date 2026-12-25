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

func (adapter *Adapter) Blocklisted(ctx context.Context, downloadID string) (bool, error) {
	return adapter.Client.Blocklisted(ctx, downloadID)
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

func (adapter *Adapter) RemovalEntry(ctx context.Context, key jobs.QueueKey) (queuefinalize.Entry, error) {
	steps := adapter.recheckSteps()
	record, err := repair.ReadQueueEntry(ctx, key, steps.ReadQueue, steps.Key)
	if err != nil {
		return queuefinalize.Entry{}, err
	}

	record, err = radarr.ResolveQueueMovie(ctx, adapter.Client, record)
	if err != nil {
		return queuefinalize.Entry{}, err
	}
	return radarr.FinalizationEntry(record), nil
}
