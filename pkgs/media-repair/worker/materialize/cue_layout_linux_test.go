package materialize

import (
	"bytes"
	"fmt"
	"os"
	"os/exec"
	"path/filepath"
	"reflect"
	"testing"
)

// These gaps span FILE directives, as in EAC's noncompliant split-track cues.
const splitTrackGapCue = `PERFORMER "Cue artist"
FILE "01.wav" WAVE
  TRACK 01 AUDIO
    TITLE "Cue first"
    INDEX 01 00:00:00
  TRACK 02 AUDIO
    TITLE "Cue second"
    INDEX 00 00:01:00
FILE "02.wav" WAVE
    INDEX 01 00:00:00
  TRACK 03 AUDIO
    TITLE "Cue third"
    INDEX 00 00:01:00
FILE "03.wav" WAVE
    INDEX 01 00:00:00
`

const unmatchedTrackCue = `FILE "Missing first.flac" WAVE
  TRACK 01 AUDIO
    INDEX 01 00:00:00
FILE "Missing second.flac" WAVE
  TRACK 02 AUDIO
    INDEX 01 00:00:00
`

const wholeTrackCue = `PERFORMER "Cue artist"
FILE "01.wav" WAVE
  TRACK 01 AUDIO
    TITLE "Cue first"
    INDEX 01 00:00:00
FILE "02.wav" WAVE
  TRACK 02 AUDIO
    TITLE "Cue second"
    INDEX 01 00:00:00
FILE "03.wav" WAVE
  TRACK 03 AUDIO
    TITLE "Cue third"
    INDEX 01 00:00:00
`

const audioImageCue = `FILE "01.flac" WAVE
  TRACK 01 AUDIO
    INDEX 01 00:00:00
  TRACK 02 AUDIO
    INDEX 01 00:01:00
`

func TestMaterializeCueSidecar(t *testing.T) {
	t.Parallel()
	for _, tc := range []struct {
		name        string
		files       int
		cue         string
		cueName     string
		extraCue    bool
		cueTags     bool
		corruptFile bool
		failure     string
	}{
		{name: "separate tracks retain their own evidence", files: 3},
		{name: "single image still needs a usable cue", files: 1, failure: FailureInvalidCueSheet},
		{name: "multiple sidecars remain blocked", files: 3, extraCue: true, failure: FailureInvalidCueSheet},
		{name: "unreadable audio remains blocked", files: 3, corruptFile: true, failure: "probe_failed"},
		{name: "supported cue with missing references remains blocked", files: 3, cue: unmatchedTrackCue, failure: FailureInvalidCueSheet},
		{name: "stale optional references retain file evidence", files: 3, cueName: "Album.cue.txt", cue: unmatchedTrackCue},
		{name: "valid optional cue supplies missing tags", files: 3, cueName: "Album.cue.txt", cue: wholeTrackCue, cueTags: true},
		{name: "mandatory cue survives stale optional references", files: 3, cueName: "Album.cue.txt", cue: unmatchedTrackCue, extraCue: true, cueTags: true},
		{name: "optional references cannot replace an image cue", files: 1, cueName: "Album.cue.txt", cue: unmatchedTrackCue, failure: FailureInvalidCueSheet},
		{name: "optional image boundaries remain mandatory", files: 3, cueName: "Album.cue.txt", cue: audioImageCue, failure: FailureInvalidCueSheet},
	} {
		t.Run(tc.name, func(t *testing.T) {
			t.Parallel()
			root := t.TempDir()
			source := filepath.Join(root, "Album")
			if err := os.Mkdir(source, 0o750); err != nil {
				t.Fatal(err)
			}
			if err := os.Mkdir(filepath.Join(root, workspaceDirectory), 0o750); err != nil {
				t.Fatal(err)
			}
			for index := range tc.files {
				writeTaggedCueTrack(t, filepath.Join(source, fmt.Sprintf("%02d.flac", index+1)), index)
			}
			if tc.corruptFile {
				if err := os.WriteFile(filepath.Join(source, "02.flac"), []byte("not audio"), 0o640); err != nil {
					t.Fatal(err)
				}
			}
			cue := tc.cue
			if cue == "" {
				cue = splitTrackGapCue
			}
			cueName := tc.cueName
			if cueName == "" {
				cueName = "Album.cue"
			}
			if err := os.WriteFile(filepath.Join(source, cueName), []byte(cue), 0o640); err != nil {
				t.Fatal(err)
			}
			if tc.extraCue {
				if err := os.WriteFile(filepath.Join(source, "Other.cue"), []byte(wholeTrackCue), 0o640); err != nil {
					t.Fatal(err)
				}
			}

			executor, prober := cueImageExecutor(t, root)
			response := executor.ExecuteDirectory(t.Context(), Request{
				SchemaVersion: SchemaVersion, RequestID: "request:cue-layout",
				Operation: OperationMaterializeDirectory, RootID: "root:test",
				SourceComponents: []string{"Album"}, WorkspaceID: "workspace:cue-layout",
			})
			if tc.failure != "" {
				if response.Failure == nil || response.Failure.Reason != tc.failure {
					t.Fatalf("expected %s, got %+v", tc.failure, response)
				}
				return
			}
			if response.Success == nil || len(response.Success.Artifacts) != tc.files {
				t.Fatalf("expected all separate tracks, got %+v", response)
			}
			for _, artifact := range response.Success.Artifacts {
				var addedTags map[string]string
				if tc.cueTags && artifact.RelativePath == "01.flac" {
					addedTags = map[string]string{"artist": "Cue artist", "title": "Cue first", "track": "01"}
				}
				checkCueTrack(t, root, source, artifact, prober, addedTags)
			}
		})
	}
}

func writeTaggedCueTrack(t *testing.T, path string, index int) {
	t.Helper()
	arguments := []string{
		"-nostdin", "-v", "error", "-f", "lavfi", "-i", "sine=frequency=440",
		"-t", "2", "-c:a", "flac",
	}
	if index > 0 {
		arguments = append(arguments,
			"-metadata", fmt.Sprintf("title=File track %d", index+1),
			"-metadata", "artist=File artist", "-metadata", fmt.Sprintf("track=%d", index+1),
		)
	}
	command := exec.CommandContext(t.Context(), cueToolPath(t, "ffmpeg"), append(arguments, path)...)
	if output, err := command.CombinedOutput(); err != nil {
		t.Fatalf("create audio track: %v: %s", err, output)
	}
}

func checkCueTrack(t *testing.T, root, source string, artifact Artifact, prober Prober, addedTags map[string]string) {
	t.Helper()
	original := filepath.Join(source, artifact.RelativePath)
	want, err := os.ReadFile(original)
	if err != nil {
		t.Fatal(err)
	}
	published := filepath.Join(append([]string{root}, artifact.PathComponents...)...)
	got, err := os.ReadFile(published)
	if err != nil || !bytes.Equal(got, want) {
		t.Fatalf("track %s changed: %v", artifact.RelativePath, err)
	}
	evidence, err := prober.Probe(t.Context(), original)
	if err != nil {
		t.Fatal(err)
	}
	tags := make(map[string]string)
	for _, tag := range artifact.Evidence.Format.Tags {
		tags[string(tag.Name)] = tag.Value
	}
	wantTags := cueTrackTags(evidence)
	for name, value := range addedTags {
		wantTags[name] = value
	}
	if !reflect.DeepEqual(tags, wantTags) {
		t.Errorf("unexpected evidence for %s: got %v, want %v", artifact.RelativePath, tags, wantTags)
	}
}
