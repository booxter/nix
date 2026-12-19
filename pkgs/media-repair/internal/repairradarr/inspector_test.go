package repairradarr

import (
	"context"
	"errors"
	"slices"
	"strings"
	"testing"
	"time"

	"github.com/booxter/nix-config/media-repair/contracts"
	"github.com/booxter/nix-config/media-repair/internal/archivematerialize"
	"github.com/booxter/nix-config/media-repair/internal/casebuilder"
	"github.com/booxter/nix-config/media-repair/internal/controller"
	"github.com/booxter/nix-config/media-repair/internal/workspaces"
)

const testDownloadHash = "abcdef0123456789abcdef0123456789abcdef01"

func TestInspectCollectsOneEligibleCandidate(t *testing.T) {
	t.Parallel()

	fixture := inspectionFixture()
	inspector := newTestInspector(t, fixture.dependencies())

	assembly := requireCase(t, inspector.Inspect(context.Background(), fixture.record, nil))
	result := assembly.Request
	if !result.ObservedAt.Equal(fixture.clock.now) || result.Radarr.Movie == nil ||
		result.Radarr.Movie.Title != fixture.radarr.movie.Title || result.Radarr.Failure.Title != fixture.record.Title ||
		result.Grab == nil || result.Grab.SourceTitle != "Example.Movie.2024" || len(result.Radarr.ManualImports) != 1 ||
		len(result.Files) != 2 || result.Files[0].FileID != "file:one" ||
		result.Files[1].FileID != "file:two" || result.Files[0].Probe.Status != contracts.Ok ||
		result.Files[1].Probe.Status != contracts.Ok {
		t.Fatalf("assembled case = %#v", result)
	}
	if fixture.transmission.downloadID != strings.ToUpper(testDownloadHash) {
		t.Fatalf("Transmission download ID = %q", fixture.transmission.downloadID)
	}
	wantQuery := controller.RadarrManualImportQuery{
		MovieID: 42, DownloadID: strings.ToUpper(testDownloadHash), Folder: "/downloads/Example_Movie",
	}
	if fixture.radarr.manualImportQuery != wantQuery {
		t.Fatalf("manual-import query = %#v, want %#v", fixture.radarr.manualImportQuery, wantQuery)
	}
}

func TestInspectBuildsCaseForCompletedSABOutputTree(t *testing.T) {
	t.Parallel()

	fixture := inspectionFixture()
	const downloadID = "998d2f1f-cb49-4714-be1e-875f03e1f3c2"
	record := fixture.record
	record.DownloadID = downloadID
	record.Protocol = "usenet"
	record.DownloadClient = "SABnzbd"
	record.OutputPath = "/downloads/Robin.Hood"
	record.SizeBytes = 32_596_371_005
	fixture.radarr.history = []controller.RadarrHistoryEvent{{
		ID: 501, MovieID: 42, DownloadID: downloadID, EventType: "grabbed",
		OccurredAt:  fixture.clock.now.Add(-time.Hour),
		SourceTitle: "The.Death.Of.Robin.Hood.2026.1080p.BluRay.H264",
	}}
	fixture.radarr.imports = nil
	fixture.transmission = &fakeTransmission{
		protocol: "usenet", clientName: "SABnzbd", found: true,
		torrent: controller.Download{
			Client: controller.DownloadClientSABnzbd, SourceType: controller.DownloadSourceUsenet,
			ID: downloadID, IDComparison: controller.DownloadIDExact,
			Name:   "duplicate-the.death.of.robin.hood.2026.1080p.bluray.h264",
			Stable: true, Complete: true, OutputPath: record.OutputPath,
			TotalSizeBytes:   34_265_436_989,
			ContentOwnership: controller.DownloadContentOutputTree,
			Files:            []controller.DownloadFile{},
		},
	}
	file := inventoryFile(
		"file:one",
		"duplicate-the.death.of.robin.hood.2026.1080p.bluray.h264.mkv",
		32_596_371_005,
		10,
		0,
	)
	file.DownloadFile.HasIndex = false
	sidecar := inventoryFile("file:two", `[release] \abc123\ yEnc.txt`, 128, 11, 0)
	sidecar.DownloadFile.HasIndex = false
	fixture.files.inventory = controller.FileInventory{
		Files: []controller.InventoryFile{file, sidecar},
		Paths: []controller.FilePathMapping{
			{FileID: file.ID, AbsolutePath: record.OutputPath + "/" + file.PathComponents[0]},
			{FileID: sidecar.ID, AbsolutePath: record.OutputPath + "/" + sidecar.PathComponents[0]},
		},
	}
	fixture.probes.outcome = controller.FailedMediaProbe(
		controller.MediaProbeUnsupportedFormat,
	)

	inspector := newTestInspector(t, fixture.dependencies())
	assembly := requireCase(t, inspector.Inspect(context.Background(), record, nil))
	if assembly.Request.Download.Client != contracts.Sabnzbd ||
		assembly.Request.Download.SourceType != contracts.Usenet ||
		assembly.Request.Download.ContentOwnership != contracts.OutputTree {
		t.Fatalf("download evidence = %#v", assembly.Request.Download)
	}
	if len(assembly.Request.Files) != 2 ||
		assembly.Request.Files[0].Disposition != "probe_candidate" ||
		assembly.Request.Files[1].Disposition != "evidence_only" ||
		!slices.Equal(assembly.Request.Files[1].PathComponents, sidecar.PathComponents) ||
		assembly.Request.Files[0].DownloadMembership == nil ||
		assembly.Request.Files[0].DownloadMembership.SourceIndex != nil {
		t.Fatalf("file evidence = %#v", assembly.Request.Files)
	}
	encoded, err := contracts.EncodeCase(assembly.Request)
	if err != nil {
		t.Fatal(err)
	}
	if _, err := contracts.DecodeCase(encoded); err != nil {
		t.Fatalf("decode assembled case: %v", err)
	}
}

