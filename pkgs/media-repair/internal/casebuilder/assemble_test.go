package casebuilder

import (
	"bytes"
	"encoding/json"
	"errors"
	"fmt"
	"path/filepath"
	"reflect"
	"strconv"
	"strings"
	"testing"
	"time"

	"github.com/booxter/nix-config/media-repair/contracts"
	"github.com/booxter/nix-config/media-repair/internal/controller"
	"github.com/booxter/nix-config/media-repair/internal/repairartifact"
)

const (
	testDownloadHash = "abcdef0123456789abcdef0123456789abcdef01"
	testFileOneID    = controller.FileID("file:1111111111111111111111111111111111111111111111111111111111111111")
	testFileTwoID    = controller.FileID("file:2222222222222222222222222222222222222222222222222222222222222222")
	testFileThreeID  = controller.FileID("file:3333333333333333333333333333333333333333333333333333333333333333")
)

func TestSavedPlanAfterRadarrBlocksImport(t *testing.T) {
	assemble := func(observation Observation) Assembly {
		t.Helper()
		result, err := Assemble(observation)
		if err != nil {
			t.Fatal(err)
		}
		return result
	}
	pending := testObservation()
	pending.Queue.TrackedDownloadState = "importPending"
	planned := assemble(pending)
	blocked := assemble(testObservation())
	current, ok := blocked.ForSavedPlan(planned)
	if !ok || current.Request.CaseID != planned.Request.CaseID || current.LocalSnapshot.CaseID != planned.Request.CaseID ||
		current.LocalSnapshot.Observation.Queue.TrackedDownloadState != "importBlocked" {
		t.Fatal("expected the saved plan to remain usable with the live blocked queue record")
	}
	if _, ok := planned.ForSavedPlan(blocked); ok {
		t.Fatal("accepted the reverse queue transition")
	}

	replaced := testObservation()
	replaced.Inventory.Files[0].Fingerprint.Inode++
	if _, ok := assemble(replaced).ForSavedPlan(planned); ok {
		t.Fatal("accepted a replacement file")
	}
	otherMovie := testObservation()
	otherMovie.Movie.TMDBID++
	if _, ok := assemble(otherMovie).ForSavedPlan(planned); ok {
		t.Fatal("accepted a different movie")
	}
}

func TestSavedPlanSurvivesRegrabButChecksImportMetadata(t *testing.T) {
	observation := testObservation()
	planned, err := Assemble(observation)
	if err != nil {
		t.Fatal(err)
	}
	repeated := observation.History[0]
	repeated.ID++
	repeated.OccurredAt = repeated.OccurredAt.Add(time.Hour)
	observation.History = append(observation.History, repeated)
	fresh, err := Assemble(observation)
	if err != nil {
		t.Fatal(err)
	}
	current, ok := fresh.ForSavedPlan(planned)
	if !ok || len(current.LocalSnapshot.Observation.History) != 2 {
		t.Fatal("identical grab invalidated the plan or lost fresh history")
	}

	quality := *repeated.Quality
	quality.Revision = &controller.RadarrQualityRevision{Version: 3}
	observation.History[1].Quality = &quality
	changed, err := Assemble(observation)
	if err != nil {
		t.Fatal(err)
	}
	if _, ok := changed.ForSavedPlan(planned); ok {
		t.Fatal("accepted a different import quality revision")
	}
}

func TestRepeatedGrabsSupplyOnlyLatestReleaseToPlanner(t *testing.T) {
	observation := testObservation()
	event := observation.History[0]
	for i := range 60 {
		event.ID++
		event.OccurredAt = event.OccurredAt.Add(time.Minute)
		event.EventType = "downloadIgnored"
		event.SourceTitle = "movie.mkv"
		if i%2 == 1 {
			event.EventType = "grabbed"
			event.SourceTitle = fmt.Sprintf("Release %d", i)
		}
		observation.History = append(observation.History, event)
	}

	assembly, err := Assemble(observation)
	if err != nil {
		t.Fatal(err)
	}
	grab := assembly.Request.Grab
	if grab == nil || grab.SourceTitle != "Release 59" || grab.Quality == nil ||
		*grab.Quality != "Bluray-1080p" || !reflect.DeepEqual(grab.Languages, []string{"English"}) {
		t.Fatalf("wrong grab metadata: %+v", grab)
	}
	if len(assembly.LocalSnapshot.Observation.History) != 61 {
		t.Fatal("lost local import history")
	}
}

func TestAssembleProducesRedactedValidatedCase(t *testing.T) {
	t.Parallel()

	observation := testObservation()
	assembly, err := Assemble(observation)
	if err != nil {
		t.Fatal(err)
	}
	encoded, err := contracts.EncodeCase(assembly.Request)
	if err != nil {
		t.Fatal(err)
	}
	if _, err := contracts.DecodeCase(encoded); err != nil {
		t.Fatalf("decode assembled case: %v", err)
	}
	if assembly.LocalSnapshot.CaseID != assembly.Request.CaseID {
		t.Fatalf("local case ID = %q, request case ID = %q", assembly.LocalSnapshot.CaseID, assembly.Request.CaseID)
	}
	if assembly.LocalSnapshot.Observation.Correlation.DownloadRoot != "/srv/downloads/Example.Movie.2024" {
		t.Fatal("local snapshot did not retain the download root")
	}
	if len(assembly.LocalSnapshot.ManualImportBindings) != 2 {
		t.Fatalf("manual import bindings = %#v", assembly.LocalSnapshot.ManualImportBindings)
	}
	for _, localOnly := range []string{
		testDownloadHash,
		"/srv/downloads",
		"/srv/downloads/Example.Movie.2024/CD1.mkv",
	} {
		if bytes.Contains(bytes.ToLower(encoded), []byte(strings.ToLower(localOnly))) {
			t.Fatalf("planner request contains local-only value %q", localOnly)
		}
	}
}

