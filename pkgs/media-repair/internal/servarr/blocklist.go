package servarr

import (
	"context"
	"slices"
	"strings"
	"time"

	"golift.io/starr"
)

type blocklistEntry struct {
	SourceTitle string
	Indexer     string
	Date        time.Time
	MovieID     int64
	ArtistID    int64
	AlbumIDs    []int64
}

// Neither blocklist API returns download IDs. The queue title can be a
// folder name, so use the release recorded at grab time for this download.
func Blocklisted(ctx context.Context, client ResourceReader, service, version, downloadID string) (bool, error) {
	if downloadID == "" {
		return false, nil
	}
	query := &starr.PageReq{SortKey: "date", SortDir: starr.SortDescend}
	query.Set("downloadId", downloadID)
	query.Set("eventType", "1")
	history, err := ReadHistory(ctx, client, service, version, query)
	if err != nil {
		return false, err
	}
	grab := latestUnambiguousGrab(history, downloadID)
	if grab == nil || grab.SourceTitle == "" || grab.Data.Indexer == "" {
		return false, nil
	}

	read := func(ctx context.Context, number, size int) (Page[blocklistEntry], error) {
		params := starr.PageReq{Page: number, PageSize: size, SortKey: "date", SortDir: starr.SortDescend}
		request := starr.Request{URI: version + "/blocklist", Query: params.Params()}
		var page Page[blocklistEntry]
		if err := client.GetInto(ctx, request, &page); err != nil {
			return page, NormalizeRequestError(service, "read blocklist", err)
		}
		return page, nil
	}
	entries, err := ReadPages(ctx, service+" blocklist", read)
	if err != nil {
		return false, err
	}
	for _, entry := range entries {
		if entry.SourceTitle != grab.SourceTitle || entry.Indexer != grab.Data.Indexer || entry.Date.Before(grab.Date) {
			continue
		}
		if grab.MovieID > 0 && entry.MovieID == grab.MovieID {
			return true, nil
		}
		if grab.ArtistID > 0 && grab.AlbumID > 0 && entry.ArtistID == grab.ArtistID && slices.Contains(entry.AlbumIDs, grab.AlbumID) {
			return true, nil
		}
	}
	return false, nil
}

// Repeated grabs are common. A download shared by several titles cannot
// establish which one the vanished queue row represented.
func latestUnambiguousGrab(history []*HistoryRecord, downloadID string) *HistoryRecord {
	index := LatestGrabIndex(history, 0, downloadID, func(record *HistoryRecord) HistoryKey {
		return HistoryKey{ID: record.ID, DownloadID: record.DownloadID, EventType: record.EventType, OccurredAt: record.Date}
	})
	if index < 0 {
		return nil
	}
	latest := history[index]
	for _, record := range history {
		if record.EventType != "grabbed" || !strings.EqualFold(record.DownloadID, downloadID) {
			continue
		}
		if record.MovieID != latest.MovieID || record.AlbumID != latest.AlbumID || record.ArtistID != latest.ArtistID {
			return nil
		}
	}
	return latest
}
