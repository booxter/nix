package controller

import (
	"fmt"
	"slices"
	"strings"
)

// Keep just the streams from the actual output. A join or disc selection
// can omit streams present on individual source files.
type VideoEvidence struct {
	Width, Height int64
	Audio         []string // One language code per audio track, including empty tags.
	AudioFormats  []string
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
			video.Audio = append(video.Audio, strings.ToLower(streamTag(stream, "language")))
			if format := audioFormat(stream); format != "" && !slices.Contains(video.AudioFormats, format) {
				video.AudioFormats = append(video.AudioFormats, format)
			}
		}
	}
	return video
}

func audioFormat(stream ProbeStream) string {
	if stream.CodecName == nil || *stream.CodecName == "" {
		return ""
	}
	codec := strings.ToUpper(*stream.CodecName)
	if codec == "DTS" && stream.Profile != nil && strings.HasPrefix(*stream.Profile, "DTS-") {
		codec = *stream.Profile
	}
	if stream.ChannelLayout != nil && *stream.ChannelLayout != "" && *stream.ChannelLayout != "unknown" {
		return codec + " " + strings.TrimSuffix(*stream.ChannelLayout, "(side)")
	}
	// A channel count alone does not establish the speaker layout.
	if stream.Channels != nil && *stream.Channels > 0 {
		return fmt.Sprintf("%s (%d ch)", codec, *stream.Channels)
	}
	return codec
}
