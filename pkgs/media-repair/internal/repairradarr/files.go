package repairradarr

import (
	"context"
	"fmt"
	"os"
	"path/filepath"
	"strings"

	"github.com/booxter/nix-config/media-repair/internal/casebuilder"
	"github.com/booxter/nix-config/media-repair/internal/controller"
	"github.com/booxter/nix-config/media-repair/internal/dvdvideo"
	"github.com/booxter/nix-config/media-repair/internal/fileidentity"
	"github.com/booxter/nix-config/media-repair/internal/mkvmerge"
)

type sourceInput struct {
	queueID int64
	source  controller.VideoSource
}

// A nil source means the handler does not recognize this input.
type sourceHandler func(context.Context, sourceInput) (*controller.VideoSource, error)

// prepareSource chooses the files once so the probe results and Radarr's
// import options describe the same download or extracted archive.
func (inspector *Inspector) prepareSource(
	ctx context.Context,
	queueID int64,
	correlation controller.DownloadCorrelation,
) (controller.VideoSource, error) {
	inventory, err := inspector.dependencies.Files.Inventory(ctx, correlation)
	if err != nil {
		return controller.VideoSource{}, fmt.Errorf("inventory download files: %w", err)
	}

	input := sourceInput{
		queueID: queueID,
		source:  controller.VideoSource{Root: correlation.DownloadRoot, Inventory: inventory},
	}
	for _, handle := range []sourceHandler{dvdSource, bluRaySource, mediaSource, inspector.archiveSource} {
		source, err := handle(ctx, input)
		if err != nil {
			return controller.VideoSource{}, err
		}
		if source != nil {
			return *source, nil
		}
	}
	// Keep unknown inputs as evidence so the planner can explain the stop.
	return input.source, nil
}

func dvdSource(_ context.Context, input sourceInput) (*controller.VideoSource, error) {
	if dvdvideo.HasStructure(input.source.Inventory) {
		return &input.source, nil
	}
	return nil, nil
}

func bluRaySource(_ context.Context, input sourceInput) (*controller.VideoSource, error) {
	if mkvmerge.HasBluRayStructure(input.source.Inventory) {
		return &input.source, nil
	}
	return nil, nil
}

func mediaSource(_ context.Context, input sourceInput) (*controller.VideoSource, error) {
	for _, assessment := range controller.ClassifyMediaFiles(input.source.Inventory) {
		if assessment.ProbeCandidate() {
			return &input.source, nil
		}
	}
	return nil, nil
}

func (inspector *Inspector) archiveSource(ctx context.Context, input sourceInput) (*controller.VideoSource, error) {
	if inspector.dependencies.Archives == nil {
		return nil, nil
	}
	source, found, err := inspector.dependencies.Archives.Materialize(ctx, "radarr", input.queueID, input.source.Inventory)
	if err != nil {
		return nil, fmt.Errorf("materialize archive: %w", err)
	}
	if !found {
		return nil, nil
	}
	return &controller.VideoSource{
		Root: source.Workspace.Root, Workspace: &source.Workspace, Inventory: source.Inventory,
	}, nil
}

// The shared resolver verified every staged file against its content hash.
// Reuse media facts, but bind execution to the files' current local metadata.
func restoreVideoSource(saved casebuilder.Observation) (controller.VideoSource, error) {
	workspace := saved.Workspace
	source := controller.VideoSource{Root: workspace.Root, Workspace: workspace, ExistingProbes: saved.Probes}
	for _, file := range workspace.Files {
		path := filepath.Join(workspace.Root, filepath.FromSlash(file.RelativePath))
		info, err := os.Lstat(path)
		if err != nil {
			return controller.VideoSource{}, err
		}
		snapshot, err := fileidentity.FromFileInfo(info)
		if err != nil {
			return controller.VideoSource{}, err
		}
		id := controller.FileID(file.ID)
		source.Inventory.Files = append(source.Inventory.Files, controller.InventoryFile{
			ID: id, PathComponents: strings.Split(file.RelativePath, "/"), Fingerprint: snapshot,
			DownloadFile: &controller.DownloadFileReference{
				LengthBytes: file.SizeBytes, BytesCompleted: file.SizeBytes, Selected: true,
			},
		})
		source.Inventory.Paths = append(source.Inventory.Paths, controller.FilePathMapping{FileID: id, AbsolutePath: path})
	}
	return source, nil
}