func TestAssembleIgnoresPublishedRepairOutputInManualImports(t *testing.T) {
	t.Parallel()
	observation := testObservation()
	output := observation.ManualImports[0]
	output.RelativePath = repairartifact.PublishedName("old-attempt", ".mp4")
	output.Path = filepath.Join(observation.Correlation.DownloadRoot, output.RelativePath)
	observation.ManualImports = append(observation.ManualImports, output)

	assembly, err := Assemble(observation)
	if err != nil {
		t.Fatal(err)
	}
	if len(assembly.LocalSnapshot.ManualImportBindings) != 2 {
		t.Fatalf("manual import bindings = %#v", assembly.LocalSnapshot.ManualImportBindings)
	}
}

func TestAssembleBoundsRadarrStatusEvidence(t *testing.T) {
	t.Parallel()

	observation := testObservation()
	statuses := make([]controller.RadarrStatusMessage, 45)
	for statusIndex := range statuses {
		messages := make([]string, 20)
		for messageIndex := range messages {
			messages[messageIndex] = fmt.Sprintf("diagnostic %d.%d", statusIndex, messageIndex)
		}
		statuses[statusIndex] = controller.RadarrStatusMessage{
			Title:    fmt.Sprintf("status %d", statusIndex),
			Messages: messages,
		}
	}
	observation.Queue.StatusMessages = statuses

	assembly, err := Assemble(observation)
	if err != nil {
		t.Fatal(err)
	}
	failure := assembly.Request.Radarr.Failure
	if failure.StatusMessageCount != 45 || len(failure.StatusMessages) != maximumStatusMessages {
		t.Fatalf("status evidence = %#v", failure)
	}
	for _, status := range failure.StatusMessages {
		if status.MessageCount != 20 || len(status.Messages) != maximumMessageDetails {
			t.Fatalf("bounded status = %#v", status)
		}
	}
	if len(assembly.LocalSnapshot.Observation.Queue.StatusMessages) != 45 ||
		len(assembly.LocalSnapshot.Observation.Queue.StatusMessages[0].Messages) != 20 {
		t.Fatal("local snapshot did not retain complete Radarr diagnostics")
	}
}

func TestAssembleMarksNonconformingEvidenceAsInvalid(t *testing.T) {
	t.Parallel()

	observation := testObservation()
	observation.Queue.Title = strings.Repeat("x", 513)
	_, err := Assemble(observation)
	var invalidEvidence *InvalidEvidenceError
	if !errors.As(err, &invalidEvidence) {
		t.Fatalf("error = %v", err)
	}
}

func TestAssembleCaseIdentityIgnoresObservationTime(t *testing.T) {
	t.Parallel()

	observation := testObservation()
	first, err := Assemble(observation)
	if err != nil {
		t.Fatal(err)
	}
	observation.ObservedAt = observation.ObservedAt.Add(time.Hour)
	second, err := Assemble(observation)
	if err != nil {
		t.Fatal(err)
	}
	if first.Request.CaseID != second.Request.CaseID {
		t.Fatalf("case ID changed from %q to %q", first.Request.CaseID, second.Request.CaseID)
	}
}

func TestMovieKeywordsReachPlannerAndInvalidateSavedDecisions(t *testing.T) {
	t.Parallel()

	observation := testObservation()
	before, err := Assemble(observation)
	if err != nil {
		t.Fatal(err)
	}
	observation.Movie.Keywords = []string{"hotel", "no music", "silent film"}
	after, err := Assemble(observation)
	if err != nil {
		t.Fatal(err)
	}
	encoded, err := contracts.EncodeCase(after.Request)
	if err != nil {
		t.Fatal(err)
	}
	request, err := contracts.DecodeCase(encoded)
	if err != nil {
		t.Fatal(err)
	}
	if !reflect.DeepEqual(request.Radarr.Movie.Keywords, observation.Movie.Keywords) {
		t.Fatalf("planner keywords = %v, want %v", request.Radarr.Movie.Keywords, observation.Movie.Keywords)
	}
	if after.Request.CaseID == before.Request.CaseID {
		t.Fatal("new movie keywords did not change the planning inputs")
	}
}

