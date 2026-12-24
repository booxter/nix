package lidarrrepair

import (
	"context"
	"crypto/sha256"
	"errors"
	"fmt"
	"os"
	"path/filepath"
	"slices"
	"testing"
	"time"

	"github.com/booxter/nix-config/media-repair/internal/controller"
	"github.com/booxter/nix-config/media-repair/internal/filesystem"
	"github.com/booxter/nix-config/media-repair/internal/lidarr"
	"github.com/booxter/nix-config/media-repair/internal/servarr"
	"github.com/booxter/nix-config/media-repair/internal/workerclient"
	"github.com/booxter/nix-config/media-repair/lidarrcontracts"
	workercontracts "github.com/booxter/nix-config/media-repair/worker/contracts"
	"github.com/booxter/nix-config/media-repair/worker/materialize"
	"golift.io/starr"
)

func (fake *fakeLidarr) ReadTrackFiles(context.Context, int64) (map[int64]servarr.LibraryFile, error) {
	return nil, nil
}

func (fake *fakeLidarr) ReadProfile(context.Context, int64) (servarr.Profile, error) {
	return servarr.Profile{}, nil
}

type fakeLidarr struct {
	grab              *servarr.HistoryRecord
	imports           []lidarr.ManualImport
	tracksErr         error
	importsErr        error
	trackInLibrary    bool
	recoveredIdentity lidarr.AlbumIdentity
	recoveredFound    bool
	waitForIdentity   bool
	waitForAlbum      bool
	catalogStarted    chan<- struct{}
	catalogRelease    <-chan struct{}
}

func (fake *fakeLidarr) ReadQueue(context.Context) ([]lidarr.QueueRecord, error) {
	return nil, nil
}

func (fake *fakeLidarr) RecoverAlbumIdentity(
	ctx context.Context,
	_ string,
) (lidarr.AlbumIdentity, bool, error) {
	if fake.waitForIdentity {
		<-ctx.Done()
		return lidarr.AlbumIdentity{}, false, ctx.Err()
	}
	return fake.recoveredIdentity, fake.recoveredFound, nil
}

func (fake *fakeLidarr) ReadGrab(context.Context, lidarr.AlbumIdentity, string) (*servarr.HistoryRecord, error) {
	return fake.grab, nil
}

func (fake *fakeLidarr) ReadAlbum(ctx context.Context, _ int64) (lidarr.Album, error) {
	if fake.catalogStarted != nil {
		fake.catalogStarted <- struct{}{}
		<-fake.catalogRelease
	}
	if fake.waitForAlbum {
		<-ctx.Done()
		return lidarr.Album{}, ctx.Err()
	}
	return lidarr.Album{
		ID: 3, ArtistID: 2, ArtistName: "Artist", Title: "Album", Monitored: true,
		Releases: []lidarr.Release{{
			ID: 4, ForeignReleaseID: "release", Title: "Album", Format: "Album", TrackCount: 1,
			MediumCount: 1, Monitored: true,
		}},
	}, nil
}

func (fake *fakeLidarr) ReadReleaseTracks(
	_ context.Context,
	albumID int64,
	releaseID int64,
) ([]lidarr.Track, error) {
	if fake.tracksErr != nil {
		return nil, fake.tracksErr
	}
	if albumID != 3 || releaseID != 4 {
		return nil, nil
	}
	return []lidarr.Track{{
		ID: 5, AlbumID: 3, ReleaseID: 4, ArtistID: 2, AbsoluteTrackNumber: 1,
		TrackNumber: "1", MediumNumber: 1, Title: "Track", DurationMS: 1000,
		HasFile: fake.trackInLibrary,
	}}, nil
}

func (fake *fakeLidarr) ReadManualImports(
	_ context.Context,
	query lidarr.ManualImportQuery,
) ([]lidarr.ManualImport, error) {
	if fake.importsErr != nil {
		return nil, fake.importsErr
	}
	var matches []lidarr.ManualImport
	for _, item := range fake.imports {
		if filepath.Dir(item.Path) == query.Folder && item.ArtistID == query.ArtistID {
			matches = append(matches, item)
		}
	}
	return matches, nil
}

type fakeWorker struct {
	root           string
	directoryAudio bool
	archiveError   error
}

