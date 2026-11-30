package lidarrrepair

import (
	"context"
	"fmt"

	"github.com/booxter/nix-config/media-repair/internal/downloadsource"
	"github.com/booxter/nix-config/media-repair/internal/lidarr"
	"github.com/booxter/nix-config/media-repair/internal/pipeline"
	"github.com/booxter/nix-config/media-repair/internal/servarr"
)

// A download can disappear between scans. The previous record identifies
// the saved workspace for this entry if we need to inspect its files again.
type albumInspection struct {
	*EvidenceCollector
	previous *Record
}

type resolvedAlbum struct {
	queue  lidarr.QueueRecord
	source downloadsource.Inspection
}

var collection = pipeline.CollectionFlow[
	albumInspection,
	lidarr.QueueRecord,
	resolvedAlbum,
	Evidence,
]{
	Acquire: func(inspection albumInspection, ctx context.Context) (func(), error) {
		return inspection.workspaceLock.Acquire(ctx)
	},
	Resolve: albumInspection.resolve,
	Validators: pipeline.Validators[resolvedAlbum]{
		func(entry resolvedAlbum) []string { return downloadFindings(entry.queue) },
		func(entry resolvedAlbum) []string { return albumIdentityFindings(entry.queue) },
		func(entry resolvedAlbum) []string {
			if !entry.source.Supported {
				return []string{"unsupported_download_source"}
			}
			return entry.source.Findings()
		},
	},
	Collect: albumInspection.collectEvidence,
}

type CollectionResult = pipeline.Result[Evidence]

func (collector *EvidenceCollector) Inspect(
	ctx context.Context,
	queue lidarr.QueueRecord,
	previous *Record,
) CollectionResult {
	inspection := albumInspection{EvidenceCollector: collector, previous: previous}
	return collection.Inspect(ctx, inspection, queue, collector.collectionTimeout)
}

// Lidarr can omit the album or artist from a queue entry. Look them up in
// download history only when the entry is otherwise ready for repair.
func (inspection albumInspection) resolve(
	ctx context.Context,
	queue lidarr.QueueRecord,
) (resolvedAlbum, error) {
	recovered := queue
	if len(downloadFindings(queue)) == 0 {
		var err error
		recovered, err = lidarr.RecoverQueueIdentity(ctx, inspection.lidarr, queue)
		if err != nil {
			return resolvedAlbum{}, fmt.Errorf("recover Lidarr album identity: %w", err)
		}
	}
	source, err := inspection.inspectSource(ctx, recovered)
	return resolvedAlbum{queue: recovered, source: source}, err
}

func albumIdentityFindings(queue lidarr.QueueRecord) []string {
	var findings []string
	if queue.AlbumID == nil {
		findings = append(findings, "missing_album_id")
	}
	if queue.ArtistID == nil {
		findings = append(findings, "missing_artist_id")
	}
	return findings
}

func downloadFindings(queue lidarr.QueueRecord) []string {
	var findings []string
	if queue.OutputPath == "" {
		findings = append(findings, "missing_output_path")
	}
	if queue.DownloadID == "" {
		findings = append(findings, "missing_download_id")
	}
	if !servarr.DownloadComplete(string(queue.Status), queue.SizeRemainingBytes) {
		findings = append(findings, "incomplete_download")
	}
	// Leave an active or finished import to Lidarr even if it also reports a warning.
	alreadyImporting := queue.TrackedDownloadState == "importing" || queue.TrackedDownloadState == "imported"
	if queue.TrackedDownloadStatus != "warning" || alreadyImporting {
		findings = append(findings, "unsupported_queue_state")
	}
	return findings
}