func TestSavedPlanRetainsMovieKeywordsAcrossPersistence(t *testing.T) {
	t.Parallel()

	for _, keywords := range [][]string{nil, {}, {"silent film"}} {
		t.Run(fmt.Sprintf("%#v", keywords), func(t *testing.T) {
			observation := testObservation()
			observation.ObservedAt = observation.ObservedAt.UTC()
			observation.Correlation.Download.CompletedAt = utcTime(observation.Correlation.Download.CompletedAt)
			observation.History[0].OccurredAt = observation.History[0].OccurredAt.UTC()
			observation.Movie.Keywords = keywords
			fresh, err := Assemble(observation)
			if err != nil {
				t.Fatal(err)
			}
			data, err := json.Marshal(fresh)
			if err != nil {
				t.Fatal(err)
			}
			var saved Assembly
			if err := json.Unmarshal(data, &saved); err != nil {
				t.Fatal(err)
			}
			if _, matches := fresh.ForSavedPlan(saved); !matches {
				t.Fatal("unchanged movie metadata invalidated the saved plan after persistence")
			}
		})
	}
}

func TestAssembleCaseIdentityIgnoresFilesystemDevice(t *testing.T) {
	t.Parallel()

	observation := testObservation()
	first, err := Assemble(observation)
	if err != nil {
		t.Fatal(err)
	}
	firstFingerprint := first.LocalSnapshot.Observation.Inventory.Files[0].Fingerprint
	for index := range observation.Inventory.Files {
		observation.Inventory.Files[index].Fingerprint.Device++
	}
	second, err := Assemble(observation)
	if err != nil {
		t.Fatal(err)
	}
	if first.Request.CaseID != second.Request.CaseID {
		t.Fatalf("case ID changed from %q to %q", first.Request.CaseID, second.Request.CaseID)
	}
	secondFingerprint := second.LocalSnapshot.Observation.Inventory.Files[0].Fingerprint
	if firstFingerprint.StrictFingerprint() == secondFingerprint.StrictFingerprint() {
		t.Fatal("local snapshots did not retain the changed filesystem device")
	}
	current, matches := second.ForSavedPlan(first)
	if !matches {
		t.Fatal("a filesystem device change invalidated the saved plan")
	}
	if current.LocalSnapshot.Observation.Inventory.Files[0].Fingerprint != secondFingerprint {
		t.Fatal("execution lost the current file identity")
	}
	for capabilityID, binding := range first.LocalSnapshot.ManualImportBindings {
		freshBinding := current.LocalSnapshot.ManualImportBindings[capabilityID]
		if freshBinding.ExpectedFingerprint.Device != binding.ExpectedFingerprint.Device+1 {
			t.Fatal("execution retained a binding to the previous mount")
		}
	}
}

func TestAssembleOffersManualImportForOneFile(t *testing.T) {
	t.Parallel()

	observation := testObservation()
	observation.Queue.StatusMessages = nil
	observation.Queue.SizeBytes = 1_000
	observation.Correlation.Download.TotalSizeBytes = 1_000
	observation.Correlation.Download.Files = observation.Correlation.Download.Files[:1]
	observation.ManualImports = observation.ManualImports[:1]
	observation.ManualImports[0].FolderName = ""
	observation.ManualImports[0].Quality = nil
	observation.ManualImports[0].Languages = nil
	observation.Inventory.Files = observation.Inventory.Files[:1]
	observation.Inventory.Paths = observation.Inventory.Paths[:1]
	observation.Probes = observation.Probes[:1]

	assembly, err := Assemble(observation)
	if err != nil {
		t.Fatal(err)
	}
	if len(assembly.Request.Files) != 1 || len(assembly.Request.Capabilities) != 1 {
		t.Fatalf("planner request = %#v", assembly.Request)
	}
	capability := assembly.Request.Capabilities[0]
	if capability.Action != contracts.CapabilityActionManualImportFile ||
		capability.FileID == nil || *capability.FileID != string(testFileOneID) {
		t.Fatalf("manual import capability = %#v", capability)
	}
	binding, ok := assembly.LocalSnapshot.ManualImportBindings[capability.CapabilityID]
	if !ok || binding.FileID != testFileOneID ||
		binding.File.Path != "/srv/downloads/Example.Movie.2024/CD1.mkv" {
		t.Fatalf("manual import binding = %#v, present = %t", binding, ok)
	}
	if len(assembly.LocalSnapshot.Observation.Inventory.Paths) != 1 {
		t.Fatalf("local snapshot = %#v", assembly.LocalSnapshot)
	}
}

func TestAssembleProducesMissingMovieCaseWithCandidates(t *testing.T) {
	t.Parallel()

	observation := testObservation()
	observation.Queue.MovieID = nil
	observation.Movie = nil
	observation.History = nil
	observation.ManualImports = nil

	assembly, err := Assemble(observation)
	if err != nil {
		t.Fatal(err)
	}
	if assembly.Request.Radarr.Movie != nil {
		t.Fatalf("movie = %#v", assembly.Request.Radarr.Movie)
	}
	if len(assembly.Request.Capabilities) != 1 {
		t.Fatalf("capabilities = %#v", assembly.Request.Capabilities)
	}
}

