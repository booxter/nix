package repairradarr

import (
	"crypto/sha256"
	"errors"
	"fmt"
	"os"
	"path/filepath"
	"strings"
	"testing"

	"github.com/booxter/nix-config/media-repair/internal/archivematerialize"
	"github.com/booxter/nix-config/media-repair/internal/controller"
	"github.com/booxter/nix-config/media-repair/internal/fileidentity"
	"github.com/booxter/nix-config/media-repair/internal/workspaces"
)

func TestMovieInspectionRecoversVerifiedWorkspaceAndRefreshesLibrary(t *testing.T) {
	t.Parallel()
	fixture := inspectionFixture()
	downloadRoot, workspaceRoot := t.TempDir(), t.TempDir()
	fixture.record.OutputPath = downloadRoot
	fixture.transmission.torrent.OutputPath = downloadRoot
	fixture.radarr.imports = nil
	fixture.files.inventory = sourceInventory("movie.rar")
	archivePath := filepath.Join(downloadRoot, "movie.rar")
	fixture.files.inventory.Paths[0].AbsolutePath = archivePath
	fixture.transmission.torrent.Files = []controller.DownloadFile{{
		Path: archivePath, Selected: true, LengthBytes: 100, BytesCompleted: 100, HasIndex: true,
	}}
	path := filepath.Join(workspaceRoot, "movie.mkv")
	if err := os.WriteFile(path, []byte("video"), 0o600); err != nil {
		t.Fatal(err)
	}
	info, err := os.Stat(path)
	if err != nil {
		t.Fatal(err)
	}
	snapshot, err := fileidentity.FromFileInfo(info)
	if err != nil {
		t.Fatal(err)
	}
	id := controller.FileID("artifact:movie")
	fixture.archives = &fakeArchiveMaterializer{found: true, source: archivematerialize.Source{
		Workspace: workspaces.Snapshot{Root: workspaceRoot, Files: []workspaces.File{{
			ID: string(id), RelativePath: "movie.mkv", SizeBytes: 5,
			Fingerprint: fmt.Sprintf("sha256:%x", sha256.Sum256([]byte("video"))),
		}}},
		Inventory: controller.FileInventory{
			Files: []controller.InventoryFile{{
				ID: id, PathComponents: []string{"movie.mkv"}, Fingerprint: snapshot,
				DownloadFile: &controller.DownloadFileReference{LengthBytes: 5, BytesCompleted: 5, Selected: true},
			}},
			Paths: []controller.FilePathMapping{{FileID: id, AbsolutePath: path}},
		},
	}}
	fixture.probes.files = map[string]controller.FileFingerprint{path: snapshot}
	inspector := newTestInspector(t, fixture.dependencies())
	planned := requireCase(t, inspector.Inspect(t.Context(), fixture.record, nil))
	if err := os.RemoveAll(downloadRoot); err != nil {
		t.Fatal(err)
	}
	fixture.transmission.found = false
	recovered := requireCase(t, inspector.Inspect(t.Context(), fixture.record, planned))
	if _, matches := recovered.ForSavedPlan(*planned); !matches {
		t.Fatal("verified workspace could not authorize the existing movie plan")
	}
	fixture.radarr.movie.Title = "Updated library title"
	updated := requireCase(t, inspector.Inspect(t.Context(), fixture.record, planned))
	if updated.Request.Radarr.Movie.Title != fixture.radarr.movie.Title {
		t.Fatal("recovery reused stale movie facts")
	}
	if err := os.WriteFile(path, []byte("VIDEO"), 0o600); err != nil {
		t.Fatal(err)
	}
	result := inspector.Inspect(t.Context(), fixture.record, planned)
	if result.Case != nil || result.Err == nil || !strings.Contains(result.Err.Error(), "changed contents") {
		t.Fatalf("same-size workspace edit was accepted: %+v", result)
	}

	// A source that returns damaged must fail on its own evidence, rather
	// than silently using an older prepared copy.
	if err := os.Mkdir(downloadRoot, 0o700); err != nil {
		t.Fatal(err)
	}
	fixture.transmission.found = true
	fixture.archives.err = errors.New("damaged source archive")
	result = inspector.Inspect(t.Context(), fixture.record, planned)
	if result.Case != nil || !errors.Is(result.Err, fixture.archives.err) {
		t.Fatalf("damaged source was hidden by workspace recovery: %+v", result)
	}
}
