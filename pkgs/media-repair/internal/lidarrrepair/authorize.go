package lidarrrepair

import (
	"fmt"
	"reflect"
	"sort"

	"github.com/booxter/nix-config/media-repair/lidarrcontracts"
	"golift.io/starr"
)

type AuthorizedTrack struct {
	PreviousFileID          int64
	ArtifactID              string
	ArtifactFingerprint     string
	TrackID                 int64
	Path                    string
	Quality                 *starr.Quality
	IndexerFlags            int
	DownloadID              string
	DisableReleaseSwitching bool
}

type AuthorizedImport struct {
	WorkspaceRoot string
	CaseID        string
	CapabilityID  string
	QueueID       int64
	ArtistID      int64
	AlbumID       int64
	ReleaseID     int64
	Tracks        []AuthorizedTrack
}

type EvidenceChangedError struct {
	Reason string
}

func (failure *EvidenceChangedError) Error() string {
	return failure.Reason
}

func AuthorizeImport(
	planned Record,
	current Evidence,
) (AuthorizedImport, bool, error) {
	plannedCase, err := planned.PlanningCase()
	if err != nil {
		return AuthorizedImport{}, false, fmt.Errorf("decode planned Lidarr case: %w", err)
	}
	decision, err := lidarrcontracts.DecodeDecision(planned.Decision)
	if err != nil {
		return AuthorizedImport{}, false, fmt.Errorf("decode planned Lidarr decision: %w", err)
	}
	if decision.Kind == lidarrcontracts.ActionNoRepair {
		return AuthorizedImport{}, false, nil
	}
	if planned.QueueID != current.Queue.ID || planned.QueueID != current.Case.Queue.QueueID ||
		planned.SourceKind != current.SourceKind || planned.SourcePath != current.SourcePath ||
		planned.SourceFingerprint != current.SourceFingerprint ||
		planned.WorkspaceRoot != current.WorkspaceRoot {
		return AuthorizedImport{}, false, &EvidenceChangedError{Reason: "current Lidarr evidence does not match the planned case"}
	}
	if !reflect.DeepEqual(planned.Bindings, current.Bindings) {
		return AuthorizedImport{}, false, &EvidenceChangedError{Reason: "current Lidarr import bindings changed after planning"}
	}
	current.Case, err = planned.remaining(current.Case)
	if err != nil {
		return AuthorizedImport{}, false, err
	}
	validate := ValidateDecision
	if current.Recovered {
		validate = validateDecisionSelection
	} else if plannedCase.CaseID != current.Case.CaseID {
		return AuthorizedImport{}, false, &EvidenceChangedError{Reason: "current Lidarr evidence does not match the planned case"}
	}
	if err := validate(current.Case, decision); err != nil {
		return AuthorizedImport{}, false, fmt.Errorf("revalidate planned Lidarr repair: %w", err)
	}
	selected := decision.ImportMissingTracks
	if selected == nil {
		return AuthorizedImport{}, false, fmt.Errorf("Lidarr import decision is missing")
	}

	bindings := make(map[string]ImportBinding, len(current.Bindings))
	for _, binding := range current.Bindings {
		bindings[binding.ArtifactID] = binding
	}
	fingerprints := artifactFingerprints(current.Case.Artifacts)
	albumHasFiles := false
	existing := make(map[int64]bool)
	for _, track := range current.Case.Tracks {
		existing[track.TrackID] = track.HasFile
		albumHasFiles = albumHasFiles || track.HasFile
	}

	authorized := AuthorizedImport{
		WorkspaceRoot: current.WorkspaceRoot,
		CaseID:        plannedCase.CaseID, CapabilityID: selected.CapabilityID,
		QueueID: current.Queue.ID, ArtistID: current.Case.Album.ArtistID,
		AlbumID: selected.AlbumID, ReleaseID: selected.ReleaseID,
		Tracks: make([]AuthorizedTrack, len(selected.Mappings)),
	}
	for index, mapping := range selected.Mappings {
		binding, found := bindings[mapping.ArtifactID]
		fingerprint, fingerprintFound := fingerprints[mapping.ArtifactID]
		if !found || !fingerprintFound || binding.Quality == nil ||
			binding.DownloadID != current.Queue.DownloadID {
			return AuthorizedImport{}, false, fmt.Errorf(
				"Lidarr import mapping %d has no complete current binding",
				index,
			)
		}
		if existing[mapping.TrackID] || binding.UpgradeTrackID != 0 {
			if binding.UpgradeTrackID != mapping.TrackID || binding.PreviousFileID <= 0 || !existing[mapping.TrackID] {
				return AuthorizedImport{}, false, fmt.Errorf("Lidarr replacement does not match the verified track")
			}
		}
		authorized.Tracks[index] = AuthorizedTrack{
			PreviousFileID: binding.PreviousFileID,
			ArtifactID:     mapping.ArtifactID, ArtifactFingerprint: fingerprint,
			TrackID: mapping.TrackID, Path: binding.Path, Quality: binding.Quality,
			IndexerFlags: binding.IndexerFlags, DownloadID: binding.DownloadID,
			DisableReleaseSwitching: albumHasFiles,
		}
	}
	sort.Slice(authorized.Tracks, func(left, right int) bool {
		return authorized.Tracks[left].TrackID < authorized.Tracks[right].TrackID
	})
	return authorized, true, nil
}
