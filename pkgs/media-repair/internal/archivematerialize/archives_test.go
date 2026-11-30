package archivematerialize

import (
	"context"
	"os"
	"path/filepath"
	"slices"
	"testing"

	"github.com/booxter/nix-config/media-repair/internal/controller"
	"github.com/booxter/nix-config/media-repair/internal/fileidentity"
	"github.com/booxter/nix-config/media-repair/internal/workerclient"
	"github.com/booxter/nix-config/media-repair/worker/materialize"
)

type fakeWorker struct {
	root      string
	rarResult materialize.Success
}

func TestArchiveSelectionHonorsDownloadOwnershipAndCompletion(t *testing.T) {
	t.Parallel()
	inventory := controller.FileInventory{}
	for _, name := range []string{"two.ISO", "one.rar", "three.tar", "movie.mkv", "unselected.iso", "incomplete.iso", "neighbor.iso"} {
		id := controller.FileID(name)
		file := controller.InventoryFile{ID: id, PathComponents: []string{name},
			DownloadFile: &controller.DownloadFileReference{Selected: true, LengthBytes: 100, BytesCompleted: 100}}
		switch name {
		case "unselected.iso":
			file.DownloadFile.Selected = false
		case "incomplete.iso":
			file.DownloadFile.BytesCompleted = 99
		case "neighbor.iso":
			file.DownloadFile = nil
		}
		inventory.Files = append(inventory.Files, file)
		inventory.Paths = append(inventory.Paths, controller.FilePathMapping{FileID: id, AbsolutePath: "/downloads/" + name})
	}
	archives, err := findArchives(inventory)
	if err != nil {
		t.Fatal(err)
	}
	var paths []string
	for _, archive := range archives {
		paths = append(paths, archive.Path)
	}
	if !slices.Equal(paths, []string{"/downloads/one.rar", "/downloads/three.tar", "/downloads/two.ISO"}) {
		t.Fatalf("archive selection included unowned or unfinished files: %v", paths)
	}
}

func (worker *fakeWorker) MaterializeArchives(
	context.Context,
	[]workerclient.ArchiveInput,
	string,
) (materialize.Success, error) {
	return worker.rarResult, nil
}

func (worker *fakeWorker) ResolvePublishedPath(_ string, components []string) (string, error) {
	return filepath.Join(append([]string{worker.root}, components...)...), nil
}

func TestMaterializeArchive(t *testing.T) {
	t.Parallel()
	root := t.TempDir()
	workspace := []string{".media-repair", "workspaces", "radarr:test"}
	artifactComponents := append(append([]string(nil), workspace...), "Movie", "movie.mkv")
	artifactPath := filepath.Join(append([]string{root}, artifactComponents...)...)
	if err := os.MkdirAll(filepath.Dir(artifactPath), 0o700); err != nil {
		t.Fatal(err)
	}
	if err := os.WriteFile(artifactPath, []byte("video"), 0o600); err != nil {
		t.Fatal(err)
	}
	worker := &fakeWorker{root: root, rarResult: materialize.Success{
		Operation: materialize.OperationMaterializeArchives,
		RootID:    "downloads", WorkspaceComponents: workspace,
		Artifacts: []materialize.Artifact{{
			ArtifactID: "artifact:movie", PathComponents: artifactComponents,
			RelativePath: "Movie/movie.mkv", SizeBytes: 5,
		}},
	}}
	instance, err := New(worker)
	if err != nil {
		t.Fatal(err)
	}
	inventory := controller.FileInventory{
		Files: []controller.InventoryFile{{
			ID: "archive", PathComponents: []string{"release.rar"},
			Fingerprint:  fileidentity.Snapshot{Device: 1, Inode: 2, SizeBytes: 100, MTimeNS: 3},
			DownloadFile: &controller.DownloadFileReference{LengthBytes: 100, BytesCompleted: 100, Selected: true},
		}},
		Paths: []controller.FilePathMapping{{FileID: "archive", AbsolutePath: "/downloads/release.rar"}},
	}

	source, found, err := instance.Materialize(context.Background(), "radarr", 71, inventory)
	if err != nil {
		t.Fatal(err)
	}
	if !found || source.Workspace.Root != filepath.Join(root, filepath.Join(workspace...)) {
		t.Fatalf("expected extracted workspace, got %q (found = %v)", source.Workspace.Root, found)
	}
	if len(source.Inventory.Files) != 1 || len(source.Workspace.Files) != 1 {
		t.Fatalf("expected one extracted file, got %#v", source)
	}
	file := source.Inventory.Files[0]
	if filepath.Join(file.PathComponents...) != "Movie/movie.mkv" || file.DownloadFile == nil {
		t.Fatalf("expected the extracted file in the inventory, got %#v", source)
	}
}
