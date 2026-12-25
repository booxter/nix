package repairui

import (
	"strings"
	"testing"

	"github.com/booxter/nix-config/media-repair/internal/jobs"
)

func TestSavedReplacementExplainsOnlySelectedFile(t *testing.T) {
	job := jobs.Job{
		State:  jobs.Blocked,
		Reason: "Replacement blocked: Remux-1080p → Remux-1080p: audio languages are unknown",
		Plan:   []byte(`{"action":"manual_import_file_v1","file_id":"movie"}`),
		Evidence: []byte(`{"Snapshot":{"Observation":{
			"Movie":{"ID":1,"HasFile":true,"File":{"Languages":["English"],"Quality":{"quality":{"name":"Remux-1080p"}}}},
			"Queue":{"DownloadID":"same"},
			"History":[{"MovieID":1,"EventType":"grabbed","DownloadID":"same","Languages":[{"Name":"Russian"}]}],
			"Probes":[
				{"FileID":"extra","Outcome":{"Evidence":{"Streams":[{"Kind":"audio"}]}}},
				{"FileID":"movie","Outcome":{"Evidence":{"Streams":[
					{"Kind":"audio","CodecName":"dts","Profile":"DTS-HD MA","Channels":6},
					{"Kind":"audio","CodecName":"ac3","ChannelLayout":"stereo"}
				]}}}
			]
		}}}`),
	}
	message := present(job).Explanation
	if !strings.Contains(message, "2 tracks without language tags") ||
		!strings.Contains(message, "DTS-HD MA (6 ch), AC3 stereo") ||
		!strings.Contains(message, "Radarr expected Russian") || strings.Contains(message, "points") {
		t.Fatalf("saved block: %s", message)
	}
	job.Plan = []byte(`{"action":"join_parts_v1"}`)
	if !strings.Contains(present(job).Explanation, "audio languages are unknown") {
		t.Fatal("inferred output languages from a join input")
	}
}

func TestReplacementExplanation(t *testing.T) {
	job := jobs.Job{State: jobs.Blocked, Reason: "Replacement blocked: FLAC → MP3: lower quality"}
	view := present(job)
	if view.Status != "Kept existing file" || view.Explanation != "FLAC → MP3: lower quality" {
		t.Fatalf("unexpected explanation: %s %s", view.Status, view.Explanation)
	}
	job.Evidence = []byte(`{"bindings":[{"comparison":"Track 1: MP3 → FLAC","path":"/private/file"}]}`)
	if rows := comparisons(job); len(rows) != 1 || rows[0] != "Track 1: MP3 → FLAC" {
		t.Fatalf("comparisons = %v", rows)
	}
}