func TestAssembleOffersJoinCandidatePool(t *testing.T) {
	t.Parallel()

	observation := testObservation()
	observation.Queue.StatusMessages[0].Messages = []string{"Unable to parse file"}
	for index, name := range []string{"Alpha.mkv", "Unrelated.mkv"} {
		observation.Inventory.Files[index].PathComponents = []string{name}
		path := "/srv/downloads/Example.Movie.2024/" + name
		observation.Inventory.Paths[index].AbsolutePath = path
		observation.ManualImports[index].Path = path
		observation.ManualImports[index].RelativePath = name
	}

	assembly, err := Assemble(observation)
	if err != nil {
		t.Fatal(err)
	}
	if len(assembly.Request.Capabilities) != 3 {
		t.Fatalf("capabilities = %#v", assembly.Request.Capabilities)
	}
	capability := assembly.Request.Capabilities[0]
	if capability.Action != contracts.CapabilityActionJoinParts {
		t.Fatalf("action = %q", capability.Action)
	}
	wantFileIDs := []string{string(testFileOneID), string(testFileTwoID)}
	if !reflect.DeepEqual(capability.CandidateFileIDS, wantFileIDs) {
		t.Fatalf("candidate file IDs = %#v, want %#v", capability.CandidateFileIDS, wantFileIDs)
	}
	if capability.CapabilityID == "" {
		t.Fatal("capability ID is empty")
	}
}

func TestAssembleRejectsInconsistentObservations(t *testing.T) {
	t.Parallel()

	tests := []struct {
		name   string
		mutate func(*Observation)
		want   string
	}{
		{
			name: "missing probe",
			mutate: func(observation *Observation) {
				observation.Probes = observation.Probes[:1]
			},
			want: "has no probe outcome",
		},
		{
			name: "extra probe",
			mutate: func(observation *Observation) {
				observation.Probes = append(observation.Probes, controller.FileProbe{
					FileID: "file:3333333333333333333333333333333333333333333333333333333333333333",
				})
			},
			want: "do not exactly match",
		},
		{
			name: "duplicate inventory ID",
			mutate: func(observation *Observation) {
				observation.Inventory.Files[1].ID = testFileOneID
			},
			want: "duplicate file ID",
		},
		{
			name: "history movie mismatch",
			mutate: func(observation *Observation) {
				observation.History[0].MovieID++
			},
			want: "refers to another movie",
		},
		{
			name: "unknown manual import path",
			mutate: func(observation *Observation) {
				observation.ManualImports[0].Path = "/srv/downloads/elsewhere/CD1.mkv"
			},
			want: "does not match the inventory",
		},
		{
			name: "manual import size mismatch",
			mutate: func(observation *Observation) {
				observation.ManualImports[0].SizeBytes++
			},
			want: "manual import size does not match",
		},
		{
			name: "local value in retained text",
			mutate: func(observation *Observation) {
				observation.Movie.Title = "Example " + testDownloadHash
			},
			want: "raw download identifier",
		},
		{
			name: "local path in retained text",
			mutate: func(observation *Observation) {
				observation.Movie.Title = observation.Inventory.Paths[0].AbsolutePath
			},
			want: "contains a local path",
		},
		{
			name: "contract limit",
			mutate: func(observation *Observation) {
				observation.Movie.AlternateTitles = make([]string, 1_025)
				for index := range observation.Movie.AlternateTitles {
					observation.Movie.AlternateTitles[index] = "title " + strconv.Itoa(index)
				}
			},
			want: "invalid repair case",
		},
	}

	for _, test := range tests {
		t.Run(test.name, func(t *testing.T) {
			t.Parallel()
			observation := testObservation()
			test.mutate(&observation)
			_, err := Assemble(observation)
			if err == nil || !strings.Contains(err.Error(), test.want) {
				t.Fatalf("error = %v, want substring %q", err, test.want)
			}
		})
	}
}

func TestAssemblePreservesMediaWithUnnamedAuxiliaryStreams(t *testing.T) {
	t.Parallel()

	observation := testObservation()
	evidence := observation.Probes[0].Outcome.Evidence
	tag := "rtp "
	for index, kind := range []controller.ProbeStreamKind{controller.ProbeStreamData, controller.ProbeStreamAttachment} {
		evidence.Streams = append(evidence.Streams, controller.ProbeStream{
			Index: int64(index + 1), Kind: &kind, CodecTag: &tag,
			TimeBase:    &controller.Rational{Numerator: 1, Denominator: 90000},
			Disposition: evidence.Streams[0].Disposition,
		})
	}

	assembly, err := Assemble(observation)
	if err != nil {
		t.Fatal(err)
	}
	encoded, err := contracts.EncodeCase(assembly.Request)
	if err != nil {
		t.Fatal(err)
	}
	decoded, err := contracts.DecodeCase(encoded)
	if err != nil {
		t.Fatal(err)
	}
	probe := decoded.Files[0].Probe
	if probe.Status != contracts.Ok || probe.Format == nil ||
		probe.Format.EffectiveDurationMS == nil || *probe.Format.EffectiveDurationMS != 3_600_000 ||
		len(probe.Streams) != 3 {
		t.Fatalf("usable media evidence was lost: %#v", probe)
	}
	for _, stream := range probe.Streams[1:] {
		if stream.CodecName != nil || stream.CodecTag == nil || *stream.CodecTag != tag {
			t.Fatalf("unnamed auxiliary stream was not preserved: %#v", stream)
		}
	}
}

