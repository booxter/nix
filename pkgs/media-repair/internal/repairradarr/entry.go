package repairradarr

import (
	"context"

	"github.com/booxter/nix-config/media-repair/internal/controller"
	"github.com/booxter/nix-config/media-repair/internal/downloadsource"
	"github.com/booxter/nix-config/media-repair/internal/radarr"
)

// resolvedEntry pairs a Radarr queue entry with what we found in the download client.
type resolvedEntry struct {
	record controller.RadarrQueueRecord
	source downloadsource.Inspection
}

// resolve looks up unfinished downloads too, so a single report can explain
// both why Radarr is waiting and whether the download client still lists the download.
func (inspector inspection) resolve(ctx context.Context, record controller.RadarrQueueRecord) (resolvedEntry, error) {
	if inspector.dependencies.Downloads.Supports(record.Protocol, record.DownloadClient) && record.HasDownloadID() {
		var err error
		record, err = radarr.ResolveQueueMovie(ctx, inspector.dependencies.Radarr, record)
		if err != nil {
			return resolvedEntry{}, err
		}
	}
	var saved *downloadsource.SavedSource
	if inspector.previous != nil {
		observation := inspector.previous.LocalSnapshot.Observation
		if observation.Workspace != nil {
			saved = &downloadsource.SavedSource{Correlation: observation.Correlation, Workspace: *observation.Workspace}
		}
	}
	source, err := downloadsource.Inspect(ctx, inspector.dependencies.Downloads, record.DownloadSubject(), saved)
	return resolvedEntry{record: record, source: source}, err
}

// queueFindings reports why the queue entry should be skipped, even if its download was found.
func (entry resolvedEntry) queueFindings() []string {
	var findings []string
	for _, reason := range entry.record.RejectionReasons(entry.source.Supported) {
		findings = append(findings, string(reason))
	}
	return findings
}

// sourceFindings explains what is missing or inconsistent about the movie and its download.
func (entry resolvedEntry) sourceFindings() []string {
	var findings []string
	if entry.record.MovieID == nil || *entry.record.MovieID <= 0 {
		findings = append(findings, "missing_movie_id")
	}
	return append(findings, entry.source.Findings()...)
}
