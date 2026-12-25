package servarr

import (
	"context"
	"fmt"
	"strings"
	"time"

	"golift.io/starr"
)

// Both services return these fields from /history. Callers check movie or
// album identity and interpret the event-specific data.
type HistoryRecord struct {
	ID          int64
	MovieID     int64
	AlbumID     int64
	ArtistID    int64
	TrackID     int64
	DownloadID  string
	EventType   string
	Date        time.Time
	SourceTitle string
	Quality     *starr.Quality
	Languages   []*starr.Value
	Data        struct {
		Indexer       string
		ReleaseSource string
		FileID        string
		DroppedPath   string
		ImportedPath  string
	}
}

type ResourceReader interface {
	GetInto(context.Context, starr.Request, any) error
}

func ReadHistory(ctx context.Context, client ResourceReader, service, version string, query *starr.PageReq) ([]*HistoryRecord, error) {
	readPage := func(ctx context.Context, number, size int) (Page[*HistoryRecord], error) {
		query.Page, query.PageSize = number, size
		request := starr.Request{URI: version + "/history", Query: query.Params()}
		var page Page[*HistoryRecord]
		if err := client.GetInto(ctx, request, &page); err != nil {
			return page, NormalizeRequestError(service, fmt.Sprintf("read %s history page %d", service, number), err)
		}
		return page, nil
	}

	records, err := ReadPages(ctx, service+" history", readPage)
	if err != nil {
		return nil, err
	}
	seen := make(map[int64]bool)
	for _, record := range records {
		if record == nil {
			return nil, fmt.Errorf("%s history record is null", service)
		}
		if record.ID <= 0 || record.Date.IsZero() || strings.TrimSpace(record.EventType) == "" {
			return nil, fmt.Errorf("%s history record %d is invalid", service, record.ID)
		}
		if seen[record.ID] {
			return nil, fmt.Errorf("%s history contains duplicate record ID %d", service, record.ID)
		}
		seen[record.ID] = true
	}
	return records, nil
}