func TestInspectUsesMaterializedArchiveVideo(t *testing.T) {
	t.Parallel()

	fixture := inspectionFixture()
	fixture.radarr.imports = nil
	fixture.files.inventory = sourceInventory("movie.rar")
	materializedFile := controller.InventoryFile{
		ID: "artifact:movie", PathComponents: []string{"Movie", "movie.mkv"},
		Fingerprint: controller.FileFingerprint{Device: 2, Inode: 3, SizeBytes: 100, MTimeNS: 4},
		DownloadFile: &controller.DownloadFileReference{
			LengthBytes: 100, BytesCompleted: 100, Selected: true,
		},
	}
	fixture.archives = &fakeArchiveMaterializer{
		found: true,
		source: archivematerialize.Source{
			Workspace: workspaces.Snapshot{Root: "/downloads/.media-repair/workspaces/archive"},
			Inventory: controller.FileInventory{
				Files: []controller.InventoryFile{materializedFile},
				Paths: []controller.FilePathMapping{{
					FileID:       materializedFile.ID,
					AbsolutePath: "/downloads/.media-repair/workspaces/archive/Movie/movie.mkv",
				}},
			},
		},
	}
	fixture.probes.files = map[string]controller.FileFingerprint{
		"/downloads/.media-repair/workspaces/archive/Movie/movie.mkv": materializedFile.Fingerprint,
	}
	inspector := newTestInspector(t, fixture.dependencies())

	assembly := requireCase(t, inspector.Inspect(context.Background(), fixture.record, nil))
	if len(assembly.Request.Files) != 1 || assembly.Request.Files[0].FileID != string(materializedFile.ID) ||
		assembly.Request.Files[0].Probe.Status != contracts.Ok {
		t.Fatalf("archive source was not used: %#v", assembly.Request.Files)
	}
	if fixture.radarr.manualImportQuery.Folder != fixture.archives.source.Workspace.Root {
		t.Fatalf("manual import folder = %q, want %q", fixture.radarr.manualImportQuery.Folder, fixture.archives.source.Workspace.Root)
	}
}

