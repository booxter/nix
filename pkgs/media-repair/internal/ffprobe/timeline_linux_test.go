package ffprobe

import (
	"context"
	"math"
	"os"
	"os/exec"
	"path/filepath"
	"testing"
	"time"
)

func TestTimelineDistinguishesInferredMatroskaDecodeTimestamps(t *testing.T) {
	t.Parallel()

	ffmpeg, err := exec.LookPath("ffmpeg")
	if err != nil {
		t.Fatal(err)
	}
	ffprobe, err := exec.LookPath("ffprobe")
	if err != nil {
		t.Fatal(err)
	}
	runner, err := NewRunner(ffprobe, time.Minute)
	if err != nil {
		t.Fatal(err)
	}
	for _, test := range []struct {
		codec    string
		inferred bool
	}{
		{codec: "mpeg2video", inferred: true},
		{codec: "wmv2", inferred: false},
	} {
		t.Run(test.codec, func(t *testing.T) {
			path := filepath.Join(t.TempDir(), "video.mkv")
			command := exec.Command(ffmpeg, "-v", "error",
				"-f", "lavfi", "-i", "testsrc2=s=32x32:r=25:d=1",
				"-c:v", test.codec, path,
			)
			if output, err := command.CombinedOutput(); err != nil {
				t.Fatalf("create Matroska fixture: %v: %s", err, output)
			}
			file, err := os.Open(path)
			if err != nil {
				t.Fatal(err)
			}
			defer file.Close()
			timeline, err := runner.Timeline(context.Background(), file)
			if err != nil {
				t.Fatal(err)
			}
			if len(timeline) != 1 || len(timeline[0]) != 25 {
				t.Fatalf("unexpected Matroska packets: %+v", timeline)
			}
			for index, packet := range timeline[0] {
				if math.IsNaN(packet.PTS) && math.IsNaN(packet.DTS) || packet.InferredDTS != test.inferred {
					t.Fatalf("packet %d did not distinguish recorded and inferred timestamps: %+v", index, packet)
				}
			}
		})
	}
}