func TestAssembleRetainsIncompleteProbeMetadata(t *testing.T) {
	t.Parallel()

	tests := []struct {
		name   string
		mutate func(*controller.ProbeEvidence)
	}{
		{
			name: "missing video codec",
			mutate: func(evidence *controller.ProbeEvidence) {
				evidence.Streams[0].CodecName = nil
			},
		},
		{
			name: "missing audio codec",
			mutate: func(evidence *controller.ProbeEvidence) {
				kind := controller.ProbeStreamAudio
				evidence.Streams[0].Kind = &kind
				evidence.Streams[0].CodecName = nil
			},
		},
		{
			name: "missing format size",
			mutate: func(evidence *controller.ProbeEvidence) {
				evidence.Format.SizeBytes = nil
			},
		},
		{
			name: "missing stream kind",
			mutate: func(evidence *controller.ProbeEvidence) {
				evidence.Streams[0].Kind = nil
			},
		},
		{
			name: "incomplete stream disposition",
			mutate: func(evidence *controller.ProbeEvidence) {
				evidence.Streams[0].Disposition.Forced = nil
			},
		},
	}

	for _, test := range tests {
		t.Run(test.name, func(t *testing.T) {
			t.Parallel()
			observation := testObservation()
			test.mutate(observation.Probes[0].Outcome.Evidence)
			assembly, err := Assemble(observation)
			if err != nil {
				t.Fatal(err)
			}
			probe := assembly.Request.Files[0].Probe
			if probe.Status != contracts.Failed || probe.Reason == nil ||
				*probe.Reason != contracts.ProbeReason(controller.MediaProbeIncompleteMetadata) {
				t.Fatalf("probe = %#v", probe)
			}
			if capabilityCount(
				assembly.Request.Capabilities,
				contracts.CapabilityActionJoinParts,
			) != 0 || capabilityCount(
				assembly.Request.Capabilities,
				contracts.CapabilityActionManualImportFile,
			) != 2 {
				t.Fatalf("capabilities = %#v", assembly.Request.Capabilities)
			}
		})
	}
}

func TestAssembleRejectsInconsistentSuccessfulProbeEvidence(t *testing.T) {
	t.Parallel()

	tests := []struct {
		name   string
		mutate func(*controller.ProbeEvidence)
		want   string
	}{
		{
			name: "changed file size",
			mutate: func(evidence *controller.ProbeEvidence) {
				*evidence.Format.SizeBytes++
			},
			want: "does not match inventory size",
		},
		{
			name: "duplicate stream index",
			mutate: func(evidence *controller.ProbeEvidence) {
				evidence.Streams = append(evidence.Streams, evidence.Streams[0])
			},
			want: "duplicate stream index",
		},
	}

	for _, test := range tests {
		t.Run(test.name, func(t *testing.T) {
			t.Parallel()
			observation := testObservation()
			test.mutate(observation.Probes[0].Outcome.Evidence)
			_, err := Assemble(observation)
			if err == nil || !strings.Contains(err.Error(), test.want) {
				t.Fatalf("error = %v, want substring %q", err, test.want)
			}
		})
	}
}

func TestAssembleWithholdsJoinForIncompleteProbeEvidence(t *testing.T) {
	t.Parallel()

	tests := []struct {
		name    string
		outcome controller.MediaProbeOutcome
	}{
		{
			name:    "failed",
			outcome: controller.FailedMediaProbe(controller.MediaProbeUnsupportedFormat),
		},
		{
			name: "collection limit",
			outcome: controller.UncollectedMediaProbe(
				controller.MediaProbeCollectionLimit,
			),
		},
	}
	for _, test := range tests {
		t.Run(test.name, func(t *testing.T) {
			t.Parallel()
			observation := testObservation()
			observation.Probes[1].Outcome = test.outcome
			assembly, err := Assemble(observation)
			if err != nil {
				t.Fatal(err)
			}
			if capabilityCount(
				assembly.Request.Capabilities,
				contracts.CapabilityActionJoinParts,
			) != 0 || capabilityCount(
				assembly.Request.Capabilities,
				contracts.CapabilityActionManualImportFile,
			) != 2 {
				t.Fatalf("capabilities = %#v", assembly.Request.Capabilities)
			}
			if assembly.Request.Files[1].Probe.Status == contracts.Ok {
				t.Fatalf("probe = %#v", assembly.Request.Files[1].Probe)
			}
		})
	}
}

