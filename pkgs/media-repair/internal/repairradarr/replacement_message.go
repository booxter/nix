package repairradarr

import (
	"encoding/json"
	"fmt"
	"slices"
	"strings"

	"github.com/booxter/nix-config/media-repair/contracts"
	"github.com/booxter/nix-config/media-repair/internal/casebuilder"
	"github.com/booxter/nix-config/media-repair/internal/controller"
	"github.com/booxter/nix-config/media-repair/internal/jobs"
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

// Older blocks saved only a generic reason. A manual import preserves the
// selected file's probe, whereas a transform may have changed its tracks.
func ReplacementExplanation(job jobs.Job) string {
	reason := strings.TrimPrefix(job.Reason, "Replacement blocked: ")
	comparison, legacy := strings.CutSuffix(reason, ": audio languages are unknown")
	if !legacy {
		return reason
	}
	var plan contracts.ManualImportFileDecision
	var saved Evidence
	if json.Unmarshal(job.Plan, &plan) != nil || string(plan.Action) != string(contracts.ActionManualImportFile) ||
		plan.FileID == "" || json.Unmarshal(job.Evidence, &saved) != nil {
		return reason
	}
	o := saved.Snapshot.Observation
	if o.Movie == nil || !o.Movie.HasFile {
		return reason
	}
	quality, matches := strings.CutPrefix(comparison, o.Movie.File.QualityName()+" → ")
	if !matches || quality == "" {
		return reason
	}
	for _, probe := range o.Probes {
		if string(probe.FileID) != plan.FileID || probe.Outcome.Evidence == nil {
			continue
		}
		video := probe.Outcome.Evidence.VideoEvidence()
		names, _ := verifiedLanguages(video.Audio)
		if err := servarr.CheckAudioLanguages(o.Movie.File.Languages, names); err != nil {
			return replacementMessage(o, quality, video, names, nil, err.Error())
		}
	}
	return reason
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