func (fake *fakeWorker) MaterializeArchives(
	_ context.Context,
	_ []workerclient.ArchiveInput,
	_ string,
) (materialize.Success, error) {
	if fake.archiveError != nil {
		return materialize.Success{}, fake.archiveError
	}
	result := testMaterialization(materialize.OperationMaterializeArchives,
		"sha256:bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb")
	for index := range result.Artifacts {
		artifact := &result.Artifacts[index]
		artifact.Evidence = nil
		path, err := fake.ResolvePublishedPath(result.RootID, artifact.PathComponents)
		if err != nil {
			return materialize.Success{}, err
		}
		if err := os.MkdirAll(filepath.Dir(path), 0o750); err != nil {
			return materialize.Success{}, err
		}
		if err := os.WriteFile(path, []byte(testAudio), 0o640); err != nil {
			return materialize.Success{}, err
		}
	}
	return result, nil
}

const testAudio = "recorded audio"

func testMaterialization(operation, sourceFingerprint string) materialize.Success {
	duration := int64(1000)
	kind := workercontracts.FluffyAudio
	codec := "flac"
	return materialize.Success{
		SchemaVersion: materialize.SchemaVersion, RequestID: "request:test",
		Operation: operation, RootID: "usenet",
		SourceFingerprint:   sourceFingerprint,
		WorkspaceComponents: []string{".media-repair", "workspaces", "workspace:test"},
		Artifacts: []materialize.Artifact{{
			ArtifactID: "artifact:one",
			PathComponents: []string{
				".media-repair", "workspaces", "workspace:test", "01.flac",
			},
			RelativePath: "01.flac", SizeBytes: int64(len(testAudio)),
			Fingerprint: fmt.Sprintf("sha256:%x", sha256.Sum256([]byte(testAudio))),
			Evidence: &workercontracts.Evidence{
				Format: workercontracts.Format{
					Names: []string{"flac"}, DurationMS: &duration, SizeBytes: pointer(int64(len(testAudio))),
				},
				Streams: []workercontracts.StreamElement{{
					Index: 0, Kind: &kind, CodecName: &codec, DurationMS: &duration,
				}},
				Programs: []workercontracts.ProgramElement{},
				Chapters: []workercontracts.ChapterElement{},
			},
		}},
	}
}

func (fake *fakeWorker) MaterializeDirectoryAudio(
	context.Context,
	string,
	string,
	[]string,
) (materialize.Success, error) {
	if fake.directoryAudio {
		return testMaterialization(
			materialize.OperationMaterializeDirectory,
			"sha256:bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb",
		), nil
	}
	return materialize.Success{}, &materialize.Rejection{Reason: materialize.FailureNoSupportedAudio}
}

func (fake *fakeWorker) ResolvePublishedPath(_ string, components []string) (string, error) {
	return filepath.Join(append([]string{fake.root}, components...)...), nil
}

