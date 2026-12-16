package materialize

import (
	"fmt"
	"os"
	"os/exec"
	"path/filepath"
	"testing"
	"time"

	"github.com/booxter/nix-config/media-repair/internal/controller"
	"github.com/booxter/nix-config/media-repair/internal/ffprobe"
	"github.com/booxter/nix-config/media-repair/worker/cuesheet"
)

func cueImage(t *testing.T, frequency int) []byte {
	t.Helper()
	ffmpeg := cueToolPath(t, "ffmpeg")
	imagePath := filepath.Join(t.TempDir(), "Album.flac")
	command := exec.CommandContext(t.Context(), ffmpeg,
		"-nostdin", "-v", "error", "-f", "lavfi", "-i", fmt.Sprintf("sine=frequency=%d", frequency),
		"-t", "3", "-c:a", "flac", imagePath,
	)
	if output, err := command.CombinedOutput(); err != nil {
		t.Fatalf("create audio image: %v: %s", err, output)
	}
	image, err := os.ReadFile(imagePath)
	if err != nil {
		t.Fatal(err)
	}

	return image
}

func materializeCueAlbum(t *testing.T, root string) (Response, Prober) {
	t.Helper()
	executor, prober := cueImageExecutor(t, root)
	response := executor.ExecuteDirectory(t.Context(), Request{
		SchemaVersion: SchemaVersion, RequestID: "request:cue-images",
		Operation: OperationMaterializeDirectory, RootID: "root:test",
		SourceComponents: []string{"Album"}, WorkspaceID: "workspace:cue-images",
	})
	return response, prober
}

func TestCueTrackIdentitySurvivesRetagging(t *testing.T) {
	t.Parallel()
	split := func(image []byte, start, title string) []Artifact {
		t.Helper()
		root := t.TempDir()
		for _, dir := range []string{workspaceDirectory, "Album"} {
			if err := os.Mkdir(filepath.Join(root, dir), 0o750); err != nil {
				t.Fatal(err)
			}
		}
		if err := os.WriteFile(filepath.Join(root, "Album", "Album.flac"), image, 0o640); err != nil {
			t.Fatal(err)
		}
		writeImageCue(t, filepath.Join(root, "Album", "Album.cue"), "Album.flac", start, title)
		response, _ := materializeCueAlbum(t, root)
		if response.Success == nil || len(response.Success.Artifacts) != 2 {
			t.Fatalf("expected two tracks, got %+v", response)
		}
		return response.Success.Artifacts
	}

	image := cueImage(t, 440)
	original := split(image, "00:01:00", "Second")
	retagged := split(image, "00:01:00", "Renamed")
	if original[1].Fingerprint == retagged[1].Fingerprint || original[1].CueSegment != retagged[1].CueSegment {
		t.Fatal("retagging should change only the file fingerprint")
	}
	recut := split(image, "00:02:00", "Second")
	replaced := split(cueImage(t, 880), "00:01:00", "Second")
	for i, track := range original {
		if track.CueSegment == "" || track.CueSegment == recut[i].CueSegment || track.CueSegment == replaced[i].CueSegment {
			t.Fatalf("track %d did not distinguish source or boundaries", i+1)
		}
	}
}

