package controller

import (
	"slices"
	"strings"
)

type AudioConversion struct {
	StreamPosition int
	Channels       int64
	ChannelLayout  string
}

type JoinStreamPlan struct {
	Streams StreamCompatibilityAssessment
	Audio   []AudioConversion
}

// Track order is preserved. Only channel layouts may differ; codec, sample
// rate, video parameters, and explicit soundtrack identity must still agree.
func PlanJoinStreams(probes []ProbeEvidence) JoinStreamPlan {
	unchanged := JoinStreamPlan{Streams: AssessStreamCompatibility(probes)}
	if unchanged.Streams.Compatibility == StreamsCompatible || len(probes) < 2 {
		return unchanged
	}

	adjusted := slices.Clone(probes)
	for index, probe := range probes {
		adjusted[index].Streams = orderedStreams(probe.Streams)
		if len(adjusted[index].Streams) != len(adjusted[0].Streams) {
			return unchanged
		}
	}
	var conversions []AudioConversion
	for position, stream := range adjusted[0].Streams {
		if stream.Kind == nil || *stream.Kind != ProbeStreamAudio {
			continue
		}
		tracks := make([]ProbeStream, len(adjusted))
		for index := range adjusted {
			tracks[index] = adjusted[index].Streams[position]
		}
		conversion, ok := commonAudioLayout(tracks)
		if !ok {
			return unchanged
		}
		if conversion == nil {
			continue
		}
		conversion.StreamPosition = position
		conversions = append(conversions, *conversion)
		for index := range adjusted {
			track := &adjusted[index].Streams[position]
			track.Channels = copiedValue(&conversion.Channels)
			track.ChannelLayout = copiedValue(&conversion.ChannelLayout)
		}
	}
	if len(conversions) == 0 || AssessStreamCompatibility(adjusted).Compatibility != StreamsCompatible {
		return unchanged
	}

	// FLAC avoids another lossy encode of the decoded audio. All parts of an
	// affected track use it, including parts already in the target layout.
	for _, conversion := range conversions {
		for index := range adjusted {
			track := &adjusted[index].Streams[conversion.StreamPosition]
			track.CodecName = new("flac")
			track.Profile = nil
			track.SampleFormat = new("s32")
		}
	}
	return JoinStreamPlan{Streams: AssessStreamCompatibility(adjusted), Audio: conversions}
}

func commonAudioLayout(tracks []ProbeStream) (*AudioConversion, bool) {
	first := tracks[0]
	changed := false
	for _, track := range tracks {
		if track.Kind == nil || *track.Kind != ProbeStreamAudio || track.Channels == nil ||
			track.ChannelLayout == nil || !sameSoundtrack(first, track) {
			return nil, false
		}
		channels := AudioChannelNames(*track.ChannelLayout)
		if len(channels) == 0 || int64(len(channels)) != *track.Channels {
			return nil, false
		}
		changed = changed || *track.ChannelLayout != *first.ChannelLayout || *track.Channels != *first.Channels
	}
	if !changed {
		return nil, true
	}

	// Prefer an existing layout that contains every source channel. Adding
	// silence is safe; inventing a downmix or moving speakers is not.
	for _, candidate := range tracks {
		channels := AudioChannelNames(*candidate.ChannelLayout)
		containsAll := true
		for _, track := range tracks {
			for _, channel := range AudioChannelNames(*track.ChannelLayout) {
				containsAll = containsAll && slices.Contains(channels, channel)
			}
		}
		if containsAll {
			return &AudioConversion{Channels: *candidate.Channels, ChannelLayout: *candidate.ChannelLayout}, true
		}
	}
	return nil, false
}

func sameSoundtrack(first, next ProbeStream) bool {
	for _, name := range []string{"language", "title", "comment"} {
		left, right := streamTag(first, name), streamTag(next, name)
		if left != "" && right != "" && !strings.EqualFold(left, right) {
			return false
		}
	}
	if first.Disposition != nil && next.Disposition != nil {
		for _, flags := range [][2]*bool{
			{first.Disposition.HearingImpaired, next.Disposition.HearingImpaired},
			{first.Disposition.VisualImpaired, next.Disposition.VisualImpaired},
		} {
			if flags[0] != nil && flags[1] != nil && *flags[0] != *flags[1] {
				return false
			}
		}
	}
	return true
}

func streamTag(stream ProbeStream, name string) string {
	for _, tag := range stream.Tags {
		if strings.EqualFold(tag.Name, name) {
			return tag.Value
		}
	}
	return ""
}

// These named speaker layouts can be padded without guessing channel order.
func AudioChannelNames(layout string) []string {
	channels := map[string]string{
		"mono":       "FC",
		"stereo":     "FL FR",
		"2.1":        "FL FR LFE",
		"3.0":        "FL FR FC",
		"4.0":        "FL FR FC BC",
		"quad":       "FL FR BL BR",
		"quad(side)": "FL FR SL SR",
		"5.0":        "FL FR FC BL BR",
		"5.0(side)":  "FL FR FC SL SR",
		"5.1":        "FL FR FC LFE BL BR",
		"5.1(side)":  "FL FR FC LFE SL SR",
		"6.1":        "FL FR FC LFE BC SL SR",
		"7.1":        "FL FR FC LFE BL BR SL SR",
	}
	return strings.Fields(channels[layout])
}