func TestEvidenceCollectorMaterializesSourcesAndRefreshesEvidence(t *testing.T) {
	t.Parallel()
	for _, test := range []struct {
		name       string
		filename   string
		sourceKind SourceKind
	}{
		{name: "tar", filename: "album.tar", sourceKind: SourceArchiveAudio},
		{name: "rar", filename: "album.rar", sourceKind: SourceArchiveAudio},
		{name: "iso", filename: "album.iso", sourceKind: SourceArchiveAudio},
		{name: "directory", filename: "01.flac", sourceKind: SourceDirectoryAudio},
	} {
		t.Run(test.name, func(t *testing.T) {
			download := t.TempDir()
			if err := os.WriteFile(filepath.Join(download, test.filename), []byte("audio"), 0o600); err != nil {
				t.Fatal(err)
			}
			queue := evidenceQueue(download)
			root := t.TempDir()
			client := evidenceClient(root)
			client.grab = &servarr.HistoryRecord{
				ID: 91, SourceTitle: "Artist - Album [CD]",
				Quality: &starr.Quality{Quality: &starr.BaseQuality{Name: "FLAC"}},
			}
			collector := newTestCollector(client, &fakeWorker{root: root, directoryAudio: true}, time.Minute)
			collector.now = func() time.Time { return time.Date(2026, 9, 21, 12, 0, 0, 0, time.UTC) }

			first := requireAlbumEvidence(t, collector.Inspect(context.Background(), queue, nil))
			grab := first.Case.Grab
			if grab == nil || grab.SourceTitle != client.grab.SourceTitle || grab.Quality == nil || *grab.Quality != "FLAC" {
				t.Fatalf("missing release evidence: %+v", grab)
			}
			if first.SourceKind != test.sourceKind || first.Case.Queue.QueueID != queue.ID ||
				len(first.Bindings) != 1 || first.Bindings[0].DownloadID != queue.DownloadID {
				t.Fatalf("incomplete evidence: %#v", first)
			}

			tracks := first.Case.Tracks
			if len(tracks) != 1 || tracks[0].TrackID != 5 || tracks[0].ReleaseID != 4 {
				t.Fatalf("unexpected album tracks: %+v", tracks)
			}
			files := first.Case.Artifacts
			if len(files) != 1 || files[0].RelativePath != "01.flac" {
				t.Fatalf("unexpected audio files: %+v", files)
			}
			options := first.Case.Capabilities
			if len(options) != 1 {
				t.Fatalf("expected one import option, got %+v", options)
			}
			option := options[0]
			if option.Action != string(lidarrcontracts.ActionImportMissingTracks) || option.AlbumID != 3 ||
				option.ReleaseID != 4 || !slices.Equal(option.TrackIDs, []int64{5}) ||
				!slices.Equal(option.ArtifactIDs, []string{files[0].ArtifactID}) {
				t.Fatalf("unexpected import option: %+v", option)
			}

			client.grab.ID++
			repeated := requireAlbumEvidence(t, collector.Inspect(t.Context(), queue, nil))
			if repeated.Case.CaseID != first.Case.CaseID {
				t.Fatal("identical album grab changed the case identity")
			}

			queue.ErrorMessage = "New planning evidence"
			second := requireAlbumEvidence(t, collector.Inspect(context.Background(), queue, nil))
			if first.Case.CaseID == second.Case.CaseID {
				t.Fatal("changed queue evidence retained the old case identity")
			}
		})
	}
}

func TestAlbumInspectionStopsWhenLidarrCannotSupplyFacts(t *testing.T) {
	t.Parallel()
	unavailable := errors.New("Lidarr unavailable")
	for _, test := range []struct {
		name   string
		client fakeLidarr
	}{
		{"release tracks", fakeLidarr{tracksErr: unavailable}},
		{"manual imports", fakeLidarr{importsErr: unavailable}},
	} {
		t.Run(test.name, func(t *testing.T) {
			collector := newTestCollector(&test.client, &fakeWorker{root: "/downloads", directoryAudio: true}, time.Minute)
			result := collector.Inspect(t.Context(), evidenceQueue(t.TempDir()), nil)
			if result.Case != nil || !errors.Is(result.Err, unavailable) {
				t.Fatalf("expected inspection to stop with the Lidarr error, got %+v", result)
			}
		})
	}
}

func TestEvidenceCollectorRecoversAlbumIdentity(t *testing.T) {
	t.Parallel()
	queue := evidenceQueue(t.TempDir())
	queue.AlbumID = nil
	queue.ArtistID = nil
	client := evidenceClient("/downloads")
	client.recoveredIdentity = lidarr.AlbumIdentity{AlbumID: 3, ArtistID: 2}
	client.recoveredFound = true
	collector := newTestCollector(client, &fakeWorker{root: "/downloads", directoryAudio: true}, time.Minute)

	evidence := requireAlbumEvidence(t, collector.Inspect(context.Background(), queue, nil))
	if evidence.Queue.AlbumID == nil || *evidence.Queue.AlbumID != 3 ||
		evidence.Queue.ArtistID == nil || *evidence.Queue.ArtistID != 2 ||
		evidence.SourceKind != SourceDirectoryAudio {
		t.Fatalf("recovered evidence = %#v", evidence)
	}
}

func TestAlbumInspectionLeavesActiveAndFinishedImportsToLidarr(t *testing.T) {
	queue := evidenceQueue(t.TempDir())
	collector := newTestCollector(evidenceClient("/downloads"), &fakeWorker{root: "/downloads", directoryAudio: true}, time.Minute)
	for _, state := range []string{"importing", "imported"} {
		queue.TrackedDownloadState = state
		result := collector.Inspect(t.Context(), queue, nil)
		if result.Err != nil || result.Case != nil || !slices.Contains(result.Findings, "unsupported_queue_state") {
			t.Fatalf("queue state %s: %+v", state, result)
		}
	}
}

