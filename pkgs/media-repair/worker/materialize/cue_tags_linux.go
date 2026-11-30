package materialize

import (
	"strings"

	"github.com/booxter/nix-config/media-repair/internal/controller"
	"github.com/booxter/nix-config/media-repair/worker/cuesheet"
)

// Format and stream tags both reach the album planner. A cue supplies a
// fallback only when neither source has a value for the track.
func addCueTags(evidence *controller.ProbeEvidence, track cuesheet.TrackFile) {
	present := make(map[string]bool)
	record := func(tags []controller.ProbeTag) {
		for _, tag := range tags {
			if strings.TrimSpace(tag.Value) != "" {
				present[tag.Name] = true
			}
		}
	}
	record(evidence.Format.Tags)
	for _, stream := range evidence.Streams {
		record(stream.Tags)
	}
	for _, tag := range track.Tags() {
		if !present[tag.Name] {
			evidence.Format.Tags = append(evidence.Format.Tags, tag)
		}
	}
}
