package repairlidarr

import (
	"encoding/json"
	"testing"

	"github.com/booxter/nix-config/media-repair/lidarrcontracts"
)

func TestReleaseQuestionOffersOnlyImportableEditions(t *testing.T) {
	var album lidarrcontracts.Case
	if err := json.Unmarshal([]byte(`{
		"releases":[{"release_id":12,"title":"Album"},{"release_id":13,"title":"Other"}],
		"capabilities":[{"action":"import_missing_tracks_v1","capability_id":"cap","release_id":12}]
	}`), &album); err != nil {
		t.Fatal(err)
	}
	got := Question(album, "ambiguous_release")
	if got == nil || len(got.Choices) != 1 || got.Choices[0].Value != "12" {
		t.Fatalf("release question: %+v", got)
	}
}
