package lidarrrepair

import (
	"strings"
	"testing"
	"time"

	"github.com/booxter/nix-config/media-repair/internal/lidarr"
	"github.com/booxter/nix-config/media-repair/lidarrcontracts"
	"golift.io/starr"
)

func TestPartialImportExcludesRegeneratedCueTrack(t *testing.T) {
	record, fresh := testPlannedImport(t, false)
	record.Bindings[0].CueSegment = "cue:image:1000000:-1"
	fresh.Case.Tracks[0].HasFile = true
	if ready, err := record.ConfirmTracks(record.Decision, fresh.Case.Tracks); err != nil || !ready {
		t.Fatalf("confirm import: ready=%t, err=%v", ready, err)
	}

	fresh.Case.Artifacts[0].Fingerprint = "sha256:" + strings.Repeat("b", 64)
	var err error
	fresh.Case.CaseID, err = lidarrcontracts.CalculateCaseID(fresh.Case)
	if err != nil {
		t.Fatal(err)
	}
	record.Case, err = lidarrcontracts.EncodeCase(fresh.Case)
	if err != nil {
		t.Fatal(err)
	}
	if remaining, err := record.PlanningCase(); err != nil || len(remaining.Artifacts) != 0 {
		t.Fatalf("offered regenerated recording: %+v, %v", remaining.Artifacts, err)
	}
	record.Bindings[0].CueSegment = "cue:replacement:1000000:-1"
	if remaining, err := record.PlanningCase(); err != nil || len(remaining.Artifacts) != 1 {
		t.Fatalf("excluded replacement recording: %+v, %v", remaining.Artifacts, err)
	}
}

func TestPartialImportOffersOnlyUnusedAudio(t *testing.T) {
	planned, fresh := testPlannedImport(t, false)
	if ready, err := planned.ConfirmTracks(planned.Decision, fresh.Case.Tracks); err != nil || ready {
		t.Fatalf("reopened before the catalog reflected the import: ready=%t, err=%v", ready, err)
	}

	c := &fresh.Case
	c.Tracks[0].HasFile = true
	c.Tracks = append(c.Tracks, lidarrcontracts.Track{
		TrackID: 12, ReleaseID: 7, Number: "3", AbsoluteNumber: 3,
		MediumNumber: 1, Title: "Remaining", DurationMS: 9000,
	})
	c.Releases[0].TrackCount = 2
	if ready, err := planned.ConfirmTracks(planned.Decision, c.Tracks); err != nil || !ready {
		t.Fatalf("confirmed tracks: ready=%t, err=%v", ready, err)
	}

	// The original audio is now second in the refreshed inventory.
	next := c.Artifacts[0]
	next.Fingerprint = "sha256:" + strings.Repeat("b", 64)
	next.RelativePath = "01.flac"
	c.Artifacts[0].ArtifactID = "artifact:two"
	c.Artifacts = append([]lidarrcontracts.Artifact{next}, c.Artifacts...)
	c.Assessments = append(c.Assessments, c.Assessments[0])
	c.Assessments[1].ArtifactID = "artifact:two"
	c.Capabilities[0].TrackIDs = []int64{12}
	c.Capabilities[0].ArtifactIDs = []string{"artifact:one", "artifact:two"}
	fresh.Bindings = append(fresh.Bindings, fresh.Bindings[0])
	fresh.Bindings[1].ArtifactID = "artifact:two"
	fresh.Bindings[0].Path = "/downloads/staged/01.flac"
	planned.Bindings = fresh.Bindings

	var err error
	c.CaseID, err = lidarrcontracts.CalculateCaseID(*c)
	if err != nil {
		t.Fatal(err)
	}
	planned.Case, err = lidarrcontracts.EncodeCase(*c)
	if err != nil {
		t.Fatal(err)
	}
	remaining, err := planned.PlanningCase()
	if err != nil {
		t.Fatal(err)
	}
	if len(remaining.Artifacts) != 1 || remaining.Artifacts[0].RelativePath != "01.flac" ||
		len(remaining.Assessments) != 1 || len(remaining.Capabilities[0].ArtifactIDs) != 1 {
		t.Fatalf("unexpected remaining evidence: %+v", remaining)
	}

	decision, err := lidarrcontracts.DecodeDecision(planned.Decision)
	if err != nil {
		t.Fatal(err)
	}
	decision.ImportMissingTracks.CaseID = remaining.CaseID
	decision.ImportMissingTracks.Mappings[0].TrackID = 12
	planned.Decision, err = lidarrcontracts.EncodeDecision(decision)
	if err != nil {
		t.Fatal(err)
	}
	authorized, ok, err := AuthorizeImport(planned, fresh)
	if err != nil || !ok || len(authorized.Tracks) != 1 || authorized.Tracks[0].Path != fresh.Bindings[0].Path {
		t.Fatalf("remaining import: %+v, %v", authorized, err)
	}
	decision.ImportMissingTracks.Mappings[0].ArtifactID = "artifact:two"
	if err := ValidateDecision(remaining, decision); err == nil {
		t.Fatal("allowed an imported recording to fill a second track")
	}
}

