package servarr

import (
	"strings"
	"time"
)

type HistoryKey struct {
	ID         int64
	SubjectID  int64
	DownloadID string
	EventType  string
	OccurredAt time.Time
}

// History can arrive in either order. Break timestamp ties by event ID so
// planning and manual import always select the same release.
func LatestGrabIndex[T any](records []T, subjectID int64, downloadID string, key func(T) HistoryKey) int {
	latest := -1
	var selected HistoryKey
	for i, record := range records {
		event := key(record)
		if event.EventType != "grabbed" || event.SubjectID != subjectID || !strings.EqualFold(event.DownloadID, downloadID) {
			continue
		}
		if latest < 0 || event.OccurredAt.After(selected.OccurredAt) ||
			(event.OccurredAt.Equal(selected.OccurredAt) && event.ID > selected.ID) {
			latest = i
			selected = event
		}
	}
	return latest
}
