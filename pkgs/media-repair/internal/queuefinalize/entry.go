package queuefinalize

import (
	"context"
	"fmt"
	"strings"
)

type Entry struct {
	Protocol              string
	DownloadClient        string
	QueueID               int64
	DownloadID            string
	SubjectID             int64
	Status                string
	TrackedDownloadStatus string
}

func (entry Entry) Eligible() bool {
	return entry.QueueID > 0 && strings.TrimSpace(entry.DownloadID) != "" &&
		strings.TrimSpace(entry.DownloadID) == entry.DownloadID &&
		entry.SubjectID > 0 && entry.Status == "completed" &&
		entry.TrackedDownloadStatus == "warning"
}

// Several downloads can refer to the same movie or album in one queue poll.
func Candidates[Record any](
	ctx context.Context,
	records []Record,
	entryFor func(Record) Entry,
	isComplete func(context.Context, int64) (bool, error),
) ([]Entry, error) {
	complete := make(map[int64]bool)
	var result []Entry
	for _, record := range records {
		entry := entryFor(record)
		if !entry.Eligible() {
			continue
		}

		if _, checked := complete[entry.SubjectID]; !checked {
			ready, err := isComplete(ctx, entry.SubjectID)
			if err != nil {
				return nil, fmt.Errorf("inspect library for queue entry %d: %w", entry.QueueID, err)
			}
			complete[entry.SubjectID] = ready
		}
		if complete[entry.SubjectID] {
			result = append(result, entry)
		}
	}
	return result, nil
}
