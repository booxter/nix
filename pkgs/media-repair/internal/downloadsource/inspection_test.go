package downloadsource

import (
	"context"
	"crypto/sha256"
	"fmt"
	"os"
	"path/filepath"
	"slices"
	"strings"
	"testing"

	"github.com/booxter/nix-config/media-repair/internal/controller"
	"github.com/booxter/nix-config/media-repair/internal/workspaces"
)

func TestSourceInspectionRecoversOnlyVerifiedMissingSources(t *testing.T) {
	for _, scenario := range []struct {
		name             string
		missingSource    bool
		missingClient    bool
		clientError      error
		resumed          bool
		changedSelection bool
		corrupted        bool
		recovered        bool
		finding          string
		errorText        string
	}{
		{name: "live source"},
		{name: "source removed", missingSource: true, recovered: true},
		{name: "client history expired", missingSource: true, missingClient: true, recovered: true},
		{name: "client outage with workspace", missingSource: true, clientError: context.DeadlineExceeded, recovered: true},
		{name: "missing client with live source", missingClient: true, finding: "download_not_found"},
		{name: "client outage with live source", clientError: context.DeadlineExceeded, errorText: "read download"},
		{name: "download resumed", missingSource: true, resumed: true, finding: "incomplete_download"},
		{name: "selection changed", missingSource: true, changedSelection: true, errorText: "selection changed"},
		{name: "workspace changed", missingSource: true, corrupted: true, errorText: "changed contents"},
	} {
		t.Run(scenario.name, func(t *testing.T) {
			t.Parallel()
			subject, saved, client := sourceFixture(t)
			client.missing, client.err = scenario.missingClient, scenario.clientError
			if scenario.missingSource {
				if err := os.RemoveAll(subject.OutputPath); err != nil {
					t.Fatal(err)
				}
			}
			if scenario.resumed {
				client.download.Complete = false
			}
			if scenario.changedSelection {
				client.download.Files[0].Selected = false
				client.download.Files = append(client.download.Files, controller.DownloadFile{
					Path: filepath.Join(subject.OutputPath, "other.rar"), Selected: true,
					LengthBytes: 4, BytesCompleted: 4,
				})
			}
			if scenario.corrupted {
				if err := os.WriteFile(filepath.Join(saved.Workspace.Root, "movie.mkv"), []byte("DATA"), 0o600); err != nil {
					t.Fatal(err)
				}
			}
			result, err := Inspect(t.Context(), client, subject, &saved)
			if scenario.errorText != "" {
				if err == nil || !strings.Contains(err.Error(), scenario.errorText) {
					t.Fatalf("expected %q, got %v", scenario.errorText, err)
				}
				return
			}
			if err != nil || result.Recovered != scenario.recovered {
				t.Fatalf("inspection = %+v, error = %v", result, err)
			}
			findings := result.Findings()
			if scenario.finding != "" {
				if !slices.Contains(findings, scenario.finding) {
					t.Fatalf("expected %q, got %v", scenario.finding, findings)
				}
			} else if len(findings) != 0 {
				t.Fatalf("unexpected findings: %v", findings)
			}
		})
	}
}

func TestRecoveryCannotRebindAWorkspaceToAnotherDownload(t *testing.T) {
	subject, saved, client := sourceFixture(t)
	if err := os.RemoveAll(subject.OutputPath); err != nil {
		t.Fatal(err)
	}
	client.missing = true
	subject.DownloadID = "another-download"
	if _, err := Inspect(t.Context(), client, subject, &saved); err == nil || !strings.Contains(err.Error(), "identity") {
		t.Fatalf("expected changed download identity to stop recovery, got %v", err)
	}
}

type inspectionClient struct {
	download controller.Download
	missing  bool
	err      error
}

func (client *inspectionClient) Supports(protocol controller.DownloadProtocol, name string) bool {
	return protocol == "torrent" && name == "Transmission"
}

func (client *inspectionClient) Resolve(context.Context, controller.DownloadSubject) (controller.Download, bool, error) {
	return client.download, !client.missing, client.err
}

func sourceFixture(t *testing.T) (controller.DownloadSubject, SavedSource, *inspectionClient) {
	t.Helper()
	subject := controller.DownloadSubject{
		DownloadID: "download", Protocol: "torrent", DownloadClient: "Transmission", OutputPath: t.TempDir(),
	}
	download := controller.Download{
		ID: subject.DownloadID, IDComparison: controller.DownloadIDExact,
		OutputPath: subject.OutputPath, Stable: true, Complete: true, ContentOwnership: controller.DownloadContentManifest,
		Files: []controller.DownloadFile{{
			Path: filepath.Join(subject.OutputPath, "release.rar"), Selected: true, LengthBytes: 4, BytesCompleted: 4,
		}},
	}
	root := t.TempDir()
	if err := os.WriteFile(filepath.Join(root, "movie.mkv"), []byte("data"), 0o600); err != nil {
		t.Fatal(err)
	}
	saved := SavedSource{
		Correlation: controller.CorrelateDownload(subject, download),
		Workspace: workspaces.Snapshot{Root: root, Files: []workspaces.File{{
			ID: "artifact:movie", RelativePath: "movie.mkv", SizeBytes: 4,
			Fingerprint: fmt.Sprintf("sha256:%x", sha256.Sum256([]byte("data"))),
		}}},
	}
	client := &inspectionClient{download: download}
	client.download.Files = slices.Clone(download.Files)
	return subject, saved, client
}
