package cuesheet

import (
	"fmt"
	"strings"
)

type TrackFile struct {
	Name, Title, Performer, Number string
}

// A single file with several tracks needs image breakpoints. Whole tracks
// already have their boundaries in the files themselves.
func splitTrackFiles(normalized []byte) ([]TrackFile, error) {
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
				return nil, ErrInvalid
			}
			name = strings.Trim(strings.TrimSpace(value[:end]), "\"")
		case "TRACK":
			fields := strings.Fields(value)
			if len(fields) != 2 || fields[1] != "AUDIO" || name == "" || len(tracks) >= maximumTracks {
				return nil, ErrInvalid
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
		return nil, nil
	}
	if !wholeTracks || len(tracks) != fileCount || zeroStarts != len(tracks) || fileCount == 0 {
		return nil, fmt.Errorf("%w: expected one whole audio track per file", ErrInvalid)
	}
	return tracks, nil
}
