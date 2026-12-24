package controller

import (
	"slices"
	"strings"
)

// Keep just the streams from the actual output. A join or disc selection
// can omit streams present on individual source files.
type VideoEvidence struct {
	Width, Height int64
	Audio         []string
}

func (probe ProbeEvidence) VideoEvidence() VideoEvidence {
	var video VideoEvidence
	for _, stream := range probe.Streams {
		if stream.Kind == nil {
			continue
		}
		switch *stream.Kind {
		case ProbeStreamVideo:
			if video.Width == 0 && stream.Width != nil && stream.Height != nil {
				video.Width, video.Height = *stream.Width, *stream.Height
			}
		case ProbeStreamAudio:
			code := strings.ToLower(streamTag(stream, "language"))
			if code != "" && !slices.Contains(video.Audio, code) {
				video.Audio = append(video.Audio, code)
			}
		}
	}
	return video
}
