package lidarrrepair

import (
	"testing"
	"time"

	"github.com/booxter/nix-config/media-repair/internal/lidarr"
	"github.com/booxter/nix-config/media-repair/internal/servarr"
	"github.com/booxter/nix-config/media-repair/lidarrcontracts"
	"golift.io/starr"
)

func TestTrackUpgradeRequiresMatchingMediaAndCurrentFile(t *testing.T) {
	planned, current := testPlannedImport(t, false)
	current.Recovered = true
	current.Case.Tracks[0].HasFile = true
	low := starr.Quality{Quality: &starr.BaseQuality{ID: 1, Name: "MP3-320"}, Allowed: true}
	high := *current.Bindings[0].Quality
	high.Allowed = true
	grab := &servarr.HistoryRecord{Date: time.Now()}
	grab.Data.ReleaseSource = "Search"
	facts := albumFacts{
		album: lidarr.Album{ID: 3}, history: grab,
		tracks:  []lidarr.Track{{ID: 11, ReleaseID: 7, TrackFileID: 2, HasFile: true}},
		files:   map[int64]servarr.LibraryFile{2: {ID: 2, Quality: &low, Added: grab.Date.Add(-time.Hour)}},
		profile: servarr.Profile{UpgradeAllowed: true, Items: []starr.Quality{low, high}},
	}
	item := lidarr.ManualImport{AlbumID: 3, AlbumReleaseID: 7, TrackIDs: []int64{11}, Quality: &high}
	item.Rejections = []lidarr.ManualImportRejection{{Reason: "Has missing tracks"}}
	artifact := current.Case.Artifacts[0]
	artifact.Streams = []lidarrcontracts.Stream{{Kind: "audio", Codec: pointer("flac")}}
	facts.assessReplacement(&planned.Bindings[0], item, artifact)
	current.Bindings[0] = planned.Bindings[0]
	if _, ok, err := AuthorizeImport(planned, current); err != nil || !ok {
		t.Fatalf("verified track upgrade refused: %v", err)
	}
	current.Bindings[0].PreviousFileID++
	if _, ok, _ := AuthorizeImport(planned, current); ok {
		t.Fatal("replaced a different file")
	}
	var invalid ImportBinding
	item.Rejections = append(item.Rejections, lidarr.ManualImportRejection{Reason: "Not an upgrade for existing track file(s)"})
	facts.assessReplacement(&invalid, item, artifact)
	if invalid.UpgradeTrackID != 0 {
		t.Fatal("overrode an explicit track veto")
	}

	item.Rejections = nil
	artifact.Streams[0].Codec = pointer("mp3")
	facts.assessReplacement(&invalid, item, artifact)
	if invalid.UpgradeTrackID != 0 {
		t.Fatal("lossy audio offered as FLAC")
	}
}