func TestAuthorizeImportControlsReleaseSwitchingFromCurrentLibrary(t *testing.T) {
	t.Parallel()
	for _, albumHasFiles := range []bool{false, true} {
		albumHasFiles := albumHasFiles
		t.Run(map[bool]string{false: "empty album", true: "partial album"}[albumHasFiles], func(t *testing.T) {
			t.Parallel()
			planned, current := testPlannedImport(t, albumHasFiles)
			authorized, found, err := AuthorizeImport(planned, current)
			if err != nil || !found {
				t.Fatalf("found = %v, error = %v", found, err)
			}
			if len(authorized.Tracks) != 1 || authorized.Tracks[0].TrackID != 11 ||
				authorized.Tracks[0].DisableReleaseSwitching != albumHasFiles {
				t.Fatalf("authorization = %#v", authorized)
			}
		})
	}
}

func TestAuthorizeImportRejectsChangedBinding(t *testing.T) {
	t.Parallel()
	planned, current := testPlannedImport(t, false)
	current.Bindings[0].Path = "/downloads/staged/replaced.flac"
	if _, _, err := AuthorizeImport(planned, current); err == nil {
		t.Fatal("changed current binding was accepted")
	}
}

func TestAuthorizeImportRevalidatesRecoveredWorkspaceAgainstCurrentCapabilities(t *testing.T) {
	t.Parallel()
	planned, current := testPlannedImport(t, false)
	plannedCase, err := lidarrcontracts.DecodeCase(planned.Case)
	if err != nil {
		t.Fatal(err)
	}
	current.Recovered = true
	current.Case.CaseID = "sha256:bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb"

	authorized, found, err := AuthorizeImport(planned, current)
	if err != nil || !found || authorized.CaseID != plannedCase.CaseID {
		t.Fatalf("authorization = %#v, found = %v, error = %v", authorized, found, err)
	}
	current.Case.Capabilities = nil
	if _, _, err := AuthorizeImport(planned, current); err == nil {
		t.Fatal("recovered workspace without a current capability was accepted")
	}
}

