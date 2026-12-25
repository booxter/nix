package repairradarr

import (
	"context"
	"fmt"
	"slices"
	"strings"

	"github.com/booxter/nix-config/media-repair/internal/controller"
	"github.com/booxter/nix-config/media-repair/internal/repair"
	"github.com/booxter/nix-config/media-repair/internal/servarr"
	"golift.io/starr"
)

// Compare only the files selected by the plan. A disc may have many unrelated
// extras, and Radarr cannot assess a remux that has not been created yet.
func (r authorizedRepair) selectedFiles() []controller.FileID {
	var ids []controller.FileID
	op := r.operation
	switch {
	case op.ManualImport != nil:
		for _, path := range r.source.LocalSnapshot.Observation.Inventory.Paths {
			if path.AbsolutePath == op.ManualImport.File.Path {
				ids = append(ids, path.FileID)
			}
		}
	case op.Join != nil:
		for _, part := range op.Join.OrderedParts {
			ids = append(ids, part.FileID)
		}
	case op.Remux != nil:
		for _, clip := range op.Remux.Clips {
			ids = append(ids, clip.FileID)
		}
	case op.DVD != nil:
		for _, title := range op.DVD.Titles {
			for _, source := range title.Sources {
				ids = append(ids, source.FileID)
			}
		}
	}
	return ids
}

func (r authorizedRepair) needsComparison(ids []controller.FileID) (bool, error) {
	o := r.source.LocalSnapshot.Observation
	disc := r.operation.Remux != nil || r.operation.DVD != nil
	required := disc
	paths := make(map[controller.FileID]string)
	for _, path := range o.Inventory.Paths {
		paths[path.FileID] = path.AbsolutePath
	}
	for _, id := range ids {
		matches := 0
		for _, item := range o.ManualImports {
			if item.Path != paths[id] {
				continue
			}
			matches++
			switch controller.ClassifyReplacement(o.Movie, item) {
			case controller.ReplacementSuperseded:
				return false, fmt.Errorf("Radarr rejected the upgrade")
			case controller.ReplacementUnproved:
				for _, rejection := range item.Rejections {
					if rejection.Code != controller.RejectionUnableToParse {
						return false, fmt.Errorf("Radarr could not assess the file (%s)", rejection.Code)
					}
				}
				required = true
			}
		}
		if matches > 1 || (!disc && matches == 0) {
			return false, fmt.Errorf("no unique Radarr assessment for selected file")
		}
	}
	return required, nil
}

func (adapter *Adapter) checkReplacement(ctx context.Context, r *authorizedRepair) error {
	o := r.source.LocalSnapshot.Observation
	movie := o.Movie
	if movie == nil || !movie.HasFile {
		return nil
	}
	ids := r.selectedFiles()
	if movie.File.ID == 0 || len(ids) == 0 {
		return &repair.BlockedError{Reason: "Replacement blocked: missing file identity"}
	}
	needed, err := r.needsComparison(ids)
	if err != nil {
		return &repair.BlockedError{Reason: "Replacement blocked: " + err.Error()}
	}
	if !needed {
		return nil
	}
	grab := controller.LatestMatchingGrab(o.History, movie.ID, o.Queue.DownloadID)
	if grab == nil || grab.Quality == nil || !movie.File.PredatesAutomaticGrab(grab.ReleaseSource, grab.OccurredAt) {
		return &repair.BlockedError{Reason: "Replacement blocked: no automatic grab after the current file was added"}
	}
	profile, err := adapter.Client.ReadProfile(ctx, movie.ProfileID)
	if err != nil {
		return err
	}
	r.profile = &profile
	return nil
}

func (r authorizedRepair) verifyReplacement(command controller.RadarrManualImportCommand, video controller.VideoEvidence) (controller.RadarrManualImportCommand, error) {
	if r.profile == nil {
		return command, nil
	}
	quality := command.File.Quality
	movie := r.source.LocalSnapshot.Observation.Movie
	next := &starr.Quality{Quality: &starr.BaseQuality{ID: quality.Quality.ID, Name: quality.Quality.Name}}
	if rev := quality.Revision; rev != nil {
		next.Revision = &starr.QualityRevision{Version: rev.Version, Real: rev.Real, IsRepack: rev.IsRepack}
	}
	blocked := func(reason string) (controller.RadarrManualImportCommand, error) {
		message := fmt.Sprintf("Replacement blocked: %s → %s: %s", movie.File.QualityName(), next.Quality.Name, reason)
		return controller.RadarrManualImportCommand{}, &repair.BlockedError{Reason: message}
	}
	// Cropped widescreen encodes can retain the full width but fewer lines.
	resolution := int64(quality.Quality.Resolution)
	if resolution <= 0 || video.Height <= 0 || (video.Height < resolution && video.Width < resolution*16/9) {
		return blocked("cannot verify video resolution")
	}
	var names []string
	command.File.Languages = nil
	for _, code := range video.Audio {
		language, ok := audioLanguages[code]
		if ok && !slices.Contains(names, language.Name) {
			names = append(names, language.Name)
			command.File.Languages = append(command.File.Languages, language)
		}
	}
	gain, err := r.profile.AudioGain(movie.File.Languages, names)
	if err != nil {
		return blocked(err.Error() + ". Replacement audio: " + replacementAudio(video.Audio, names))
	}
	change := servarr.Replacement{Current: movie.File, Candidate: next, PreferredAudioGain: gain}
	if err := change.Check(*r.profile); err != nil {
		return blocked(err.Error())
	}
	return command, nil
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

// Only stream tags count. A release title can list subtitle languages as audio.
var audioLanguages = map[string]controller.RadarrLanguage{
	"eng": {ID: 1, Name: "English"}, "rus": {ID: 11, Name: "Russian"},
	"pol": {ID: 12, Name: "Polish"}, "cze": {ID: 25, Name: "Czech"},
	"ces": {ID: 25, Name: "Czech"}, "ukr": {ID: 32, Name: "Ukrainian"},
	"fre": {ID: 2, Name: "French"}, "fra": {ID: 2, Name: "French"},
	"spa": {ID: 3, Name: "Spanish"}, "ger": {ID: 4, Name: "German"},
	"deu": {ID: 4, Name: "German"}, "ita": {ID: 5, Name: "Italian"},
	"jpn": {ID: 8, Name: "Japanese"},
}