func TestAssembleKeepsUsableCandidatesWhenAnotherProbeFails(t *testing.T) {
	t.Parallel()

	observation := testObservation()
	extra := testInventoryFile(testFileThreeID, "Broken.mkv", 500, 2)
	observation.Inventory.Files = append(observation.Inventory.Files, extra)
	observation.Inventory.Paths = append(observation.Inventory.Paths, controller.FilePathMapping{
		FileID: extra.ID, AbsolutePath: "/srv/downloads/Example.Movie.2024/Broken.mkv",
	})
	observation.Probes = append(observation.Probes, controller.FileProbe{
		FileID: extra.ID,
		Outcome: controller.FailedMediaProbe(
			controller.MediaProbeUnsupportedFormat,
		),
	})
	observation.Correlation.Download.Files = append(
		observation.Correlation.Download.Files,
		controller.DownloadFile{
			Index: 2, HasIndex: true, Path: "/srv/downloads/Example.Movie.2024/Broken.mkv",
			LengthBytes: 500, BytesCompleted: 500, Selected: true,
		},
	)
	observation.Correlation.Download.TotalSizeBytes += 500
	observation.Queue.SizeBytes += 500

	assembly, err := Assemble(observation)
	if err != nil {
		t.Fatal(err)
	}
	if len(assembly.Request.Capabilities) != 3 {
		t.Fatalf("capabilities = %#v", assembly.Request.Capabilities)
	}
	wantFileIDs := []string{string(testFileOneID), string(testFileTwoID)}
	if got := assembly.Request.Capabilities[0].CandidateFileIDS; !reflect.DeepEqual(got, wantFileIDs) {
		t.Fatalf("candidate file IDs = %#v, want %#v", got, wantFileIDs)
	}
	if len(assembly.Request.Files) != 3 {
		t.Fatalf("files = %d", len(assembly.Request.Files))
	}
}

func TestAssembleExcludesRawDiscFilesFromJoinCandidates(t *testing.T) {
	t.Parallel()

	observation := testObservation()
	for index := range observation.Inventory.Files {
		name := fmt.Sprintf("%05d.m2ts", index)
		observation.Inventory.Files[index].PathComponents = []string{"BDMV", "STREAM", name}
		path := "/srv/downloads/Example.Movie.2024/BDMV/STREAM/" + name
		observation.Inventory.Paths[index].AbsolutePath = path
		observation.ManualImports[index].Path = path
	}

	assembly, err := Assemble(observation)
	if err != nil {
		t.Fatal(err)
	}
	if len(assembly.Request.Capabilities) != 0 {
		t.Fatalf("capabilities = %#v", assembly.Request.Capabilities)
	}
	if len(assembly.Request.Files) != 2 {
		t.Fatalf("files = %d", len(assembly.Request.Files))
	}
}

func TestAssembleRetainsEvidenceOnlyFiles(t *testing.T) {
	t.Parallel()

	observation := testObservation()
	extra := testInventoryFile(
		"file:3333333333333333333333333333333333333333333333333333333333333333",
		"README.txt",
		100,
		2,
	)
	extra.DownloadFile = nil
	observation.Inventory.Files = append(observation.Inventory.Files, extra)
	observation.Inventory.Paths = append(observation.Inventory.Paths, controller.FilePathMapping{
		FileID: extra.ID, AbsolutePath: "/srv/downloads/Example.Movie.2024/README.txt",
	})
	observation.Probes = append(observation.Probes, controller.FileProbe{
		FileID: extra.ID,
		Outcome: controller.UncollectedMediaProbe(
			controller.MediaProbeNotCandidate,
		),
	})
	assembly, err := Assemble(observation)
	if err != nil {
		t.Fatal(err)
	}
	if len(assembly.Request.Files) != 3 {
		t.Fatalf("files = %d", len(assembly.Request.Files))
	}
	file := assembly.Request.Files[2]
	if file.Disposition != contracts.EvidenceOnly ||
		file.DispositionReason == nil || *file.DispositionReason != contracts.Untracked ||
		file.Probe.Status != contracts.NotProbed {
		t.Fatalf("evidence-only file = %#v", file)
	}
}

