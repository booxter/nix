package controller

import "testing"

func TestJoinNormalizesOnlyAudioWithDifferentChannelLayouts(t *testing.T) {
	for _, layout := range []string{"5.0(side)", "stereo", "mono"} {
		t.Run(layout, func(t *testing.T) {
			first, second := audioStream(1), audioStream(1)
			first.ChannelLayout = new(layout)
			first.Channels = new(int64(len(AudioChannelNames(layout))))
			mono := audioStream(2)
			mono.Channels, mono.ChannelLayout = new(int64(1)), new("mono")
			probes := []ProbeEvidence{
				{Streams: []ProbeStream{videoStream(0), first, mono}},
				{Streams: []ProbeStream{videoStream(0), second, mono}},
			}
			plan := PlanJoinStreams(probes)
			if plan.Streams.Layout == nil || len(plan.Audio) != 1 || plan.Audio[0].StreamPosition != 1 {
				t.Fatalf("channel mismatch was not joinable: %+v", plan)
			}
			streams := plan.Streams.Layout.Streams
			if streams[0].CodecName != "h264" || streams[1].CodecName != "flac" ||
				streams[1].Audio.ChannelLayout != "5.1(side)" || streams[2].CodecName != "ac3" ||
				streams[2].Audio.ChannelLayout != "mono" {
				t.Fatalf("unexpected joined tracks: %+v", streams)
			}
			if *probes[0].Streams[1].ChannelLayout != layout || *probes[0].Streams[1].CodecName != "ac3" {
				t.Fatal("normalization changed the original evidence")
			}
		})
	}
	probe := ProbeEvidence{Streams: []ProbeStream{videoStream(0), audioStream(1)}}
	plan := PlanJoinStreams([]ProbeEvidence{probe, probe})
	if plan.Streams.Layout == nil || len(plan.Audio) != 0 || plan.Streams.Layout.Streams[1].CodecName != "ac3" {
		t.Fatalf("matching audio was converted: %+v", plan)
	}
}

func TestAudioNormalizationDoesNotHideOtherIncompatibilities(t *testing.T) {
	for _, test := range []struct {
		name   string
		change func(*ProbeEvidence)
	}{
		{"video", func(probe *ProbeEvidence) { probe.Streams[0].Width = new(int64(1280)) }},
		{"codec", func(probe *ProbeEvidence) { probe.Streams[1].CodecName = new("aac") }},
		{"sample rate", func(probe *ProbeEvidence) { probe.Streams[1].SampleRateHz = new(int64(44100)) }},
		{"missing stream", func(probe *ProbeEvidence) { probe.Streams = probe.Streams[:1] }},
		{"language", func(probe *ProbeEvidence) { probe.Streams[1].Tags[0].Value = "eng" }},
		{"role", func(probe *ProbeEvidence) {
			probe.Streams[1].Tags = append(probe.Streams[1].Tags, ProbeTag{Name: "title", Value: "Commentary"})
		}},
		{"unknown channels", func(probe *ProbeEvidence) { probe.Streams[1].ChannelLayout = new("unknown") }},
		{"audio description", func(probe *ProbeEvidence) {
			probe.Streams[1].Disposition = &ProbeDisposition{VisualImpaired: new(true)}
		}},
		{"different speakers", func(probe *ProbeEvidence) { probe.Streams[1].ChannelLayout = new("5.1") }},
	} {
		t.Run(test.name, func(t *testing.T) {
			first, second := audioStream(1), audioStream(1)
			first.Channels, first.ChannelLayout = new(int64(5)), new("5.0(side)")
			first.Tags = []ProbeTag{{Name: "language", Value: "rus"}, {Name: "title", Value: "Main audio"}}
			first.Disposition = &ProbeDisposition{VisualImpaired: new(false)}
			second.Tags = []ProbeTag{{Name: "language", Value: "rus"}}
			candidate := ProbeEvidence{Streams: []ProbeStream{videoStream(0), second}}
			test.change(&candidate)
			plan := PlanJoinStreams([]ProbeEvidence{{Streams: []ProbeStream{videoStream(0), first}}, candidate})
			if plan.Streams.Layout != nil || len(plan.Audio) != 0 {
				t.Fatalf("incompatible tracks were accepted: %+v", plan)
			}
		})
	}
}