func testPlannedImport(t *testing.T, albumHasFiles bool) (Record, Evidence) {
	t.Helper()
	tracks := []lidarrcontracts.Track{{
		TrackID: 11, ReleaseID: 7, Number: "2", AbsoluteNumber: 2,
		MediumNumber: 1, Title: "Missing", DurationMS: 1000,
	}}
	trackCount := 1
	if albumHasFiles {
		tracks = append([]lidarrcontracts.Track{{
			TrackID: 10, ReleaseID: 7, Number: "1", AbsoluteNumber: 1,
			MediumNumber: 1, Title: "Existing", DurationMS: 1000, HasFile: true,
		}}, tracks...)
		trackCount = 2
	}
	repairCase := lidarrcontracts.Case{
		SchemaVersion: lidarrcontracts.SchemaVersion,
		ObservedAt:    time.Date(2026, 9, 22, 12, 0, 0, 0, time.UTC),
		Queue: lidarrcontracts.Queue{
			QueueID: 1, Title: "Artist - Album", DownloadRef: "download:opaque", Messages: []string{},
		},
		Album: lidarrcontracts.Album{
			AlbumID: 3, ArtistID: 2, Artist: "Artist", Title: "Album", Monitored: true,
		},
		Releases: []lidarrcontracts.Release{{
			ReleaseID: 7, ForeignReleaseID: "release", Title: "Album", Format: "Vinyl",
			Countries: []string{"DE"}, Labels: []string{"Label"}, TrackCount: trackCount,
			MediumCount: 1, Monitored: true,
		}},
		Tracks: tracks,
		Artifacts: []lidarrcontracts.Artifact{{
			ArtifactID: "artifact:one", RelativePath: "02.flac",
			Fingerprint: "sha256:aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
			SizeBytes:   100, DurationMS: pointer(int64(1000)), Formats: []string{"flac"},
			Tags: []lidarrcontracts.Tag{}, Streams: []lidarrcontracts.Stream{},
		}},
		Assessments: []lidarrcontracts.Assessment{{
			ArtifactID: "artifact:one", TrackIDs: []int64{}, TagTrackNumbers: []int{},
			Rejections: []string{},
		}},
		Capabilities: []lidarrcontracts.Capability{{
			Action:       string(lidarrcontracts.ActionImportMissingTracks),
			CapabilityID: "capability:import_missing_tracks:7", AlbumID: 3,
			ArtifactIDs: []string{"artifact:one"}, ReleaseID: 7, TrackIDs: []int64{11},
		}},
	}
	caseID, err := lidarrcontracts.CalculateCaseID(repairCase)
	if err != nil {
		t.Fatal(err)
	}
	repairCase.CaseID = caseID
	decision := lidarrcontracts.Decision{
		Kind: lidarrcontracts.ActionImportMissingTracks,
		ImportMissingTracks: &lidarrcontracts.ImportMissingTracksDecision{
			SchemaVersion: lidarrcontracts.SchemaVersion, CaseID: caseID,
			Action:       string(lidarrcontracts.ActionImportMissingTracks),
			CapabilityID: "capability:import_missing_tracks:7", AlbumID: 3, ReleaseID: 7,
			Mappings:     []lidarrcontracts.TrackMapping{{ArtifactID: "artifact:one", TrackID: 11}},
			EvidenceRefs: []string{"artifact:one"}, Explanation: "The tags and order match.",
		},
	}
	caseData, err := lidarrcontracts.EncodeCase(repairCase)
	if err != nil {
		t.Fatal(err)
	}
	decisionData, err := lidarrcontracts.EncodeDecision(decision)
	if err != nil {
		t.Fatal(err)
	}
	quality := &starr.Quality{Quality: &starr.BaseQuality{ID: 6, Name: "FLAC"}}
	bindings := []ImportBinding{{
		ArtifactID: "artifact:one", Path: "/downloads/staged/02.flac",
		Quality: quality, DownloadID: "download",
	}}
	record := Record{
		QueueID: 1, SourceKind: SourceArchiveAudio,
		SourcePath:        "/downloads/album.tar",
		SourceFingerprint: "sha256:aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
		WorkspaceRoot:     "/downloads/staged",
		Case:              caseData, Decision: decisionData, Bindings: bindings,
	}
	evidence := Evidence{
		Queue: lidarr.QueueRecord{
			ID: 1, DownloadID: "download", AlbumID: pointer(int64(3)), ArtistID: pointer(int64(2)),
		},
		SourceKind: SourceArchiveAudio, SourcePath: "/downloads/album.tar",
		SourceFingerprint: "sha256:aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
		WorkspaceRoot:     "/downloads/staged", Case: repairCase,
		Bindings: append([]ImportBinding(nil), bindings...),
	}
	return record, evidence
}
