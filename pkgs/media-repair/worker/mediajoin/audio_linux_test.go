package mediajoin

import (
	"context"
	"encoding/binary"
	"encoding/json"
	"math"
	"os"
	"os/exec"
	"path/filepath"
	"slices"
	"strings"
	"testing"
	"time"

	"github.com/booxter/nix-config/media-repair/internal/controller"
	workercontracts "github.com/booxter/nix-config/media-repair/worker/contracts"
)

func TestRunnerNormalizesSurroundWithoutChangingCopiedTracks(t *testing.T) {
	for _, layout := range []string{"5.0(side)", "stereo"} {
		t.Run(layout, func(t *testing.T) {
			directory := t.TempDir()
			var parts []*os.File
			for index, channels := range []string{layout, "5.1(side)"} {
				path := filepath.Join(directory, []string{"first.mkv", "second.mkv"}[index])
				makeAudioPart(t, path, channels)
				parts = append(parts, openTestFile(t, path, os.O_RDONLY))
			}
			output := openTestFile(t, filepath.Join(directory, "joined.mkv"), os.O_CREATE|os.O_EXCL|os.O_RDWR)
			if _, err := testRunner(t, time.Minute).Join(context.Background(), parts, output, workercontracts.OutputContainerMKV); err != nil {
				t.Fatal(err)
			}
			probe := probeJoinedOutput(t, output)
			if len(probe.Streams) != 3 || *probe.Streams[1].CodecName != "flac" ||
				*probe.Streams[1].ChannelLayout != "5.1(side)" || *probe.Streams[2].CodecName != "ac3" ||
				*probe.Streams[2].ChannelLayout != "mono" {
				t.Fatalf("unexpected joined streams: %+v", probe.Streams)
			}
			for _, stream := range []string{"v:0", "a:1"} {
				var expected []string
				for _, part := range parts {
					expected = append(expected, packetHashes(t, part.Name(), stream)...)
				}
				if !slices.Equal(packetHashes(t, output.Name(), stream), expected) {
					t.Fatalf("copied %s packets changed", stream)
				}
			}
			for index, energy := range channelEnergy(t, output.Name(), "0.2") {
				channel := controller.AudioChannelNames("5.1(side)")[index]
				present := slices.Contains(controller.AudioChannelNames(layout), channel)
				if present && energy < 0.001 || !present && energy > 1e-10 {
					t.Fatalf("first part channel %s has energy %g, present=%v", channel, energy, present)
				}
			}
			for index, energy := range channelEnergy(t, output.Name(), "1.2") {
				if energy < 0.001 {
					t.Fatalf("second part lost channel %d: %g", index, energy)
				}
			}
		})
	}
}

func makeAudioPart(t *testing.T, path, layout string) {
	t.Helper()
	channels := controller.AudioChannelNames(layout)
	tone := strings.TrimSuffix(strings.Repeat("0.1*sin(2*PI*60*t)|", len(channels)), "|")
	command := exec.Command(toolPath(t, "ffmpeg"),
		"-v", "error", "-f", "lavfi", "-i", "color=blue:s=16x16:r=25:d=1",
		"-f", "lavfi", "-i", "aevalsrc="+tone+":s=48000:d=1:c="+layout,
		"-f", "lavfi", "-i", "sine=frequency=880:sample_rate=48000:d=1",
		"-map", "0:v", "-map", "1:a", "-map", "2:a", "-c:v", "ffv1", "-c:a", "ac3",
		"-metadata:s:a:0", "language=rus", "-metadata:s:a:1", "language=rus", path,
	)
	if output, err := command.CombinedOutput(); err != nil {
		t.Fatalf("create audio layout fixture: %v: %s", err, output)
	}
}

func packetHashes(t *testing.T, path, stream string) []string {
	t.Helper()
	command := exec.Command(toolPath(t, "ffprobe"),
		"-v", "error", "-i", path, "-select_streams", stream, "-show_packets",
		"-show_data_hash", "sha256", "-show_entries", "packet=data_hash", "-of", "json",
	)
	output, err := command.Output()
	if err != nil {
		t.Fatal(err)
	}
	var document struct {
		Packets []struct {
			Hash string `json:"data_hash"`
		} `json:"packets"`
	}
	if err := json.Unmarshal(output, &document); err != nil {
		t.Fatal(err)
	}
	hashes := make([]string, len(document.Packets))
	for index, packet := range document.Packets {
		hashes[index] = packet.Hash
	}
	return hashes
}

func channelEnergy(t *testing.T, path, timestamp string) []float64 {
	t.Helper()
	command := exec.Command(toolPath(t, "ffmpeg"), "-v", "error", "-ss", timestamp,
		"-i", path, "-t", "0.2", "-map", "0:a:0", "-f", "f32le", "-c:a", "pcm_f32le", "pipe:1")
	data, err := command.Output()
	if err != nil {
		t.Fatal(err)
	}
	const channels, sampleBytes = 6, 4
	if len(data) == 0 || len(data)%(channels*sampleBytes) != 0 {
		t.Fatalf("invalid decoded audio: %d bytes", len(data))
	}
	energy := make([]float64, channels)
	for offset := 0; offset < len(data); offset += sampleBytes {
		value := float64(math.Float32frombits(binary.LittleEndian.Uint32(data[offset:])))
		energy[(offset/sampleBytes)%channels] += value * value / float64(len(data)/(channels*sampleBytes))
	}
	return energy
}
