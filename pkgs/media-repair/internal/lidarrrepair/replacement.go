package lidarrrepair

import (
	"fmt"
	"strings"

	"github.com/booxter/nix-config/media-repair/internal/lidarr"
	"github.com/booxter/nix-config/media-repair/internal/servarr"
	"github.com/booxter/nix-config/media-repair/lidarrcontracts"
)

// The planner can resolve ambiguous missing tracks. Overwriting a file
// requires a one-to-one match from Lidarr for this exact artifact.
func (facts albumFacts) assessReplacement(binding *ImportBinding, item lidarr.ManualImport, artifact lidarrcontracts.Artifact) {
	if item.AlbumID != facts.album.ID || len(item.TrackIDs) != 1 || item.Quality == nil || item.Quality.Quality == nil {
		return
	}
	for _, track := range facts.tracks {
		if !track.HasFile || track.ID != item.TrackIDs[0] || track.ReleaseID != item.AlbumReleaseID {
			continue
		}
		file := facts.files[track.TrackFileID]
		binding.Comparison = fmt.Sprintf("Track %s: %s → %s", track.TrackNumber, file.QualityName(), item.Quality.Quality.Name)
		if err := facts.checkTrack(track, file, item, artifact, binding.CueSegment); err != nil {
			binding.Comparison += ": " + err.Error()
			return
		}
		binding.UpgradeTrackID = track.ID
		binding.PreviousFileID = file.ID
		return
	}
}

func (facts albumFacts) checkTrack(
	track lidarr.Track,
	file servarr.LibraryFile,
	item lidarr.ManualImport,
	artifact lidarrcontracts.Artifact,
	segment string,
) error {
	// Lidarr applies album coverage failures to every file. A partial
	// import leaves all unselected tracks intact. Keep every other veto.
	for _, rejection := range item.Rejections {
		switch rejection.Reason {
		case "Has missing tracks", "Has unmatched tracks", "Has fewer tracks than existing release":
			continue
		default:
			return fmt.Errorf("Lidarr rejected the file")
		}
	}

	grab := facts.history
	if grab == nil || !file.PredatesAutomaticGrab(grab.Data.ReleaseSource, grab.Date) {
		return fmt.Errorf("no automatic grab after the current file was added")
	}

	for _, other := range facts.tracks {
		if other.ID != track.ID && other.TrackFileID == file.ID {
			return fmt.Errorf("multiple tracks share the current file")
		}
	}
	for _, other := range facts.imports {
		if other.Path != item.Path && contains(other.TrackIDs, track.ID) {
			return fmt.Errorf("multiple files match the track")
		}
	}
	// Lidarr can group both bit depths at the same profile rank.
	quality := item.Quality.Quality.Name
	codec, highResolution := strings.CutSuffix(quality, " 24bit")
	if strings.HasSuffix(file.QualityName(), " 24bit") && !highResolution {
		return fmt.Errorf("lower quality")
	}
	if highResolution && (item.AudioTags == nil || item.AudioTags.Bits < 24) {
		return fmt.Errorf("cannot verify 24-bit audio")
	}
	change := servarr.Replacement{Current: file, Candidate: item.Quality}
	if err := change.Check(facts.profile); err != nil {
		return err
	}
	// A split cue can be encoded as FLAC regardless of the original codec.
	if segment != "" || !matchesCodec(artifact, codec) {
		return fmt.Errorf("cannot verify audio codec")
	}
	return nil
}

func matchesCodec(artifact lidarrcontracts.Artifact, quality string) bool {
	codec := ""
	for _, stream := range artifact.Streams {
		if stream.Kind != "audio" {
			continue
		}
		if stream.Codec == nil || codec != "" {
			return false
		}
		codec = *stream.Codec
	}
	name, _, _ := strings.Cut(strings.ToLower(quality), "-")
	return codec != "" && codec == name
}