func TestMaterializeCueImageSheets(t *testing.T) {
	t.Parallel()
	image := cueImage(t, 440)
	for _, tc := range []struct {
		name               string
		directories        []string
		alternateReference string
		alternateStart     string
		alternateTitle     string
		reject             bool
	}{
		{
			name: "WAV and FLAC references to one image", directories: []string{""},
			alternateReference: "Album.wav",
		},
		{
			name: "identical FLAC references", directories: []string{""},
			alternateReference: "Album.flac",
		},
		{
			name: "conflicting boundaries", directories: []string{""},
			alternateReference: "Album.wav", alternateStart: "00:02:00", reject: true,
		},
		{
			name: "conflicting titles", directories: []string{""},
			alternateReference: "Album.wav", alternateTitle: "Another recording", reject: true,
		},
		{
			name: "unmatched reference", directories: []string{""},
			alternateReference: "Missing.wav", reject: true,
		},
		{
			name: "distinct discs", directories: []string{"disc 1", "disc 2"},
		},
		{
			name: "duplicate sheets on distinct discs", directories: []string{"disc 1", "disc 2"},
			alternateReference: "Album.wav",
		},
	} {
		t.Run(tc.name, func(t *testing.T) {
			t.Parallel()
			root := t.TempDir()
			if err := os.Mkdir(filepath.Join(root, workspaceDirectory), 0o750); err != nil {
				t.Fatal(err)
			}
			for _, directory := range tc.directories {
				source := filepath.Join(root, "Album", directory)
				if err := os.MkdirAll(source, 0o750); err != nil {
					t.Fatal(err)
				}
				if err := os.WriteFile(filepath.Join(source, "Album.flac"), image, 0o640); err != nil {
					t.Fatal(err)
				}
				writeImageCue(t, filepath.Join(source, "Album.cue"), "Album.flac", "00:01:00", "Second")
				if tc.alternateReference != "" {
					start, title := tc.alternateStart, tc.alternateTitle
					if start == "" {
						start = "00:01:00"
					}
					if title == "" {
						title = "Second"
					}
					writeImageCue(t, filepath.Join(source, "Alternate.cue"), tc.alternateReference, start, title)
				}
			}

			response, prober := materializeCueAlbum(t, root)
			if tc.reject {
				if response.Failure == nil || response.Failure.Reason != FailureInvalidCueSheet {
					t.Fatalf("expected cue rejection, got %+v", response)
				}
				return
			}
			if response.Success == nil || len(response.Success.Artifacts) != 2*len(tc.directories) {
				t.Fatalf("expected two tracks per image, got %+v", response)
			}
			checkCueTracks(t, root, response.Success.Artifacts, tc.directories, prober)
		})
	}
}

func cueImageExecutor(t *testing.T, root string) (*Executor, *ffprobe.Runner) {
	t.Helper()
	handler, err := cuesheet.NewHandler(
		cueToolPath(t, "cueconvert"), cueToolPath(t, "cuebreakpoints"),
		cueToolPath(t, "ffmpeg"), cueToolPath(t, "wvunpack"),
	)
	if err != nil {
		t.Fatal(err)
	}
	prober, err := ffprobe.NewRunner(cueToolPath(t, "ffprobe"), 30*time.Second)
	if err != nil {
		t.Fatal(err)
	}
	executor, err := NewExecutor(&fakeFiles{root: root}, prober, nil, handler)
	if err != nil {
		t.Fatal(err)
	}
	return executor, prober
}

func checkCueTracks(t *testing.T, root string, artifacts []Artifact, directories []string, prober Prober) {
	t.Helper()
	for disc, directory := range directories {
		for index, title := range []string{"First", "Second"} {
			artifact := artifacts[2*disc+index]
			wantPath := filepath.Join(directory, fmt.Sprintf("%02d.flac", index+1))
			if artifact.RelativePath != wantPath {
				t.Errorf("track path = %q, want %q", artifact.RelativePath, wantPath)
			}
			path := filepath.Join(append([]string{root}, artifact.PathComponents...)...)
			evidence, err := prober.Probe(t.Context(), path)
			if err != nil {
				t.Fatal(err)
			}
			if duration := evidence.Format.DurationMS; duration == nil || *duration != int64(1000*(index+1)) {
				t.Errorf("unexpected duration for %s: %v", wantPath, duration)
			}
			tags := cueTrackTags(evidence)
			if tags["title"] != title || tags["artist"] != "Artist" || tags["track"] != fmt.Sprintf("%02d", index+1) {
				t.Errorf("unexpected tags for %s: %v", wantPath, tags)
			}
			if len(directories) > 1 && tags["disc"] != fmt.Sprint(disc+1) {
				t.Errorf("unexpected disc for %s: %v", wantPath, tags)
			}
		}
	}
}

func cueTrackTags(evidence controller.ProbeEvidence) map[string]string {
	tags := make(map[string]string)
	for _, tag := range evidence.Format.Tags {
		tags[tag.Name] = tag.Value
	}
	return tags
}

func writeImageCue(t *testing.T, path, reference, secondStart, secondTitle string) {
	t.Helper()
	contents := fmt.Sprintf(`PERFORMER "Artist"
FILE %q WAVE
  TRACK 01 AUDIO
    TITLE "First"
    INDEX 01 00:00:00
  TRACK 02 AUDIO
    TITLE %q
    INDEX 01 %s
`, reference, secondTitle, secondStart)
	if err := os.WriteFile(path, []byte(contents), 0o640); err != nil {
		t.Fatal(err)
	}
}

func cueToolPath(t *testing.T, name string) string {
	t.Helper()
	path, err := exec.LookPath(name)
	if err != nil {
		t.Fatal(err)
	}
	return path
}
