package repairradarr

import (
	"encoding/json"
	"testing"

	"github.com/booxter/nix-config/media-repair/contracts"
)

func TestMovieQuestionsRespectAvailableOperations(t *testing.T) {
	var movie contracts.RepairCaseV3
	if err := json.Unmarshal([]byte(`{
		"radarr":{"movie":{"runtime_minutes":90}},
		"files":[{"file_id":"a","path_components":["a.mkv"]},{"file_id":"b","path_components":["b.mkv"]}],
		"capabilities":[{"action":"manual_import_file_v1","file_id":"a"},{"action":"manual_import_file_v1","file_id":"b"}]
	}`), &movie); err != nil {
		t.Fatal(err)
	}
	if got := Question(movie, "ambiguous_file_selection", nil); got == nil || len(got.Choices) != 2 {
		t.Fatalf("file selection: %+v", got)
	}
	if got := Question(movie, "ambiguous_part_order", nil); got != nil {
		t.Fatalf("offered a join without a join operation: %+v", got)
	}
	if got := Question(movie, "runtime_mismatch", nil); got == nil || !got.AllowRuntime {
		t.Fatalf("runtime mismatch: %+v", got)
	}
	if got := Question(movie, "insufficient_evidence", []contracts.MissingEvidence{"movie_runtime", "media_probe"}); got != nil {
		t.Fatalf("offered to override missing technical evidence: %+v", got)
	}
}