func TestManualImportCapabilityIdentityIncludesEntireBinding(t *testing.T) {
	t.Parallel()

	binding := controller.RadarrManualImportBinding{
		FileID: "file:one",
		ExpectedFingerprint: controller.FileFingerprint{
			Device: 1, Inode: 2, SizeBytes: 3, MTimeNS: 4,
		},
		ImportMode: controller.RadarrImportModeCopy,
		File: controller.RadarrManualImportCommandFile{
			Path:       "/downloads/Movie.mkv",
			FolderName: "Movie",
			Quality: controller.RadarrQualityModel{
				Quality: controller.RadarrQuality{
					ID: 5, Name: "Bluray-1080p", Source: "bluray",
					Resolution: 1080, Modifier: "none",
				},
				Revision: &controller.RadarrQualityRevision{
					Version: 2, Real: 1, IsRepack: true,
				},
			},
			Languages:    []controller.RadarrLanguage{{ID: 1, Name: "English"}},
			ReleaseGroup: "GROUP",
			IndexerFlags: 4,
			DownloadID:   "download",
			MovieID:      42,
		},
	}
	originalID := manualImportCapabilityID(binding)
	tests := []struct {
		name   string
		mutate func(*controller.RadarrManualImportBinding)
	}{
		{name: "file ID", mutate: func(value *controller.RadarrManualImportBinding) { value.FileID += "x" }},
		{name: "fingerprint", mutate: func(value *controller.RadarrManualImportBinding) {
			value.ExpectedFingerprint.MTimeNS++
		}},
		{name: "import mode", mutate: func(value *controller.RadarrManualImportBinding) {
			value.ImportMode = "move"
		}},
		{name: "path", mutate: func(value *controller.RadarrManualImportBinding) { value.File.Path += "x" }},
		{name: "folder name", mutate: func(value *controller.RadarrManualImportBinding) {
			value.File.FolderName += "x"
		}},
		{name: "quality ID", mutate: func(value *controller.RadarrManualImportBinding) {
			value.File.Quality.Quality.ID++
		}},
		{name: "quality name", mutate: func(value *controller.RadarrManualImportBinding) {
			value.File.Quality.Quality.Name += "x"
		}},
		{name: "quality source", mutate: func(value *controller.RadarrManualImportBinding) {
			value.File.Quality.Quality.Source += "x"
		}},
		{name: "quality resolution", mutate: func(value *controller.RadarrManualImportBinding) {
			value.File.Quality.Quality.Resolution++
		}},
		{name: "quality modifier", mutate: func(value *controller.RadarrManualImportBinding) {
			value.File.Quality.Quality.Modifier += "x"
		}},
		{name: "missing revision", mutate: func(value *controller.RadarrManualImportBinding) {
			value.File.Quality.Revision = nil
		}},
		{name: "revision version", mutate: func(value *controller.RadarrManualImportBinding) {
			value.File.Quality.Revision.Version++
		}},
		{name: "revision real", mutate: func(value *controller.RadarrManualImportBinding) {
			value.File.Quality.Revision.Real++
		}},
		{name: "revision repack", mutate: func(value *controller.RadarrManualImportBinding) {
			value.File.Quality.Revision.IsRepack = false
		}},
		{name: "language count", mutate: func(value *controller.RadarrManualImportBinding) {
			value.File.Languages = append(value.File.Languages, controller.RadarrLanguage{ID: 2, Name: "French"})
		}},
		{name: "language ID", mutate: func(value *controller.RadarrManualImportBinding) {
			value.File.Languages[0].ID++
		}},
		{name: "language name", mutate: func(value *controller.RadarrManualImportBinding) {
			value.File.Languages[0].Name += "x"
		}},
		{name: "release group", mutate: func(value *controller.RadarrManualImportBinding) {
			value.File.ReleaseGroup += "x"
		}},
		{name: "indexer flags", mutate: func(value *controller.RadarrManualImportBinding) {
			value.File.IndexerFlags++
		}},
		{name: "download ID", mutate: func(value *controller.RadarrManualImportBinding) {
			value.File.DownloadID += "x"
		}},
		{name: "movie ID", mutate: func(value *controller.RadarrManualImportBinding) {
			value.File.MovieID++
		}},
	}

	for _, test := range tests {
		t.Run(test.name, func(t *testing.T) {
			t.Parallel()
			changed := cloneManualImportBinding(binding)
			test.mutate(&changed)
			if changedID := manualImportCapabilityID(changed); changedID == originalID {
				t.Fatalf("capability ID did not change from %q", originalID)
			}
		})
	}
}

func capabilityCount(capabilities []contracts.Capability, action contracts.CapabilityAction) int {
	count := 0
	for _, capability := range capabilities {
		if capability.Action == action {
			count++
		}
	}
	return count
}

func cloneManualImportBinding(
	binding controller.RadarrManualImportBinding,
) controller.RadarrManualImportBinding {
	cloned := binding
	if binding.File.Quality.Revision != nil {
		revision := *binding.File.Quality.Revision
		cloned.File.Quality.Revision = &revision
	}
	cloned.File.Languages = clone(binding.File.Languages)
	return cloned
}