func TestInspectRecoversMovieIDFromHistory(t *testing.T) {
	t.Parallel()

	fixture := inspectionFixture()
	fixture.record.MovieID = nil
	fixture.record.ErrorMessage = "A download client diagnostic"
	fixture.record.StatusMessages = nil
	fixture.radarr.recoveredMovieID = 42
	fixture.radarr.recoveredMovieFound = true
	inspector := newTestInspector(t, fixture.dependencies())

	assembly := requireCase(t, inspector.Inspect(context.Background(), fixture.record, nil))
	radarr := assembly.Request.Radarr
	if radarr.Movie == nil || radarr.Movie.Title != fixture.radarr.movie.Title ||
		assembly.Request.Grab == nil || len(radarr.ManualImports) != 1 {
		t.Fatalf("recovered movie-specific evidence = %#v", radarr)
	}
	if radarr.Failure.ErrorMessage != "A download client diagnostic" ||
		len(radarr.Failure.StatusMessages) != 0 {
		t.Fatalf("queue evidence = %#v", radarr.Failure)
	}
}

func TestInspectRejectsIneligibleRecord(t *testing.T) {
	t.Parallel()
	fixture := inspectionFixture()
	fixture.record.Protocol = "usenet"
	inspector := newTestInspector(t, fixture.dependencies())
	result := inspector.Inspect(context.Background(), fixture.record, nil)
	if result.Err != nil || result.Case != nil || !slices.Equal(result.Findings, []string{"unsupported_download_source"}) {
		t.Fatalf("inspection = %+v", result)
	}
}

func TestInspectRejectsUnsafeOrIncompleteCollection(t *testing.T) {
	t.Parallel()

	tests := []struct {
		name    string
		mutate  func(*inspectionTestFixture)
		finding string
		wantErr string
	}{
		{
			name: "missing torrent",
			mutate: func(fixture *inspectionTestFixture) {
				fixture.transmission.found = false
			},
			finding: "download_not_found",
		},
		{
			name: "ineligible correlation",
			mutate: func(fixture *inspectionTestFixture) {
				fixture.transmission.torrent.ID = "abcdef0123456789abcdef0123456789abcdef02"
			},
			finding: "download_id_mismatch",
		},
		{
			name: "missing candidate path",
			mutate: func(fixture *inspectionTestFixture) {
				fixture.files.inventory.Paths = fixture.files.inventory.Paths[:1]
			},
			wantErr: "has no local path",
		},
		{
			name: "probe failure",
			mutate: func(fixture *inspectionTestFixture) {
				fixture.probes.err = errors.New("worker unavailable")
			},
			wantErr: "probe candidate file",
		},
	}

	for _, test := range tests {
		t.Run(test.name, func(t *testing.T) {
			t.Parallel()
			fixture := inspectionFixture()
			test.mutate(&fixture)
			inspector := newTestInspector(t, fixture.dependencies())
			result := inspector.Inspect(context.Background(), fixture.record, nil)
			if result.Case != nil {
				t.Fatal("unexpected case")
			}
			if test.finding != "" {
				if result.Err != nil || !slices.Contains(result.Findings, test.finding) {
					t.Fatalf("inspection = %+v, want finding %q", result, test.finding)
				}
			} else if result.Err == nil || !strings.Contains(result.Err.Error(), test.wantErr) {
				t.Fatalf("error = %v, want substring %q", result.Err, test.wantErr)
			}
		})
	}
}

func TestInspectHonorsCancellationBeforeReading(t *testing.T) {
	t.Parallel()

	fixture := inspectionFixture()
	inspector := newTestInspector(t, fixture.dependencies())
	ctx, cancel := context.WithCancel(context.Background())
	cancel()
	if err := inspector.Inspect(ctx, fixture.record, nil).Err; !errors.Is(err, context.Canceled) {
		t.Fatalf("error = %v", err)
	}
}

func TestNewInspectorRejectsMissingCollectionTimeout(t *testing.T) {
	t.Parallel()

	fixture := inspectionFixture()
	dependencies := fixture.dependencies()
	dependencies.CollectionTimeout = 0
	if _, err := NewInspector(dependencies); err == nil ||
		!strings.Contains(err.Error(), "collection timeout") {
		t.Fatalf("error = %v", err)
	}
}

func TestZeroValueInspectorIsUnconfigured(t *testing.T) {
	t.Parallel()

	var inspector Inspector
	if err := inspector.Inspect(context.Background(), controller.RadarrQueueRecord{}, nil).Err; err == nil ||
		!strings.Contains(err.Error(), "inspector is not configured") {
		t.Fatalf("error = %v", err)
	}
}

