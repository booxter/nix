package radarr

import (
	"context"
	"fmt"

	"github.com/booxter/nix-config/media-repair/internal/controller"
	"github.com/booxter/nix-config/media-repair/internal/queuefinalize"
)

type FinalizationReader interface {
	ReadMovie(context.Context, int64) (controller.RadarrMovie, error)
}

func FinalizationCandidates(
	ctx context.Context,
	reader FinalizationReader,
	records []controller.RadarrQueueRecord,
) ([]queuefinalize.Entry, error) {
	if reader == nil {
		return nil, fmt.Errorf("Radarr finalization reader is required")
	}
	return queuefinalize.Candidates(ctx, records, FinalizationEntry, func(ctx context.Context, movieID int64) (bool, error) {
		movie, err := reader.ReadMovie(ctx, movieID)
		return movie.HasFile, err
	})
}

func FinalizationEntry(record controller.RadarrQueueRecord) queuefinalize.Entry {
	subjectID := int64(0)
	if record.MovieID != nil {
		subjectID = *record.MovieID
	}
	return queuefinalize.Entry{
		Protocol: string(record.Protocol), DownloadClient: record.DownloadClient,
		QueueID: record.ID, DownloadID: record.DownloadID, SubjectID: subjectID,
		Status: string(record.Status), TrackedDownloadStatus: string(record.TrackedDownloadStatus),
	}
}