func testObservation() Observation {
	observedAt := time.Date(2026, time.September, 7, 14, 0, 0, 0, time.FixedZone("EDT", -4*60*60))
	completedAt := observedAt.Add(-2 * time.Hour)
	movieID := int64(42)
	runtime := 120
	originalTitle := "Example Original"
	imdbID := "tt12345678"
	qualityName := "Bluray-1080p"
	quality := &controller.RadarrQualityModel{
		Quality: controller.RadarrQuality{ID: 7, Name: qualityName},
	}
	languages := []controller.RadarrLanguage{{ID: 1, Name: "English"}}

	files := []controller.InventoryFile{
		testInventoryFile(testFileOneID, "CD1.mkv", 1_000, 0),
		testInventoryFile(testFileTwoID, "CD2.mkv", 2_000, 1),
	}
	paths := []controller.FilePathMapping{
		{FileID: testFileOneID, AbsolutePath: "/srv/downloads/Example.Movie.2024/CD1.mkv"},
		{FileID: testFileTwoID, AbsolutePath: "/srv/downloads/Example.Movie.2024/CD2.mkv"},
	}
	return Observation{
		ObservedAt: observedAt,
		Queue: controller.RadarrQueueRecord{
			ID:                    71,
			MovieID:               &movieID,
			Title:                 "Example.Movie.2024.1080p.BluRay-GROUP",
			Status:                "completed",
			TrackedDownloadStatus: "warning",
			TrackedDownloadState:  "importBlocked",
			StatusMessages: []controller.RadarrStatusMessage{{
				Title: "Import failed",
				Messages: []string{
					"File is suspected multi-part file, Radarr doesn't support this",
				},
			}},
			DownloadID:         strings.ToUpper(testDownloadHash),
			Protocol:           "torrent",
			OutputPath:         "/srv/downloads/Example.Movie.2024",
			SizeBytes:          3_000,
			SizeRemainingBytes: 0,
		},
		Correlation: controller.DownloadCorrelation{
			DownloadRoot: "/srv/downloads/Example.Movie.2024",
			Download: controller.Download{
				Client:           controller.DownloadClientTransmission,
				SourceType:       controller.DownloadSourceTorrent,
				ID:               testDownloadHash,
				IDComparison:     controller.DownloadIDASCIIInsensitive,
				Name:             "Example.Movie.2024",
				Stable:           true,
				Complete:         true,
				OutputPath:       "/srv/downloads/Example.Movie.2024",
				Labels:           []string{"radarr"},
				CompletedAt:      &completedAt,
				TotalSizeBytes:   3_000,
				ContentOwnership: controller.DownloadContentManifest,
				Files: []controller.DownloadFile{
					{Index: 0, HasIndex: true, Path: paths[0].AbsolutePath, LengthBytes: 1_000, BytesCompleted: 1_000, Selected: true},
					{Index: 1, HasIndex: true, Path: paths[1].AbsolutePath, LengthBytes: 2_000, BytesCompleted: 2_000, Selected: true},
				},
			},
		},
		Movie: &controller.RadarrMovie{
			ID:              movieID,
			TMDBID:          1234,
			IMDbID:          &imdbID,
			Title:           "Example Movie",
			OriginalTitle:   &originalTitle,
			AlternateTitles: []string{"Another Example"},
			Year:            2024,
			RuntimeMinutes:  &runtime,
		},
		History: []controller.RadarrHistoryEvent{{
			ID:          501,
			MovieID:     movieID,
			DownloadID:  strings.ToUpper(testDownloadHash),
			EventType:   "grabbed",
			OccurredAt:  observedAt.Add(-3 * time.Hour),
			SourceTitle: "Example.Movie.2024.1080p.BluRay-GROUP",
			Quality:     quality,
			Languages:   languages,
		}},
		ManualImports: []controller.RadarrManualImport{
			{
				Path:         paths[0].AbsolutePath,
				RelativePath: "CD1.mkv",
				FolderName:   "Example.Movie.2024",
				SizeBytes:    1_000,
				MovieID:      movieID,
				DownloadID:   strings.ToUpper(testDownloadHash),
				Quality:      quality,
				Languages:    languages,
				ReleaseGroup: "GROUP",
				Rejections: []controller.RadarrManualImportRejection{{
					Type: "permanent", Reason: "File is suspected multi-part file, Radarr doesn't support this",
				}},
			},
			{
				Path:         paths[1].AbsolutePath,
				RelativePath: "CD2.mkv",
				FolderName:   "Example.Movie.2024",
				SizeBytes:    2_000,
				MovieID:      movieID,
				DownloadID:   strings.ToUpper(testDownloadHash),
				Quality:      quality,
				Languages:    languages,
				ReleaseGroup: "GROUP",
				Rejections: []controller.RadarrManualImportRejection{{
					Type: "permanent", Reason: "File is suspected multi-part file, Radarr doesn't support this",
				}},
			},
		},
		Inventory: controller.FileInventory{Files: files, Paths: paths},
		Probes: []controller.FileProbe{
			{
				FileID: testFileOneID,
				Outcome: controller.SuccessfulMediaProbe(
					testProbe(1_000, 3_600_000),
				),
			},
			{
				FileID: testFileTwoID,
				Outcome: controller.SuccessfulMediaProbe(
					testProbe(2_000, 3_600_000),
				),
			},
		},
	}
}

func testInventoryFile(id controller.FileID, name string, size int64, index int) controller.InventoryFile {
	return controller.InventoryFile{
		ID:             id,
		PathComponents: []string{name},
		Fingerprint: controller.FileFingerprint{
			Device: 1, Inode: uint64(index + 10), SizeBytes: size, MTimeNS: 1_789_000_000_000_000_000,
		},
		DownloadFile: &controller.DownloadFileReference{
			Index: index, HasIndex: true, LengthBytes: size, BytesCompleted: size, Selected: true,
		},
	}
}

func testProbe(size int64, duration int64) controller.ProbeEvidence {
	kind := controller.ProbeStreamVideo
	codec := "h264"
	profile := "High"
	pixelFormat := "yuv420p"
	width := int64(1920)
	height := int64(1080)
	start := int64(0)
	bitRate := int64(8_500_000)
	defaultDisposition := true
	falseValue := false
	return controller.ProbeEvidence{
		Format: controller.ProbeFormat{
			Names: []string{"matroska", "webm"}, DurationMS: &duration,
			SizeBytes: &size, BitRateBPS: &bitRate,
		},
		Streams: []controller.ProbeStream{{
			Index: 0, Kind: &kind, CodecName: &codec, Profile: &profile,
			Width: &width, Height: &height, PixelFormat: &pixelFormat,
			AverageRate: &controller.Rational{Numerator: 24_000, Denominator: 1_001},
			TimeBase:    &controller.Rational{Numerator: 1, Denominator: 1_000},
			StartTimeMS: &start, DurationMS: &duration, BitRateBPS: &bitRate,
			Disposition: &controller.ProbeDisposition{
				Default: &defaultDisposition, Forced: &falseValue,
				HearingImpaired: &falseValue, VisualImpaired: &falseValue,
			},
		}},
	}
}
