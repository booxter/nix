package repairradarr

import (
	"context"
	"encoding/json"
	"testing"
	"time"

	"github.com/booxter/nix-config/media-repair/internal/controller"
	"github.com/booxter/nix-config/media-repair/internal/executioncheck"
	"github.com/booxter/nix-config/media-repair/internal/servarr"
	"golift.io/starr"
)

type profileClient struct {
	Client
	profile servarr.Profile
}

func (c profileClient) ReadProfile(context.Context, int64) (servarr.Profile, error) {
	return c.profile, nil
}

func TestUnparseableMovieNeedsVerifiedImprovement(t *testing.T) {
	f := inspectionFixture()
	assembly := requireCase(t, newTestInspector(t, f.dependencies()).Inspect(t.Context(), f.record, nil))
	o := &assembly.LocalSnapshot.Observation
	o.Movie.HasFile = true
	o.Movie.File = servarr.LibraryFile{ID: 5, Added: o.History[0].OccurredAt.Add(-time.Hour), Languages: []string{"English"},
		Quality: &starr.Quality{Quality: &starr.BaseQuality{ID: 30}, Revision: &starr.QualityRevision{Version: 1}}}
	o.History[0].ReleaseSource = "Search"
	quality := controller.RadarrQualityModel{Quality: controller.RadarrQuality{ID: 30, Name: "Remux-1080p", Resolution: 1080}, Revision: &controller.RadarrQualityRevision{Version: 1}}
	o.History[0].Quality = &quality
	item := &o.ManualImports[0]
	item.Rejections = []controller.RadarrManualImportRejection{{Code: controller.RejectionUnableToParse}}
	var client profileClient
	if err := json.Unmarshal([]byte(`{"upgradeAllowed":true,"items":[{"quality":{"id":30},"allowed":true}],"formatItems":[{"name":"Prefer with Russian","score":17}]}`), &client.profile); err != nil {
		t.Fatal(err)
	}
	adapter := Adapter{Client: client}
	cmd := controller.RadarrManualImportCommand{File: controller.RadarrManualImportCommandFile{Path: item.Path, Quality: quality}}
	r := authorizedRepair{source: *assembly, operation: executioncheck.Authorization{ManualImport: &cmd}}
	if err := adapter.checkReplacement(t.Context(), &r); err != nil {
		t.Fatal(err)
	}
	video := controller.VideoEvidence{Width: 1920, Height: 800, Audio: []string{"eng", "rus"}}
	verified, err := r.verifyReplacement(cmd, video)
	if err != nil || len(verified.File.Languages) != 2 || verified.File.Languages[1].ID != 11 {
		t.Fatalf("verified import = %+v, %v", verified, err)
	}
	for _, audio := range [][]string{nil, {"eng"}, {"und"}} {
		video.Audio = audio
		if _, err := r.verifyReplacement(cmd, video); err == nil {
			t.Fatalf("allowed audio %v", audio)
		}
	}
	item.Rejections[0].Code = controller.RejectionNotQualityUpgrade
	if err := adapter.checkReplacement(t.Context(), &r); err == nil {
		t.Fatal("overrode explicit downgrade rejection")
	}
}
