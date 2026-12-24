package lidarrrepair

import (
	"context"
	"fmt"
	"slices"
	"strings"

	"github.com/booxter/nix-config/media-repair/contracts"
	"github.com/booxter/nix-config/media-repair/internal/lidarr"
	"github.com/booxter/nix-config/media-repair/internal/pipeline"
	"github.com/booxter/nix-config/media-repair/internal/servarr"
)

var albumCollectors = pipeline.Collectors[collectionInput, albumFacts]{
	collectCatalog,
	collectGrab,
	collectManualImports,
}

type collectionInput struct {
	client      Lidarr
	album       lidarr.AlbumIdentity
	downloadID  string
	importQuery lidarr.ManualImportQuery
}

type albumFacts struct {
	files   map[int64]servarr.LibraryFile
	profile servarr.Profile
	history *servarr.HistoryRecord
	grab    *contracts.Grab
	album   lidarr.Album
	tracks  []lidarr.Track
	imports []lidarr.ManualImport
}

type addFact = pipeline.AddFact[albumFacts]

// Lidarr lists tracks by release. Read every release so the planner sees
// which tracks are missing from each edition of the album.
func collectCatalog(ctx context.Context, in collectionInput) (addFact, error) {
	album, err := in.client.ReadAlbum(ctx, in.album.AlbumID)
	if err != nil {
		return nil, fmt.Errorf("read album: %w", err)
	}

	var tracks []lidarr.Track
	for _, release := range album.Releases {
		releaseTracks, err := in.client.ReadReleaseTracks(ctx, album.ID, release.ID)
		if err != nil {
			return nil, fmt.Errorf("read release %d tracks: %w", release.ID, err)
		}
		tracks = append(tracks, releaseTracks...)
	}
	var files map[int64]servarr.LibraryFile
	var profile servarr.Profile
	if album.ProfileID > 0 && slices.ContainsFunc(tracks, func(t lidarr.Track) bool { return t.HasFile }) {
		files, err = in.client.ReadTrackFiles(ctx, album.ID)
		if err != nil {
			return nil, err
		}
		profile, err = in.client.ReadProfile(ctx, album.ProfileID)
		if err != nil {
			return nil, err
		}
	}
	return func(facts *albumFacts) {
		facts.files = files
		facts.profile = profile
		facts.album = album
		facts.tracks = tracks
	}, nil
}

func collectGrab(ctx context.Context, in collectionInput) (addFact, error) {
	record, err := in.client.ReadGrab(ctx, in.album, in.downloadID)
	if err != nil {
		return nil, fmt.Errorf("read album grab: %w", err)
	}
	return func(facts *albumFacts) {
		if record == nil {
			return
		}
		var quality *string
		if record.Quality != nil && record.Quality.Quality != nil && strings.TrimSpace(record.Quality.Quality.Name) != "" {
			quality = &record.Quality.Quality.Name
		}
		facts.grab = contracts.NewGrab(record.SourceTitle, quality, nil)
		facts.history = record
	}, nil
}

func collectManualImports(ctx context.Context, in collectionInput) (addFact, error) {
	imports, err := in.client.ReadManualImports(ctx, in.importQuery)
	if err != nil {
		return nil, fmt.Errorf("read manual imports: %w", err)
	}
	return func(facts *albumFacts) { facts.imports = imports }, nil
}