func TestEvidenceCollectorRejectsUnsupportedArchive(t *testing.T) {
	t.Parallel()
	download := t.TempDir()
	if err := os.WriteFile(filepath.Join(download, "album.rar"), []byte("not rar"), 0o600); err != nil {
		t.Fatal(err)
	}
	collector := newTestCollector(evidenceClient("/downloads"), &fakeWorker{
		archiveError: &materialize.Rejection{Reason: materialize.FailureInvalidArchive},
	}, time.Minute)
	result := collector.Inspect(context.Background(), evidenceQueue(download), nil)
	if !materialize.IsUnsupportedSource(result.Err) {
		t.Fatalf("unsupported archive error = %v", result.Err)
	}
}

func TestEvidenceCollectorPreparesMultipleArchives(t *testing.T) {
	t.Parallel()
	directory := t.TempDir()
	for _, name := range []string{"one.tar", "two.TAR"} {
		if err := os.WriteFile(filepath.Join(directory, name), []byte("tar"), 0o600); err != nil {
			t.Fatal(err)
		}
	}
	root := t.TempDir()
	collector := newTestCollector(evidenceClient(root), &fakeWorker{root: root, directoryAudio: true}, time.Minute)
	evidence := requireAlbumEvidence(t, collector.Inspect(t.Context(), evidenceQueue(directory), nil))
	if evidence.SourceKind != SourceArchiveAudio {
		t.Fatalf("multiple archives were not prepared as audio: %+v", evidence)
	}
}

func requireAlbumEvidence(t *testing.T, result CollectionResult) *Evidence {
	t.Helper()
	if result.Case == nil {
		t.Fatalf("expected album evidence, got findings %v and error %v", result.Findings, result.Err)
	}
	return result.Case
}

func TestAlbumInspectionCanCancelWhileAnotherInspectionUsesWorkspace(t *testing.T) {
	started, release := make(chan struct{}, 1), make(chan struct{})
	client := evidenceClient("/downloads")
	client.catalogStarted, client.catalogRelease = started, release
	collector := newTestCollector(client, &fakeWorker{root: "/downloads", directoryAudio: true}, time.Minute)
	queue := evidenceQueue(t.TempDir())
	first := make(chan CollectionResult, 1)
	go func() { first <- collector.Inspect(t.Context(), queue, nil) }()
	t.Cleanup(func() {
		close(release)
		<-first
	})
	select {
	case <-started:
	case <-time.After(time.Second):
		t.Fatal("first inspection did not reach the catalog")
	}

	ctx, cancel := context.WithTimeout(t.Context(), 20*time.Millisecond)
	defer cancel()
	second := make(chan CollectionResult, 1)
	go func() { second <- collector.Inspect(ctx, queue, nil) }()
	select {
	case result := <-second:
		if result.Case != nil || !errors.Is(result.Err, context.DeadlineExceeded) {
			t.Fatalf("expected waiting inspection to expire, got %+v", result)
		}
	case <-time.After(time.Second):
		t.Fatal("waiting inspection ignored cancellation")
	}
}

func TestAlbumInspectionHonorsCollectionAndCallerDeadlines(t *testing.T) {
	for _, stage := range []string{"identity", "catalog"} {
		for _, callerDeadline := range []bool{false, true} {
			t.Run(fmt.Sprintf("%s/caller=%t", stage, callerDeadline), func(t *testing.T) {
				t.Parallel()
				queue := evidenceQueue(t.TempDir())
				client := evidenceClient("/downloads")
				if stage == "identity" {
					queue.AlbumID = nil
					client.waitForIdentity = true
				} else {
					client.waitForAlbum = true
				}
				limit := 20 * time.Millisecond
				ctx := t.Context()
				if callerDeadline {
					var cancel context.CancelFunc
					ctx, cancel = context.WithTimeout(ctx, limit)
					defer cancel()
					limit = time.Minute
				}
				collector := newTestCollector(client, &fakeWorker{root: "/downloads", directoryAudio: true}, limit)
				result := collector.Inspect(ctx, queue, nil)
				if result.Case != nil || !errors.Is(result.Err, context.DeadlineExceeded) {
					t.Fatalf("expected inspection deadline, got %+v", result)
				}
			})
		}
	}
}

