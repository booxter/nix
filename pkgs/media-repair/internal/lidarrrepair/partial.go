package lidarrrepair

import (
	"encoding/json"
	"fmt"
	"slices"

	"github.com/booxter/nix-config/media-repair/lidarrcontracts"
)

// Lidarr history can lead the catalog. Wait for every confirmed track to
// appear before planning the remainder against the new set of missing tracks.
func (record *Record) ConfirmTracks(plan json.RawMessage, tracks []lidarrcontracts.Track) (bool, error) {
	decision, err := lidarrcontracts.DecodeDecision(plan)
	if err != nil {
		return false, err
	}
	selected := decision.ImportMissingTracks
	if selected == nil {
		return false, fmt.Errorf("confirmed import has no track mappings")
	}
	present := make(map[int64]bool)
	for _, track := range tracks {
		present[track.TrackID] = track.HasFile
	}
	for _, mapping := range selected.Mappings {
		if !present[mapping.TrackID] {
			return false, nil
		}
	}

	previous, err := record.PlanningCase()
	if err != nil {
		return false, err
	}
	if err := ValidateDecision(previous, decision); err != nil {
		return false, err
	}
	if record.ImportedFiles == nil {
		record.ImportedFiles = make(map[string]bool)
	}
	fingerprints := artifactFingerprints(previous.Artifacts)
	segments := record.cueSegments()
	for _, mapping := range selected.Mappings {
		record.ImportedFiles[fingerprints[mapping.ArtifactID]] = true
		if segment := segments[mapping.ArtifactID]; segment != "" {
			record.ImportedFiles[segment] = true
		}
	}
	return true, nil
}

func (record Record) cueSegments() map[string]string {
	segments := make(map[string]string)
	for _, binding := range record.Bindings {
		if binding.CueSegment != "" {
			segments[binding.ArtifactID] = binding.CueSegment
		}
	}
	return segments
}

func artifactFingerprints(files []lidarrcontracts.Artifact) map[string]string {
	fingerprints := make(map[string]string, len(files))
	for _, file := range files {
		fingerprints[file.ArtifactID] = file.Fingerprint
	}
	return fingerprints
}

// Keep the full workspace for recovery and removal checks. File IDs are
// positional, so identify consumed audio by its content across inspections.
func (record Record) PlanningCase() (lidarrcontracts.Case, error) {
	c, err := lidarrcontracts.DecodeCase(record.Case)
	if err != nil {
		return lidarrcontracts.Case{}, err
	}
	return record.remaining(c)
}

func (record Record) remaining(c lidarrcontracts.Case) (lidarrcontracts.Case, error) {
	if len(record.ImportedFiles) == 0 {
		return c, nil
	}
	used := make(map[string]bool)
	for _, binding := range record.Bindings {
		if record.ImportedFiles[binding.CueSegment] {
			used[binding.ArtifactID] = true
		}
	}
	for _, file := range c.Artifacts {
		if record.ImportedFiles[file.Fingerprint] {
			used[file.ArtifactID] = true
		}
	}
	c.Artifacts = slices.DeleteFunc(slices.Clone(c.Artifacts), func(file lidarrcontracts.Artifact) bool {
		return used[file.ArtifactID]
	})
	c.Assessments = slices.DeleteFunc(slices.Clone(c.Assessments), func(item lidarrcontracts.Assessment) bool {
		return used[item.ArtifactID]
	})
	c.Capabilities = slices.Clone(c.Capabilities)
	for i, capability := range c.Capabilities {
		ids := slices.Clone(capability.ArtifactIDs)
		c.Capabilities[i].ArtifactIDs = slices.DeleteFunc(ids, func(id string) bool { return used[id] })
	}
	var err error
	c.CaseID, err = lidarrcontracts.CalculateCaseID(c)
	return c, err
}