func TestInspectRetainsProbeFailuresAndEvidenceOnlyFiles(t *testing.T) {
	t.Parallel()

	fixture := inspectionFixture()
	extra := inventoryFile("file:notes", "README.txt", 100, 12, 2)
	fixture.files.inventory.Files = append(fixture.files.inventory.Files, extra)
	fixture.files.inventory.Paths = append(fixture.files.inventory.Paths, controller.FilePathMapping{
		FileID: extra.ID, AbsolutePath: "/downloads/Example_Movie/README.txt",
	})
	fixture.probes.outcome = controller.FailedMediaProbe(
		controller.MediaProbeUnsupportedFormat,
	)
	inspector := newTestInspector(t, fixture.dependencies())
	assembly := requireCase(t, inspector.Inspect(context.Background(), fixture.record, nil))
	files := assembly.Request.Files
	if len(files) != 3 || files[0].Probe.Status != contracts.Failed ||
		files[1].Probe.Status != contracts.Failed || files[2].Probe.Status != contracts.NotProbed ||
		files[2].Probe.Reason == nil || string(*files[2].Probe.Reason) != "not_probe_candidate" {
		t.Fatalf("probe outcomes = %#v", files)
	}
}

func TestInspectRetainsCollectionDeadlineAsIncompleteEvidence(t *testing.T) {
	t.Parallel()

	fixture := inspectionFixture()
	fixture.probes.waitForCancellation = true
	dependencies := fixture.dependencies()
	dependencies.CollectionTimeout = 20 * time.Millisecond
	inspector := newTestInspector(t, dependencies)
	assembly := requireCase(t, inspector.Inspect(context.Background(), fixture.record, nil))
	if len(assembly.Request.Files) != 2 {
		t.Fatalf("files = %#v", assembly.Request.Files)
	}
	for _, file := range assembly.Request.Files {
		if file.Probe.Status != contracts.NotProbed || file.Probe.Reason == nil ||
			string(*file.Probe.Reason) != "collection_limit" {
			t.Fatalf("probe outcome = %#v", file.Probe)
		}
	}
}

func TestInspectStopsWhenCallerDeadlineExpires(t *testing.T) {
	t.Parallel()

	fixture := inspectionFixture()
	fixture.probes.waitForCancellation = true
	inspector := newTestInspector(t, fixture.dependencies())
	ctx, cancel := context.WithTimeout(context.Background(), 20*time.Millisecond)
	defer cancel()

	result := inspector.Inspect(ctx, fixture.record, nil)
	if result.Case != nil || !errors.Is(result.Err, context.DeadlineExceeded) {
		t.Fatalf("expected the caller's deadline to stop inspection, got %+v", result)
	}
}

func TestInspectBoundsDownloadResolution(t *testing.T) {
	t.Parallel()
	fixture := inspectionFixture()
	fixture.transmission.waitForCancellation = true
	dependencies := fixture.dependencies()
	dependencies.CollectionTimeout = 20 * time.Millisecond
	inspector := newTestInspector(t, dependencies)
	result := inspector.Inspect(t.Context(), fixture.record, nil)
	if result.Case != nil || !errors.Is(result.Err, context.DeadlineExceeded) {
		t.Fatalf("expected download resolution deadline, got %+v", result)
	}
}

func requireCase(t *testing.T, result CollectionResult) *casebuilder.Assembly {
	t.Helper()
	if result.Err != nil || result.Case == nil {
		t.Fatalf("expected a case, got findings %v and error %v", result.Findings, result.Err)
	}
	return result.Case
}

type inspectionTestFixture struct {
	record       controller.RadarrQueueRecord
	clock        *fakeClock
	radarr       *fakeRadarr
	transmission *fakeTransmission
	files        *fakeFiles
	probes       *fakeProbes
	archives     *fakeArchiveMaterializer
}

