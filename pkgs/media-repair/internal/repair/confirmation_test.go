package repair

import (
	"testing"
	"time"

	"github.com/booxter/nix-config/media-repair/internal/jobs"
	"github.com/booxter/nix-config/media-repair/internal/servarr"
)

func TestReplacementWaitsForNewCatalogFile(t *testing.T) {
	for _, file := range []servarr.ImportedFile{{MovieFileID: 8}, {TrackID: 1, TrackFileID: 8}} {
		for _, id := range []int64{0, 7, 8, 9} {
			target := ImportTarget{PreviousFileID: 7, CurrentFileID: id, Matches: func(servarr.ImportedFile) bool { return true }}
			file.HistoryID = 1
			evidence := ImportEvidence{Targets: []ImportTarget{target}, History: []servarr.ImportedFile{file}}
			confirmed, err := evidence.confirmedFiles(jobs.Attempt{})
			if err != nil || (len(confirmed) == 1) != (id == 8) {
				t.Fatalf("catalog file %d, history %+v: %v, %v", id, file, confirmed, err)
			}
		}
	}
}

func TestConfirmationRejectsUnrelatedAndOldHistory(t *testing.T) {
	for _, service := range []jobs.Service{jobs.Radarr, jobs.Lidarr} {
		for _, mismatch := range []string{"watermark", "timestamp", "path", "identity"} {
			t.Run(string(service)+"/"+mismatch, func(t *testing.T) {
				engine, adapter, job := readyJobFixture(t, service)
				if err := engine.Run(t.Context(), job.ID); err != nil {
					t.Fatal(err)
				}
				attempt, err := engine.Store.LatestAttempt(t.Context(), job.ID)
				if err != nil {
					t.Fatal(err)
				}
				file := importReceipt(attempt.ImportStartedAt)
				switch mismatch {
				case "watermark":
					file.HistoryID = attempt.HistoryIDBefore
				case "timestamp":
					file.OccurredAt = attempt.ImportStartedAt.Add(-time.Second)
				case "path":
					file.DroppedPath = "/repaired/other.mkv"
				case "identity":
					file.MovieFileID++
				}
				adapter.imported = []servarr.ImportedFile{file}
				if err := engine.Run(t.Context(), job.ID); err != nil {
					t.Fatal(err)
				}
				assertState(t, engine, job.ID, jobs.Importing)
				if adapter.submissions != 1 {
					t.Fatal("resubmitted while waiting for matching history")
				}
			})
		}
	}
}

func TestConfirmationRequiresEverySelectedImport(t *testing.T) {
	engine, adapter, job := readyJobFixture(t, jobs.Lidarr)
	adapter.targets = []ImportTarget{
		{DroppedPath: "/workspace/01.flac", Matches: func(file servarr.ImportedFile) bool { return file.TrackID == 11 }},
		{DroppedPath: "/workspace/02.flac", Matches: func(file servarr.ImportedFile) bool { return file.TrackID == 12 }},
	}
	if err := engine.Run(t.Context(), job.ID); err != nil {
		t.Fatal(err)
	}
	when := engine.Now()
	adapter.imported = []servarr.ImportedFile{{
		HistoryID: 8, TrackID: 11, DroppedPath: "/workspace/01.flac", OccurredAt: when,
	}}
	if err := engine.Run(t.Context(), job.ID); err != nil {
		t.Fatal(err)
	}
	assertState(t, engine, job.ID, jobs.Importing)

	// History order is independent of the selected order. When several events
	// match a target, keep the earliest receipt after this attempt's watermark.
	adapter.imported = append([]servarr.ImportedFile{
		{HistoryID: 10, TrackID: 12, DroppedPath: "/workspace/02.flac", OccurredAt: when},
		{HistoryID: 9, TrackID: 12, DroppedPath: "/workspace/02.flac", OccurredAt: when},
	}, adapter.imported...)
	if err := engine.Run(t.Context(), job.ID); err != nil {
		t.Fatal(err)
	}
	assertState(t, engine, job.ID, jobs.Imported)
	attempt, err := engine.Store.LatestAttempt(t.Context(), job.ID)
	if err != nil {
		t.Fatal(err)
	}
	if attempt.ImportReceipt == nil || len(attempt.ImportReceipt.Files) != 2 ||
		attempt.ImportReceipt.Files[0].HistoryID != 8 || attempt.ImportReceipt.Files[1].HistoryID != 9 {
		t.Fatalf("incomplete or mismatched receipt: %+v", attempt.ImportReceipt)
	}
	if adapter.repairs != 1 || adapter.submissions != 1 {
		t.Fatal("repeated preparation or submission while confirming imports")
	}
}

func TestConfirmationRejectsAnEmptySelection(t *testing.T) {
	engine, adapter, job := fixture(t)
	adapter.targets = nil
	if err := engine.Run(t.Context(), job.ID); err == nil {
		t.Fatal("expected empty stored selection to fail confirmation")
	}
	assertState(t, engine, job.ID, jobs.Importing)
}
