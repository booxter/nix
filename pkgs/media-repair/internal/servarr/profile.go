package servarr

import (
	"context"
	"fmt"

	"golift.io/starr"
)

type Profile struct {
	ID             int64
	UpgradeAllowed bool
	Items          []starr.Quality
	FormatItems    []struct {
		Name  string
		Score int
	}
	MinUpgradeFormatScore int
}

func ReadProfile(ctx context.Context, api ResourceReader, version string, id int64) (Profile, error) {
	var profile Profile
	request := starr.Request{URI: fmt.Sprintf("%s/qualityprofile/%d", version, id)}
	if err := api.GetInto(ctx, request, &profile); err != nil {
		return Profile{}, fmt.Errorf("read quality profile %d: %w", id, err)
	}
	if id <= 0 || profile.ID != id || len(profile.Items) == 0 {
		return Profile{}, fmt.Errorf("invalid quality profile for ID %d", id)
	}
	return profile, nil
}

// Both apps order groups from worst to best. Members of a group are peers,
// even if their individual quality IDs happen to sort differently.
func (p Profile) Rank(id int64) (rank int, allowed bool) {
	if id <= 0 {
		return 0, false
	}
	for index, group := range p.Items {
		if group.Quality != nil && group.Quality.ID == id {
			return index + 1, group.Allowed
		}
		for _, item := range group.Items {
			if item != nil && item.Quality != nil && item.Quality.ID == id {
				return index + 1, group.Allowed && item.Allowed
			}
		}
	}
	return 0, false
}