func inspectionFixture() inspectionTestFixture {
	record, torrent := eligibleDownload()
	first := inventoryFile("file:one", "CD1.mkv", 1_000, 10, 0)
	second := inventoryFile("file:two", "CD2.mkv", 2_000, 11, 1)
	return inspectionTestFixture{
		record: record,
		clock:  &fakeClock{now: time.Date(2026, time.September, 7, 18, 0, 0, 0, time.UTC)},
		radarr: &fakeRadarr{
			movie: controller.RadarrMovie{ID: 42, TMDBID: 1234, Title: "Example Movie", Year: 2024},
			history: []controller.RadarrHistoryEvent{{
				ID: 501, MovieID: 42, DownloadID: record.DownloadID,
				EventType: "grabbed", OccurredAt: time.Date(2026, time.September, 7, 17, 0, 0, 0, time.UTC),
				SourceTitle: "Example.Movie.2024",
			}},
			imports: []controller.RadarrManualImport{{Path: "/downloads/Example_Movie/CD1.mkv", SizeBytes: 1_000}},
		},
		transmission: &fakeTransmission{torrent: torrent, found: true},
		files: &fakeFiles{inventory: controller.FileInventory{
			Files: []controller.InventoryFile{first, second},
			Paths: []controller.FilePathMapping{
				{FileID: first.ID, AbsolutePath: "/downloads/Example_Movie/CD1.mkv"},
				{FileID: second.ID, AbsolutePath: "/downloads/Example_Movie/CD2.mkv"},
			},
		}},
		probes: &fakeProbes{files: map[string]controller.FileFingerprint{
			"/downloads/Example_Movie/CD1.mkv": first.Fingerprint,
			"/downloads/Example_Movie/CD2.mkv": second.Fingerprint,
		}},
	}
}

func (fixture inspectionTestFixture) dependencies() InspectorConfig {
	dependencies := InspectorConfig{
		Clock: fixture.clock, Radarr: fixture.radarr, Downloads: fixture.transmission,
		Files: fixture.files, Probes: fixture.probes, CollectionTimeout: time.Minute,
	}
	if fixture.archives != nil {
		dependencies.Archives = fixture.archives
	}
	return dependencies
}

type fakeArchiveMaterializer struct {
	source archivematerialize.Source
	found  bool
	err    error
}

func (materializer *fakeArchiveMaterializer) Materialize(
	context.Context,
	string,
	int64,
	controller.FileInventory,
) (archivematerialize.Source, bool, error) {
	return materializer.source, materializer.found, materializer.err
}

func eligibleDownload() (controller.RadarrQueueRecord, controller.Download) {
	movieID := int64(42)
	record := controller.RadarrQueueRecord{
		ID: 71, MovieID: &movieID, Title: "Example.Movie.2024", Status: "completed",
		TrackedDownloadStatus: "warning", TrackedDownloadState: "importBlocked",
		StatusMessages: []controller.RadarrStatusMessage{{
			Title: "CD1.mkv",
			Messages: []string{
				"File is suspected multi-part file, Radarr doesn't support this",
			},
		}},
		DownloadID: strings.ToUpper(testDownloadHash), Protocol: "torrent",
		DownloadClient: "Transmission",
		OutputPath:     "/downloads/Example_Movie",
	}
	torrent := controller.Download{
		Client: controller.DownloadClientTransmission, SourceType: controller.DownloadSourceTorrent,
		ID: testDownloadHash, IDComparison: controller.DownloadIDASCIIInsensitive,
		Name: "Example:Movie", Stable: true, Complete: true,
		OutputPath: "/downloads/Example_Movie", TotalSizeBytes: 3_000,
		ContentOwnership: controller.DownloadContentManifest,
		Files: []controller.DownloadFile{
			{Index: 0, HasIndex: true, Path: "/downloads/Example_Movie/CD1.mkv", LengthBytes: 1_000, BytesCompleted: 1_000, Selected: true},
			{Index: 1, HasIndex: true, Path: "/downloads/Example_Movie/CD2.mkv", LengthBytes: 2_000, BytesCompleted: 2_000, Selected: true},
		},
	}
	return record, torrent
}

func inventoryFile(
	id controller.FileID,
	name string,
	size int64,
	inode uint64,
	torrentIndex int,
) controller.InventoryFile {
	return controller.InventoryFile{
		ID: id, PathComponents: []string{name},
		Fingerprint: controller.FileFingerprint{Device: 1, Inode: inode, SizeBytes: size, MTimeNS: 100},
		DownloadFile: &controller.DownloadFileReference{
			Index: torrentIndex, HasIndex: true, LengthBytes: size, BytesCompleted: size, Selected: true,
		},
	}
}

func newTestInspector(t *testing.T, dependencies InspectorConfig) *Inspector {
	t.Helper()
	inspector, err := NewInspector(dependencies)
	if err != nil {
		t.Fatal(err)
	}
	return inspector
}

