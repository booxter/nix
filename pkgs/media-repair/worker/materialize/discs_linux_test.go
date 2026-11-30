package materialize

import (
	"errors"
	"testing"

	"github.com/booxter/nix-config/media-repair/worker/cuesheet"
)

func TestRejectUnpairedDiscImages(t *testing.T) {
	sheet := func(name, reference string) imageSheet {
		return imageSheet{path: name, plan: cuesheet.Plan{Segments: []cuesheet.Segment{
			{Track: cuesheet.TrackFile{Name: reference}}, {Track: cuesheet.TrackFile{Name: reference}},
		}}}
	}
	first := sheet("disc 1/Music.cue", "Music.wav")
	audio := []directoryFile{{relative: "disc 1/Music.flac"}, {relative: "disc 2/Music.flac"}}
	for _, alternate := range []imageSheet{
		sheet("disc 1/Alternate.cue", "Music.wav"),
		sheet("disc 2/Wrong.cue", "Other.wav"),
		sheet("disc 2/Outside.cue", "../disc 1/Music.flac"),
	} {
		t.Run(alternate.path, func(t *testing.T) {
			if _, err := matchDiscs([]imageSheet{first, alternate}, audio); !errors.Is(err, errDirectoryCue) {
				t.Fatalf("expected ambiguous or missing disc image to be rejected, got %v", err)
			}
		})
	}
}
