package dvdremux

import (
	"context"
	"errors"
	"os"
	"os/exec"
	"path/filepath"
	"strings"
	"testing"
	"time"

	"github.com/booxter/nix-config/media-repair/internal/commanddiagnostics"
	"github.com/booxter/nix-config/media-repair/internal/ffprobe"
)

func TestRunnerRetainsBoundedDiagnosticsWithoutMediaPath(t *testing.T) {
	t.Parallel()
	directory := filepath.Join(t.TempDir(), "private-movie", "VIDEO_TS")
	if err := os.MkdirAll(directory, 0o700); err != nil {
		t.Fatal(err)
	}
	output, err := os.OpenFile(
		filepath.Join(t.TempDir(), "output.mkv"), os.O_CREATE|os.O_EXCL|os.O_RDWR, 0o600,
	)
	if err != nil {
		t.Fatal(err)
	}
	t.Cleanup(func() { _ = output.Close() })
	runner, err := NewRunner(toolPath(t, "ffmpeg"), 10*time.Second)
	if err != nil {
		t.Fatal(err)
	}
	_, err = runner.RemuxDVD(context.Background(), directory, 1, 1, output)
	var failure *Failure
	if !errors.As(err, &failure) || failure.Kind != FailureExecution ||
		failure.Diagnostics.Text == "" || len(failure.Diagnostics.Text) > commanddiagnostics.MaxBytes {
		t.Fatalf("failure = %#v, error = %v", failure, err)
	}
	if strings.Contains(failure.Diagnostics.Text, directory) ||
		strings.Contains(failure.Diagnostics.Text, "private-movie") {
		t.Fatalf("diagnostics expose media path: %q", failure.Diagnostics.Text)
	}
}

func TestRunnerStopsAtAuthorizedChapterBoundary(t *testing.T) {
	ctx := context.Background()
	root := t.TempDir()
	mpeg := filepath.Join(root, "title.mpg")
	disc := filepath.Join(root, "disc")
	ffmpeg := toolPath(t, "ffmpeg")
	commands := []*exec.Cmd{
		exec.Command(ffmpeg, "-v", "error", "-f", "lavfi", "-i", "testsrc2=s=720x576:r=25",
			"-f", "lavfi", "-i", "sine=sample_rate=48000", "-t", "3", "-target", "pal-dvd", mpeg),
		exec.Command(toolPath(t, "dvdauthor"), "-o", disc, "-t", "-c", "0,1.2", mpeg),
		exec.Command(toolPath(t, "dvdauthor"), "-o", disc, "-T"),
	}
	for _, command := range commands {
		command.Env = append(os.Environ(), "VIDEO_FORMAT=PAL")
		if output, err := command.CombinedOutput(); err != nil {
			t.Fatalf("author DVD: %v: %s", err, output)
		}
	}
	runner, err := NewRunner(ffmpeg, 15*time.Second)
	if err != nil {
		t.Fatal(err)
	}
	output, err := os.CreateTemp(root, "remux-*.mkv")
	if err != nil {
		t.Fatal(err)
	}
	defer output.Close()
	if _, err := runner.RemuxDVD(ctx, disc, 1, 1, output); err != nil {
		t.Fatal(err)
	}
	prober, err := ffprobe.NewRunner(toolPath(t, "ffprobe"), 15*time.Second)
	if err != nil {
		t.Fatal(err)
	}
	evidence, err := prober.ProbeFile(ctx, output)
	if err != nil {
		t.Fatal(err)
	}
	if evidence.Format.DurationMS == nil || *evidence.Format.DurationMS < 1100 || *evidence.Format.DurationMS > 1400 {
		t.Fatalf("remux did not stop at the first chapter: %+v", evidence.Format)
	}
}

func toolPath(t *testing.T, name string) string {
	t.Helper()
	value, err := exec.LookPath(name)
	if err != nil {
		t.Fatal(err)
	}
	return value
}
