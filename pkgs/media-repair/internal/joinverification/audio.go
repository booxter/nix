package joinverification

import (
	"fmt"
	"math"
	"slices"

	"github.com/booxter/nix-config/media-repair/internal/controller"
	"github.com/booxter/nix-config/media-repair/internal/ffprobe"
)

// Re-encoding changes audio packet boundaries. Copied tracks still need exact
// packet timing; converted tracks must retain their span relative to those tracks.
func ValidateAudioNormalization(source, normalized ffprobe.Timeline, conversions []controller.AudioConversion) error {
	converted := make(map[int]bool, len(conversions))
	for _, conversion := range conversions {
		converted[conversion.StreamPosition] = true
	}
	copiedSource, copiedOutput := make(ffprobe.Timeline), make(ffprobe.Timeline)
	for stream, packets := range source {
		if !converted[stream] {
			copiedSource[stream] = packets
		}
	}
	for stream, packets := range normalized {
		if !converted[stream] {
			copiedOutput[stream] = packets
		}
	}
	if err := ValidateTimeline([]ffprobe.Timeline{copiedSource}, copiedOutput); err != nil {
		return fmt.Errorf("copied streams changed during normalization: %w", err)
	}
	streams := make([]int, 0, len(copiedSource))
	for stream := range copiedSource {
		streams = append(streams, stream)
	}
	slices.Sort(streams)
	anchor := streams[0]
	offset := packetOffset(copiedSource[anchor][0], copiedOutput[anchor][0])
	for stream := range converted {
		start, end, err := audioSpan(source[stream])
		if err != nil {
			return err
		}
		actualStart, actualEnd, err := audioSpan(normalized[stream])
		if err != nil {
			return err
		}
		// A FLAC block can span 96 ms at 48 kHz. Allow one block of boundary
		// rounding, not a missing scene or audio drifting relative to the video.
		if math.Abs(actualStart-start-offset) > 0.1 || math.Abs(actualEnd-end-offset) > 0.1 {
			return fmt.Errorf("converted audio stream %d changed its playback span", stream)
		}
	}
	return nil
}

func audioSpan(packets []ffprobe.Packet) (float64, float64, error) {
	if len(packets) == 0 {
		return 0, 0, fmt.Errorf("converted audio has no packets")
	}
	start, end := math.Inf(1), math.Inf(-1)
	for _, packet := range packets {
		if math.IsNaN(packet.PTS) || math.IsNaN(packet.Duration) || packet.Duration <= 0 {
			return 0, 0, fmt.Errorf("converted audio is missing packet timing")
		}
		if !math.IsInf(end, -1) && math.Abs(packet.PTS-end) > timingTolerance+1e-9 {
			return 0, 0, fmt.Errorf("converted audio has a gap or overlap")
		}
		start = math.Min(start, packet.PTS)
		end = packet.PTS + packet.Duration
	}
	return start, end, nil
}
