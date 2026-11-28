package repairradarr

import (
	"context"
	"errors"
	"fmt"
	"path/filepath"
	"reflect"
	"strings"
	"testing"

	"github.com/booxter/nix-config/media-repair/internal/controller"
)

func TestSourceSelectionPrefersMediaFilesToArchives(t *testing.T) {
	fixture := inspectionFixture()
	fixture.files.inventory = sourceInventory("movie.mkv", "cover.rar")
	fixture.archives = &fakeArchiveMaterializer{err: errors.New("cover archive contains no video")}
	inspector := newTestInspector(t, fixture.dependencies())
	source, err := inspector.prepareSource(context.Background(), controller.DownloadCorrelation{
		Radarr: fixture.record, DownloadRoot: fixture.record.OutputPath,
	})
	if err != nil || source.Root != fixture.record.OutputPath || !reflect.DeepEqual(source.Inventory, fixture.files.inventory) {
		t.Fatalf("original media lost to its companion archive: %+v, %v", source, err)
	}
}

func TestSourceSelectionRetainsUnknownInputAndArchiveErrors(t *testing.T) {
	fixture := inspectionFixture()
	fixture.files.inventory = sourceInventory("readme.txt")
	fixture.archives = &fakeArchiveMaterializer{}
	inspector := newTestInspector(t, fixture.dependencies())
	correlation := controller.DownloadCorrelation{Radarr: fixture.record, DownloadRoot: fixture.record.OutputPath}
	source, err := inspector.prepareSource(context.Background(), correlation)
	if err != nil || !reflect.DeepEqual(source.Inventory, fixture.files.inventory) || source.Root != correlation.DownloadRoot {
		t.Fatalf("unknown input evidence was lost: %+v, %v", source, err)
	}

	archiveError := errors.New("archive extraction failed")
	fixture.files.inventory = sourceInventory("movie.rar")
	fixture.archives.err = archiveError
	if _, err := inspector.prepareSource(context.Background(), correlation); !errors.Is(err, archiveError) {
		t.Fatalf("archive failure was hidden by fallback: %v", err)
	}
}

func sourceInventory(paths ...string) controller.FileInventory {
	var inventory controller.FileInventory
	for index, path := range paths {
		file := inventoryFile(controller.FileID(fmt.Sprintf("file:source-%d", index)), path, 100, uint64(index+1), index)
		file.PathComponents = strings.Split(path, "/")
		inventory.Files = append(inventory.Files, file)
		inventory.Paths = append(inventory.Paths, controller.FilePathMapping{
			FileID: file.ID, AbsolutePath: filepath.Join("/downloads/Example_Movie", path),
		})
	}
	return inventory
}
