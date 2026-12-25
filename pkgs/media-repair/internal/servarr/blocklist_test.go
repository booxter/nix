package servarr

import (
	"context"
	"errors"
	"testing"
	"time"

	"golift.io/starr"
)

type releaseLog struct {
	grabs       []*HistoryRecord
	entries     []blocklistEntry
	unavailable bool
}

func (log releaseLog) GetInto(_ context.Context, _ starr.Request, result any) error {
	switch page := result.(type) {
	case *Page[*HistoryRecord]:
		*page = Page[*HistoryRecord]{Number: 1, Size: PageSize, TotalRecords: len(log.grabs), Records: log.grabs}
	case *Page[blocklistEntry]:
		if log.unavailable {
			return context.DeadlineExceeded
		}
		*page = Page[blocklistEntry]{Number: 1, Size: PageSize, TotalRecords: len(log.entries), Records: log.entries}
	default:
		return errors.New("unexpected resource")
	}
	return nil
}

func TestOnlyTheCurrentGrabCanConfirmBlocklisting(t *testing.T) {
	now := time.Now()
	grab := HistoryRecord{
		ID: 2, DownloadID: "download", MovieID: 7, EventType: "grabbed", Date: now,
		SourceTitle: "movie",
	}
	grab.Data.Indexer = "source"
	old := grab
	old.ID, old.Date = 1, now.Add(-time.Hour)
	log := releaseLog{grabs: []*HistoryRecord{&grab, &old}}
	check := func(want bool) {
		t.Helper()
		found, err := Blocklisted(t.Context(), log, "Radarr", "v3", "download")
		if err != nil || found != want {
			t.Fatalf("blocklisted = %v, want %v, error %v", found, want, err)
		}
	}
	log.entries = []blocklistEntry{
		{MovieID: 7, SourceTitle: "movie", Indexer: "source", Date: old.Date},
		{MovieID: 8, SourceTitle: "movie", Indexer: "source", Date: now},
		{MovieID: 7, SourceTitle: "movie", Indexer: "other", Date: now},
		{MovieID: 7, SourceTitle: "other", Indexer: "source", Date: now},
	}
	check(false)
	log.entries = append(log.entries, blocklistEntry{MovieID: 7, SourceTitle: "movie", Indexer: "source", Date: now})
	check(true)
	old.MovieID = 8
	check(false)
	old.MovieID = 7
	log.unavailable = true
	if _, err := Blocklisted(t.Context(), log, "Radarr", "v3", "download"); !errors.Is(err, context.DeadlineExceeded) {
		t.Fatalf("blocklist outage returned %v", err)
	}
}
