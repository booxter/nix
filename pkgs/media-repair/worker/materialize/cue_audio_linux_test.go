package materialize

import (
	"errors"
	"testing"

	"github.com/booxter/nix-config/media-repair/worker/cuesheet"
)

func TestWholeTrackCueReferences(t *testing.T) {
	for _, tc := range []struct {
		name       string
		references []string
		audio      []string // In cue order for accepted layouts.
		reject     bool
	}{
		{"one APE recording", []string{"Album.wav"}, []string{"Album.ape"}, false},
		{"split FLACs", []string{"01.wav", "02.wav"}, []string{"01.flac", "02.FLAC"}, false},
		{"exact WAV wins", []string{"01.wav", "01.flac"}, []string{"01.wav", "01.flac"}, false},
		{"two alternatives", []string{"01.wav", "01.ape"}, []string{"01.flac", "01.ape"}, true},
		{"two references to one file", []string{"01.wav", "01.flac"}, []string{"01.flac", "02.flac"}, true},
		{"different directory", []string{"01.wav"}, []string{"other/01.flac"}, true},
		{"lossy counterpart", []string{"01.wav"}, []string{"01.mp3"}, true},
	} {
		t.Run(tc.name, func(t *testing.T) {
			var plan cuesheet.Plan
			for _, ref := range tc.references {
				plan.Files = append(plan.Files, cuesheet.TrackFile{Name: ref})
			}
			var audio []directoryFile
			for _, name := range tc.audio {
				audio = append(audio, directoryFile{relative: "disc/" + name})
			}
			result, err := matchCue(plan, "disc/album.cue", audio)
			if tc.reject {
				if !errors.Is(err, errDirectoryCue) {
					t.Fatalf("expected cue rejection, got %v", err)
				}
				return
			}
			if err != nil {
				t.Fatal(err)
			}
			for i, file := range audio {
				if track := result.tracks[file.relative]; track.Name != tc.references[i] {
					t.Errorf("%s matched %q, want %q", file.relative, track.Name, tc.references[i])
				}
			}
		})
	}
}
