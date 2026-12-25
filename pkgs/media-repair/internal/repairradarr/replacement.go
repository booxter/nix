package repairradarr

import (
	"context"
	"fmt"
	"slices"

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
	names, languages := verifiedLanguages(video.Audio)
	blocked := func(reason string) (controller.RadarrManualImportCommand, error) {
		message := replacementMessage(r.source.LocalSnapshot.Observation, next.Quality.Name, video, names, r.profile, reason)
		return controller.RadarrManualImportCommand{}, &repair.BlockedError{Reason: "Replacement blocked: " + message}
	}
	// Cropped widescreen encodes can retain the full width but fewer lines.
	resolution := int64(quality.Quality.Resolution)
	if resolution <= 0 || video.Height <= 0 || (video.Height < resolution && video.Width < resolution*16/9) {
		return blocked("cannot verify video resolution")
	}
	gain, err := r.profile.AudioGain(movie.File.Languages, names)
	if err != nil {
		return blocked(err.Error())
	}
	change := servarr.Replacement{Current: movie.File, Candidate: next, PreferredAudioGain: gain}
	if err := change.Check(*r.profile); err != nil {
		return blocked(err.Error())
	}
	command.File.Languages = languages
	return command, nil
}

func verifiedLanguages(codes []string) ([]string, []controller.RadarrLanguage) {
	var names []string
	var languages []controller.RadarrLanguage
	for _, code := range codes {
		language, ok := audioLanguages[code]
		if ok && !slices.Contains(names, language.Name) {
			names = append(names, language.Name)
			languages = append(languages, language)
		}
	}
	return names, languages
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
