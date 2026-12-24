package servarr

import (
	"encoding/json"
	"testing"
)

func TestQualityOrder(t *testing.T) {
	var profile Profile
	err := json.Unmarshal([]byte(`{"items":[
	    {"quality":{"id":21},"allowed":false},
	    {"allowed":true,"items":[
	        {"quality":{"id":4},"allowed":true},
	        {"quality":{"id":6},"allowed":true}
	    ]}
	]}`), &profile)
	if err != nil {
		t.Fatal(err)
	}
	low, permitted := profile.Rank(21)
	first, allowed := profile.Rank(4)
	second, _ := profile.Rank(6)
	unknown, _ := profile.Rank(999)
	if permitted || !allowed || first != second || low >= first || unknown != 0 {
		t.Fatal("profile ordering, grouping or eligibility lost")
	}
}
