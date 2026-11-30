package repairradarr

import (
	"context"
	"errors"
	"fmt"
	"path/filepath"
	"reflect"
	"strings"
	"testing"

	"github.com/booxter/nix-config/media-repair/internal/archivematerialize"
	"github.com/booxter/nix-config/media-repair/internal/controller"
	"github.com/booxter/nix-config/media-repair/internal/dvdvideo"
	"github.com/booxter/nix-config/media-repair/internal/workspaces"
)

func TestSourceSelectionPrefersDiscAndMediaFilesToArchives(t *testing.T) {
	for _, scenario := range []struct {
		name  string
		paths []string
	}{
		{"DVD", []string{"VIDEO_TS/VIDEO_TS.IFO", "VIDEO_TS/VTS_01_0.IFO", "VIDEO_TS/VTS_01_1.VOB", "cover.rar"}},
		{"incomplete DVD", []string{"VIDEO_TS.IFO", "VTS_01_2.VOB", "cover.rar"}},
		{"DVD with sample", []string{"VIDEO_TS.IFO", "VTS_01_0.IFO", "VTS_01_1.VOB", "sample.mkv", "cover.rar"}},
		{"Blu-ray", []string{"BDMV/PLAYLIST/00001.mpls", "BDMV/STREAM/00001.m2ts", "cover.rar"}},
		{"media file", []string{"movie.mkv", "cover.rar"}},
	} {
		t.Run(scenario.name, func(t *testing.T) {
			fixture := inspectionFixture()
			fixture.files.inventory = sourceInventory(scenario.paths...)
			fixture.archives = &fakeArchiveMaterializer{err: errors.New("cover archive contains no video")}
			inspector := newTestInspector(t, fixture.dependencies())
			source, err := inspector.prepareSource(context.Background(), fixture.record.ID, controller.DownloadCorrelation{
				Subject: fixture.record.DownloadSubject(), DownloadRoot: fixture.record.OutputPath,
			})
			if err != nil || source.Root != fixture.record.OutputPath || !reflect.DeepEqual(source.Inventory, fixture.files.inventory) {
				t.Fatalf("original media lost to its companion archive: %+v, %v", source, err)
			}
		})
	}
}

func TestSourceSelectionContinuesPastUnrecognizedDiscInputs(t *testing.T) {
	for _, paths := range [][]string{
		{"movie.rar"},
		{"VIDEO_TS.IFO", "movie.rar"},
		{"Disc1/VIDEO_TS.IFO", "Disc2/VTS_01_1.VOB", "movie.rar"},
	} {
		t.Run(strings.Join(paths, ","), func(t *testing.T) {
			fixture := inspectionFixture()
			fixture.files.inventory = sourceInventory(paths...)
			fixture.archives = &fakeArchiveMaterializer{found: true, source: archivematerialize.Source{Workspace: workspaces.Snapshot{Root: "/extracted"}}}
			inspector := newTestInspector(t, fixture.dependencies())
			source, err := inspector.prepareSource(context.Background(), fixture.record.ID, controller.DownloadCorrelation{Subject: fixture.record.DownloadSubject()})
			if err != nil || source.Root != "/extracted" {
				t.Fatalf("archive was not selected after disc handlers declined: %+v, %v", source, err)
			}
		})
	}
}

func TestSourceSelectionRetainsUnknownInputAndArchiveErrors(t *testing.T) {
	fixture := inspectionFixture()
	fixture.files.inventory = sourceInventory("readme.txt")
	fixture.archives = &fakeArchiveMaterializer{}
	inspector := newTestInspector(t, fixture.dependencies())
	correlation := controller.DownloadCorrelation{Subject: fixture.record.DownloadSubject(), DownloadRoot: fixture.record.OutputPath}
	source, err := inspector.prepareSource(context.Background(), fixture.record.ID, correlation)
	if err != nil || !reflect.DeepEqual(source.Inventory, fixture.files.inventory) || source.Root != correlation.DownloadRoot {
		t.Fatalf("unknown input evidence was lost: %+v, %v", source, err)
	}

	archiveError := errors.New("archive extraction failed")
	fixture.files.inventory = sourceInventory("movie.rar")
	fixture.archives.err = archiveError
	if _, err := inspector.prepareSource(context.Background(), fixture.record.ID, correlation); !errors.Is(err, archiveError) {
		t.Fatalf("archive failure was hidden by fallback: %v", err)
	}
}

func TestDiscInspectionFailureDoesNotFallBackToArchive(t *testing.T) {
	fixture := inspectionFixture()
	fixture.files.inventory = sourceInventory("VIDEO_TS.IFO", "VTS_01_0.IFO", "VTS_01_1.VOB", "cover.rar")
	fixture.radarr.imports = nil
	fixture.archives = &fakeArchiveMaterializer{found: true, source: archivematerialize.Source{Workspace: workspaces.Snapshot{Root: "/extracted"}}}
	discError := errors.New("DVD navigation is damaged")
	dependencies := fixture.dependencies()
	dependencies.DVDs = failingDVDIdentifier{err: discError}
	inspector := newTestInspector(t, dependencies)
	result := inspector.Inspect(context.Background(), fixture.record, nil)
	if !errors.Is(result.Err, discError) || result.Case != nil {
		t.Fatalf("DVD failure was hidden by another handler: %+v", result)
	}
}

type failingDVDIdentifier struct{ err error }

func (identifier failingDVDIdentifier) IdentifyDVD(context.Context, dvdvideo.Target) ([]dvdvideo.Title, error) {
	return nil, identifier.err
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
