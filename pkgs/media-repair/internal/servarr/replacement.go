package servarr

import (
	"fmt"
	"slices"
	"strings"
	"time"

	"golift.io/starr"
)

// The adapter verifies the selected media and any app-specific vetoes first.
// A grab is evidence of intent, never proof of a particular file's quality.
type Replacement struct {
	Current            LibraryFile
	Candidate          *starr.Quality
	PreferredAudioGain int
}

func (file LibraryFile) PredatesAutomaticGrab(source string, grabbed time.Time) bool {
	switch source {
	case "Search", "UserInvokedSearch", "Rss":
		return file.ID > 0 && !file.Added.IsZero() && file.Added.Before(grabbed)
	}
	return false
}

func (r Replacement) Check(profile Profile) error {
	old, next := r.Current.Quality, r.Candidate
	if r.Current.ID <= 0 || old == nil || next == nil || old.Quality == nil || next.Quality == nil {
		return fmt.Errorf("missing file identity or quality")
	}
	before, _ := profile.Rank(old.Quality.ID)
	after, allowed := profile.Rank(next.Quality.ID)
	switch {
	case !profile.UpgradeAllowed:
		return fmt.Errorf("profile disables upgrades")
	case before == 0 || after == 0:
		return fmt.Errorf("unknown quality in profile")
	case !allowed:
		return fmt.Errorf("candidate quality is disabled")
	case after < before:
		return fmt.Errorf("lower quality")
	case after > before:
		return nil
	case old.Revision == nil || next.Revision == nil:
		return fmt.Errorf("missing revision")
	case next.Revision.Real < old.Revision.Real || next.Revision.Version < old.Revision.Version:
		return fmt.Errorf("lower revision")
	case next.Revision.Real > old.Revision.Real || next.Revision.Version > old.Revision.Version:
		return nil
	case r.PreferredAudioGain >= max(1, profile.MinUpgradeFormatScore):
		return nil
	default:
		return fmt.Errorf("no verified improvement")
	}
}

func CheckAudioLanguages(existing, candidate []string) error {
	if len(existing) == 0 || slices.Contains(existing, "Unknown") {
		return fmt.Errorf("Radarr has incomplete audio language information for the existing file")
	}
	if len(candidate) == 0 {
		return fmt.Errorf("cannot verify any audio language in the replacement")
	}
	return nil
}

// Only the repository's language-only formats can be inferred from audio
// streams. In particular, title markers are not evidence of a voice-over.
func (p Profile) AudioGain(existing, candidate []string) (int, error) {
	if err := CheckAudioLanguages(existing, candidate); err != nil {
		return 0, err
	}
	gain := 0
	for _, format := range p.FormatItems {
		language, ok := strings.CutPrefix(format.Name, "Prefer with ")
		if !ok {
			language, ok = strings.CutPrefix(format.Name, "Prefer ")
		}
		if !ok || format.Score <= 0 {
			continue
		}
		had, has := slices.Contains(existing, language), slices.Contains(candidate, language)
		if had && !has {
			return 0, fmt.Errorf("cannot verify preferred %s audio in the replacement", language)
		}
		if !had && has {
			gain += format.Score
		}
	}
	return gain, nil
}
