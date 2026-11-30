package lidarrrepair

import (
	"fmt"
	"path/filepath"

	"github.com/booxter/nix-config/media-repair/internal/downloadsource"
	"github.com/booxter/nix-config/media-repair/internal/workspaces"
	"github.com/booxter/nix-config/media-repair/lidarrcontracts"
)

func (record Record) savedSource() (*downloadsource.SavedSource, error) {
	repairCase, err := lidarrcontracts.DecodeCase(record.Case)
	if err != nil {
		return nil, err
	}
	if len(repairCase.Artifacts) == 0 || len(record.Bindings) != len(repairCase.Artifacts) {
		return nil, fmt.Errorf("stored Lidarr artifacts and bindings do not match")
	}
	bindings := make(map[string]ImportBinding, len(record.Bindings))
	for _, binding := range record.Bindings {
		if _, duplicate := bindings[binding.ArtifactID]; duplicate {
			return nil, fmt.Errorf("stored Lidarr binding %q is duplicated", binding.ArtifactID)
		}
		bindings[binding.ArtifactID] = binding
	}
	snapshot := workspaces.Snapshot{Root: record.WorkspaceRoot}
	for index, artifact := range repairCase.Artifacts {
		binding, found := bindings[artifact.ArtifactID]
		if !found || artifact.ArtifactID != caseArtifactID(index) ||
			binding.Path != filepath.Join(snapshot.Root, filepath.FromSlash(artifact.RelativePath)) {
			return nil, fmt.Errorf("stored Lidarr artifact %q changed binding", artifact.ArtifactID)
		}
		snapshot.Files = append(snapshot.Files, workspaces.File{
			ID: artifact.ArtifactID, RelativePath: artifact.RelativePath,
			SizeBytes: artifact.SizeBytes, Fingerprint: artifact.Fingerprint,
		})
	}
	return &downloadsource.SavedSource{Correlation: record.Correlation, Workspace: snapshot}, nil
}
