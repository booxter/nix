package remuxverification

import (
	"fmt"
	"slices"

	"github.com/booxter/nix-config/media-repair/internal/controller"
	"github.com/booxter/nix-config/media-repair/internal/dvdvideo"
)

const dvdDurationToleranceMS = 15_000

func ValidateDVDOutput(
	expectedDurationMS int64,
	expectedChapterCount int,
	expectedTracks []dvdvideo.Track,
	evidence controller.ProbeEvidence,
) error {
	if !slices.Contains(evidence.Format.Names, "matroska") || evidence.Format.DurationMS == nil {
		return fmt.Errorf("DVD remux output is missing Matroska format or duration")
	}
	// FFmpeg omits a chapter table when the sole chapter spans the title.
	count := len(evidence.Chapters)
	if expectedChapterCount <= 0 || count != expectedChapterCount && (count != 0 || expectedChapterCount != 1) {
		return fmt.Errorf("DVD remux output has %d chapters, expected %d", count, expectedChapterCount)
	}
	difference := *evidence.Format.DurationMS - expectedDurationMS
	if difference < 0 {
		difference = -difference
	}
	if difference > dvdDurationToleranceMS {
		return fmt.Errorf("DVD remux output duration differs from title")
	}
	// DVD chapter tables can omit an unchaptered tail. The output duration,
	// chapter count, and tracks are checked independently.
	want := make(map[string]int)
	for _, track := range expectedTracks {
		want[dvdTrackKey(track.Kind, track.Codec)]++
	}
	got := make(map[string]int)
	for _, stream := range evidence.Streams {
		if stream.Kind == nil || stream.CodecName == nil {
			return fmt.Errorf("DVD remux output stream is unidentified")
		}
		kind := string(*stream.Kind)
		if kind == "subtitle" {
			kind = "subtitles"
		}
		got[dvdTrackKey(kind, *stream.CodecName)]++
	}
	if len(got) != len(want) {
		return fmt.Errorf("DVD remux output tracks differ from title")
	}
	for track, count := range want {
		if got[track] != count {
			return fmt.Errorf("DVD remux output tracks differ from title")
		}
	}
	if want["video:mpeg2video"] == 0 || len(evidence.Streams) != len(expectedTracks) {
		return fmt.Errorf("DVD remux output has no matching movie video")
	}
	return nil
}

func dvdTrackKey(kind, codec string) string {
	// DVD navigation identifies MPEG audio without its layer. lsdvd maps
	// that declaration to mp2, while the actual stream can be Layer I.
	if kind == "audio" && codec == "mp1" {
		codec = "mp2"
	}
	return kind + ":" + codec
}
