package cuesheet

import (
	"fmt"
	"strings"

	"github.com/booxter/nix-config/media-repair/internal/controller"
	"github.com/booxter/nix-config/media-repair/internal/ffprobe"
)

type TrackFile struct {
	Name, Title, Performer, Number, Disc string
}

func (track TrackFile) Tags() []controller.ProbeTag {
	var tags []controller.ProbeTag
	for _, tag := range []controller.ProbeTag{
		{Name: "title", Value: track.Title},
		{Name: "artist", Value: track.Performer},
		{Name: "track", Value: track.Number},
		{Name: "disc", Value: track.Disc},
	} {
		if strings.TrimSpace(tag.Value) != "" && ffprobe.ValidateTagValue(tag.Value) == nil {
			tags = append(tags, tag)
		}
	}
	return tags
}

// A single file with several tracks needs image breakpoints. Whole tracks
// already have their boundaries in the files themselves.
func parseLayout(normalized []byte) (Plan, error) {
	var tracks []TrackFile
	fileCount := 0
	wholeTracks := true
	zeroStarts := 0
	name := ""
	albumPerformer := ""
	for line := range strings.SplitSeq(string(normalized), "\n") {
		key, value, _ := strings.Cut(strings.TrimSpace(line), " ")
		value = strings.TrimSpace(value)
		switch key {
		case "FILE":
			fileCount++
			end := strings.LastIndexByte(value, ' ')
			if end < 1 {
				return Plan{}, ErrInvalid
			}
			name = strings.Trim(strings.TrimSpace(value[:end]), "\"")
		case "TRACK":
			fields := strings.Fields(value)
			if len(fields) != 2 || fields[1] != "AUDIO" || name == "" || len(tracks) >= maximumTracks {
				return Plan{}, ErrInvalid
			}
			if len(tracks)+1 != fileCount {
				wholeTracks = false
			}
			tracks = append(tracks, TrackFile{Name: name, Number: fields[0], Performer: albumPerformer})
		case "TITLE":
			if len(tracks) > 0 {
				tracks[len(tracks)-1].Title = strings.Trim(value, "\"")
			}
		case "PERFORMER":
			performer := strings.Trim(value, "\"")
			if len(tracks) == 0 {
				albumPerformer = performer
			} else {
				tracks[len(tracks)-1].Performer = performer
			}
		case "INDEX":
			if fields := strings.Fields(value); len(fields) == 2 && fields[0] == "01" && fields[1] == "00:00:00" {
				zeroStarts++
			}
		}
	}
	if fileCount == 1 && len(tracks) > 1 {
		segments := make([]Segment, len(tracks))
		for i, track := range tracks {
			segments[i].Track = track
		}
		return Plan{Segments: segments}, nil
	}
	if !wholeTracks || len(tracks) != fileCount || zeroStarts != len(tracks) || fileCount == 0 {
		return Plan{}, fmt.Errorf("%w: expected one whole audio track per file", ErrUnsupportedLayout)
	}
	return Plan{Files: tracks}, nil
}
