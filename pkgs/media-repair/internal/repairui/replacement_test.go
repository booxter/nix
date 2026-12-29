package repairui

import (
	"testing"

	"github.com/booxter/nix-config/media-repair/internal/jobs"
)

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
