package repairradarr

import (
	"context"
	"encoding/json"
	"strings"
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
		Quality: &starr.Quality{Quality: &starr.BaseQuality{ID: 30, Name: "Remux-1080p"}, Revision: &starr.QualityRevision{Version: 1}}}
	o.History[0].ReleaseSource = "Search"
	o.History[0].Languages = []controller.RadarrLanguage{{Name: "English"}, {Name: "Russian"}}
	quality := controller.RadarrQualityModel{Quality: controller.RadarrQuality{ID: 30, Name: "Remux-1080p", Resolution: 1080}, Revision: &controller.RadarrQualityRevision{Version: 1}}
	o.History[0].Quality = &quality
	item := &o.ManualImports[0]
	item.Rejections = []controller.RadarrManualImportRejection{{Code: controller.RejectionUnableToParse}}
	var client profileClient
	if err := json.Unmarshal([]byte(`{
		"upgradeAllowed":true,
		"items":[{"quality":{"id":30},"allowed":true}],
		"formatItems":[{"name":"Prefer with English","score":50},{"name":"Prefer with Russian","score":17}]
	}`), &client.profile); err != nil {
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
	for _, test := range []struct {
		audio []string
		want  string
	}{
		{nil, "no audio tracks detected"},
		{[]string{"eng"}, "No verified improvement"},
		{[]string{"rus"}, "Cannot verify preferred English audio in the replacement"},
		{[]string{"und"}, "1 track without language tags"},
		{[]string{"xyz"}, "1 track with unrecognized language tags"},
	} {
		video.Audio = test.audio
		if _, err := r.verifyReplacement(cmd, video); err == nil || !strings.Contains(err.Error(), test.want) {
			t.Fatalf("audio %v: got %v, want %q", test.audio, err, test.want)
		}
	}
	audio := controller.ProbeStreamAudio
	o.Movie.File.AudioFormat = "DTS-HD MA 5.1"
	track := controller.ProbeStream{Kind: &audio, CodecName: new("ac3"), ChannelLayout: new("5.1(side)")}
	probe := controller.ProbeEvidence{Streams: []controller.ProbeStream{track, track}}
	video = probe.VideoEvidence()
	video.Width, video.Height = 1920, 1080
	_, err = r.verifyReplacement(cmd, video)
	if err == nil || !strings.Contains(err.Error(), "Existing file — Remux-1080p, English (DTS-HD MA 5.1)") ||
		!strings.Contains(err.Error(), "Replacement — Remux-1080p, 2 tracks without language tags (AC3 5.1)") ||
		!strings.Contains(err.Error(), "Radarr expected English, Russian at grab time (+17 language points") {
		t.Fatalf("untagged replacement: %v", err)
	}
	o.Movie.File.Languages = []string{"Unknown"}
	video.Audio = []string{"eng"}
	if _, err := r.verifyReplacement(cmd, video); err == nil || !strings.Contains(err.Error(), "existing file") {
		t.Fatalf("unknown library languages: %v", err)
	}
	item.Rejections[0].Code = controller.RejectionNotQualityUpgrade
	if err := adapter.checkReplacement(t.Context(), &r); err == nil {
		t.Fatal("overrode explicit downgrade rejection")
	}
}
