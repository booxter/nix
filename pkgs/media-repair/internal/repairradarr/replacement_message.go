package repairradarr

import (
	"fmt"
	"slices"
	"strings"

	"github.com/booxter/nix-config/media-repair/internal/casebuilder"
	"github.com/booxter/nix-config/media-repair/internal/controller"
	"github.com/booxter/nix-config/media-repair/internal/servarr"
)

func replacementMessage(
	o casebuilder.Observation, quality string, video controller.VideoEvidence,
	names []string, profile *servarr.Profile, reason string,
) string {
	current := o.Movie.File
	existing := strings.Join(current.Languages, ", ")
	if existing == "" {
		existing = "unknown language"
	}
	replacement := replacementAudio(video.Audio, names)
	if current.AudioFormat != "" {
		existing += " (" + current.AudioFormat + ")"
	}
	if len(video.AudioFormats) > 0 {
		replacement += " (" + strings.Join(video.AudioFormats, ", ") + ")"
	}
	message := fmt.Sprintf("%s. Existing file — %s, %s. Replacement — %s, %s.",
		strings.ToUpper(reason[:1])+reason[1:], current.QualityName(), existing, quality, replacement)

	grab := controller.LatestMatchingGrab(o.History, o.Movie.ID, o.Queue.DownloadID)
	if grab == nil {
		return message
	}
	var expected []string
	for _, language := range grab.Languages {
		if language.Name != "" && language.Name != "Unknown" && !slices.Contains(expected, language.Name) {
			expected = append(expected, language.Name)
		}
	}
	if len(expected) == 0 {
		return message
	}
	message += " Radarr expected " + strings.Join(expected, ", ") + " at grab time"
	// The current profile can estimate the language bonus, not the full grab score.
	if profile != nil {
		if gain, err := profile.AudioGain(current.Languages, expected); err == nil && gain > 0 {
			message += fmt.Sprintf(" (+%d language points under the current profile)", gain)
		}
	}
	return message + "."
}

func replacementAudio(codes, languages []string) string {
	if len(codes) == 0 {
		return "no audio tracks detected"
	}
	var untagged, unsupported int
	for _, code := range codes {
		if code == "" || code == "und" {
			untagged++
		} else if _, ok := audioLanguages[code]; !ok {
			unsupported++
		}
	}
	parts := slices.Clone(languages)
	if untagged > 0 {
		parts = append(parts, trackCount(untagged)+" without language tags")
	}
	if unsupported > 0 {
		parts = append(parts, trackCount(unsupported)+" with unrecognized language tags")
	}
	return strings.Join(parts, ", ")
}

func trackCount(count int) string {
	if count == 1 {
		return "1 track"
	}
	return fmt.Sprintf("%d tracks", count)
}