type fakeClock struct {
	now time.Time
}

func (clock *fakeClock) Now() time.Time {
	return clock.now
}

type fakeRadarr struct {
	movie               controller.RadarrMovie
	history             []controller.RadarrHistoryEvent
	imports             []controller.RadarrManualImport
	manualImportQuery   controller.RadarrManualImportQuery
	recoveredMovieID    int64
	recoveredMovieFound bool
}

func (reader *fakeRadarr) RecoverMovieID(context.Context, string) (int64, bool, error) {
	return reader.recoveredMovieID, reader.recoveredMovieFound, nil
}

func (reader *fakeRadarr) ReadMovie(context.Context, int64) (controller.RadarrMovie, error) {
	return reader.movie, nil
}

func (reader *fakeRadarr) ReadHistory(
	context.Context,
	int64,
	string,
) ([]controller.RadarrHistoryEvent, error) {
	return reader.history, nil
}

func (reader *fakeRadarr) ReadManualImports(
	_ context.Context,
	query controller.RadarrManualImportQuery,
) ([]controller.RadarrManualImport, error) {
	reader.manualImportQuery = query
	return reader.imports, nil
}

type fakeTransmission struct {
	waitForCancellation bool
	torrent             controller.Download
	found               bool
	downloadID          string
	protocol            controller.DownloadProtocol
	clientName          string
}

func (reader *fakeTransmission) Supports(
	protocol controller.DownloadProtocol,
	clientName string,
) bool {
	wantProtocol := reader.protocol
	if wantProtocol == "" {
		wantProtocol = "torrent"
	}
	wantClientName := reader.clientName
	if wantClientName == "" {
		wantClientName = "Transmission"
	}
	return protocol == wantProtocol && clientName == wantClientName
}

func (reader *fakeTransmission) Resolve(
	ctx context.Context,
	record controller.DownloadSubject,
) (controller.Download, bool, error) {
	return reader.FindDownload(ctx, record.DownloadID)
}

func (reader *fakeTransmission) FindDownload(
	ctx context.Context,
	downloadID string,
) (controller.Download, bool, error) {
	if reader.waitForCancellation {
		<-ctx.Done()
		return controller.Download{}, false, ctx.Err()
	}
	reader.downloadID = downloadID
	return reader.torrent, reader.found, nil
}

type fakeFiles struct {
	inventory controller.FileInventory
}

func (reader *fakeFiles) Inventory(
	context.Context,
	controller.DownloadCorrelation,
) (controller.FileInventory, error) {
	return reader.inventory, nil
}

func testProbeEvidence(size int64) controller.ProbeEvidence {
	kind := controller.ProbeStreamVideo
	codec := "h264"
	flag := false
	return controller.ProbeEvidence{
		Format: controller.ProbeFormat{Names: []string{"matroska"}, SizeBytes: &size},
		Streams: []controller.ProbeStream{{
			Kind: &kind, CodecName: &codec,
			TimeBase: &controller.Rational{Numerator: 1, Denominator: 1000},
			Disposition: &controller.ProbeDisposition{
				Default: &flag, Forced: &flag, HearingImpaired: &flag, VisualImpaired: &flag,
			},
		}},
	}
}

type fakeProbes struct {
	outcome             controller.MediaProbeOutcome
	err                 error
	waitForCancellation bool
	files               map[string]controller.FileFingerprint
}

func (reader *fakeProbes) Probe(
	ctx context.Context,
	target controller.MediaProbeTarget,
) (controller.MediaProbeOutcome, error) {
	if reader.waitForCancellation {
		<-ctx.Done()
		return controller.MediaProbeOutcome{}, ctx.Err()
	}
	if reader.err != nil {
		return controller.MediaProbeOutcome{}, reader.err
	}
	if reader.outcome.Status != "" {
		return reader.outcome, nil
	}
	fingerprint, found := reader.files[target.AbsolutePath]
	if !found || fingerprint != target.Fingerprint {
		return controller.MediaProbeOutcome{}, errors.New("probe target does not match a fixture file")
	}
	return controller.SuccessfulMediaProbe(testProbeEvidence(target.Fingerprint.SizeBytes)), nil
}
