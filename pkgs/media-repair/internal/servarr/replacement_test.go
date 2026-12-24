package servarr

import (
	"encoding/json"
	"testing"

	"golift.io/starr"
)

func TestReplacement(t *testing.T) {
	var profile Profile
	err := json.Unmarshal([]byte(`{
		"upgradeAllowed":true,
		"items":[{"quality":{"id":9},"allowed":true},{"quality":{"id":3},"allowed":true}],
		"formatItems":[{"name":"Prefer with English","score":50},{"name":"Prefer with Russian","score":17}]
	}`), &profile)
	if err != nil {
		t.Fatal(err)
	}
	quality := func(id, revision int64) *starr.Quality {
		return &starr.Quality{Quality: &starr.BaseQuality{ID: id}, Revision: &starr.QualityRevision{Version: revision}}
	}
	english := []string{"English"}
	gain, err := profile.AudioGain(english, []string{"English", "Russian"})
	if err != nil || gain != 17 {
		t.Fatalf("preferred language gain: %d, %v", gain, err)
	}
	if _, err := profile.AudioGain(english, []string{"Russian"}); err == nil {
		t.Fatal("dropping a preferred track was allowed")
	}
	for _, test := range []struct {
		name      string
		old, next *starr.Quality
		audio     int
		allow     bool
	}{
		{"higher group", quality(9, 1), quality(3, 1), 0, true},
		{"lower group", quality(3, 1), quality(9, 1), gain, false},
		{"same", quality(3, 1), quality(3, 1), 0, false},
		{"preferred audio", quality(3, 1), quality(3, 1), gain, true},
		{"older revision", quality(3, 2), quality(3, 1), gain, false},
		{"new revision", quality(3, 1), quality(3, 2), 0, true},
		{"unknown", quality(3, 1), quality(77, 1), gain, false},
	} {
		t.Run(test.name, func(t *testing.T) {
			r := Replacement{Current: LibraryFile{ID: 1, Quality: test.old}, Candidate: test.next, PreferredAudioGain: test.audio}
			if err := r.Check(profile); (err == nil) != test.allow {
				t.Fatalf("allowed=%v, error=%v", test.allow, err)
			}
		})
	}
}
