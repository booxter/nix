package joinverification

import (
	"testing"

	"github.com/booxter/nix-config/media-repair/internal/controller"
	"github.com/booxter/nix-config/media-repair/internal/ffprobe"
)

func TestNormalizedAudioKeepsItsSpanAndCopiedVideo(t *testing.T) {
	for _, test := range []struct {
		name   string
		change func(ffprobe.Timeline)
		valid  bool
	}{
		{"different audio packets", func(ffprobe.Timeline) {}, true},
		{"missing audio", func(timeline ffprobe.Timeline) { delete(timeline, 1) }, false},
		{"shortened audio", func(timeline ffprobe.Timeline) { timeline[1] = timeline[1][:1] }, false},
		{"displaced audio", func(timeline ffprobe.Timeline) {
			for index := range timeline[1] {
				timeline[1][index].PTS += 0.2
			}
		}, false},
		{"missing video", func(timeline ffprobe.Timeline) { timeline[0] = timeline[0][:1] }, false},
	} {
		t.Run(test.name, func(t *testing.T) {
			video := []ffprobe.Packet{{PTS: 0, DTS: 0, Duration: 0.2}, {PTS: 0.2, DTS: 0.2, Duration: 0.2}}
			source := ffprobe.Timeline{0: video, 1: {{PTS: 0, Duration: 0.1}, {PTS: 0.1, Duration: 0.1}, {PTS: 0.2, Duration: 0.1}, {PTS: 0.3, Duration: 0.1}}}
			normalized := ffprobe.Timeline{0: video, 1: {{PTS: 0, Duration: 0.2}, {PTS: 0.2, Duration: 0.2}}}
			test.change(normalized)
			err := ValidateAudioNormalization(source, normalized, []controller.AudioConversion{{StreamPosition: 1}})
			if (err == nil) != test.valid {
				t.Fatalf("normalization validation: %v", err)
			}
		})
	}
}