func TestAlbumWithBytesRemainingWaitsForDownload(t *testing.T) {
	queue := evidenceQueue(t.TempDir())
	queue.SizeRemainingBytes = 1
	collector := newTestCollector(&fakeLidarr{}, &fakeWorker{}, time.Minute)
	result := collector.Inspect(t.Context(), queue, nil)
	if result.Err != nil || result.Case != nil || !slices.Contains(result.Findings, "incomplete_download") {
		t.Fatalf("expected an incomplete download, got %+v", result)
	}
}

func evidenceQueue(download string) lidarr.QueueRecord {
	albumID, artistID := int64(3), int64(2)
	return lidarr.QueueRecord{
		ID: 9, AlbumID: &albumID, ArtistID: &artistID, Title: "Artist - Album",
		Status: "completed", TrackedDownloadStatus: "warning",
		DownloadID: "download", OutputPath: download,
		Protocol: "usenet", DownloadClient: "SABnzbd",
	}
}

func evidenceClient(root string) *fakeLidarr {
	return &fakeLidarr{imports: []lidarr.ManualImport{{
		Path: filepath.Join(root, ".media-repair/workspaces/workspace:test/01.flac"),
		Name: "01.flac", SizeBytes: int64(len(testAudio)), ArtistID: 2, AlbumID: 3,
		AlbumReleaseID: 4, TrackIDs: []int64{5},
		AudioTags: &lidarr.AudioTags{
			Title: "Track", Artist: "Artist", Album: "Album", TrackNumbers: []int{1},
		},
	}}}
}

func TestAlbumInspectionChecksDownloadClientBeforePreparingFiles(t *testing.T) {
	for _, mismatch := range []string{"identity", "root", "incomplete", "unstable"} {
		t.Run(mismatch, func(t *testing.T) {
			queue := evidenceQueue(t.TempDir())
			download := controller.Download{
				ID: queue.DownloadID, IDComparison: controller.DownloadIDExact,
				OutputPath: queue.OutputPath, Complete: true, Stable: true,
				ContentOwnership: controller.DownloadContentOutputTree,
			}
			var finding string
			switch mismatch {
			case "identity":
				download.ID = "another-download"
				finding = "download_id_mismatch"
			case "root":
				download.OutputPath = t.TempDir()
				finding = "download_root_mismatch"
			case "incomplete":
				download.Complete = false
				finding = "incomplete_download"
			case "unstable":
				download.Stable = false
				finding = "unstable_download"
			}
			collector := NewEvidenceCollector(evidenceClient("/downloads"), &fakeWorker{},
				&fakeDownloadSource{download: &download}, filesystem.New(), time.Minute)
			result := collector.Inspect(t.Context(), queue, nil)
			if result.Case != nil || result.Err != nil || !slices.Contains(result.Findings, finding) {
				t.Fatalf("download client mismatch was ignored: %+v", result)
			}
		})
	}
}

func newTestCollector(client Lidarr, worker Worker, limit time.Duration) *EvidenceCollector {
	return NewEvidenceCollector(client, worker, &fakeDownloadSource{}, filesystem.New(), limit)
}

type fakeDownloadSource struct {
	download *controller.Download
	missing  bool
	err      error
}

func (source *fakeDownloadSource) Supports(protocol controller.DownloadProtocol, client string) bool {
	return protocol == "usenet" && client == "SABnzbd" || protocol == "torrent" && client == "Transmission"
}

func (source *fakeDownloadSource) Resolve(_ context.Context, subject controller.DownloadSubject) (controller.Download, bool, error) {
	if source.err != nil || source.missing {
		return controller.Download{}, false, source.err
	}
	if source.download != nil {
		return *source.download, true, nil
	}
	return controller.Download{
		ID: subject.DownloadID, IDComparison: controller.DownloadIDExact,
		Stable: true, Complete: true, OutputPath: subject.OutputPath,
		ContentOwnership: controller.DownloadContentOutputTree,
	}, true, nil
}
