package radarr

import (
	"context"
	"fmt"
	"sort"
	"strconv"
	"strings"

	"github.com/booxter/nix-config/media-repair/internal/controller"
	"github.com/booxter/nix-config/media-repair/internal/servarr"
	"golift.io/starr"
	starrRadarr "golift.io/starr/radarr"
)

const (
	historyPageSize       = servarr.PageSize
	maximumHistoryRecords = servarr.MaximumRecords
)

var _ controller.RadarrHistoryReader = (*Client)(nil)

func (client *Client) ReadHistory(
	ctx context.Context,
	movieID int64,
	downloadID string,
) ([]controller.RadarrHistoryEvent, error) {
	if movieID <= 0 {
		return nil, fmt.Errorf("Radarr movie ID must be positive")
	}
	rawRecords, err := client.readHistoryRecords(ctx, movieID, downloadID)
	if err != nil {
		return nil, err
	}
	records := make([]controller.RadarrHistoryEvent, len(rawRecords))
	for index, record := range rawRecords {
		mapped, err := mapHistoryRecord(record)
		if err != nil {
			return nil, fmt.Errorf("Radarr history record %d: %w", index, err)
		}
		records[index] = mapped
	}
	return records, nil
}

func (client *Client) RecoverMovieID(
	ctx context.Context,
	downloadID string,
) (int64, bool, error) {
	records, err := client.readHistoryRecords(ctx, 0, downloadID)
	if err != nil {
		return 0, false, err
	}
	identities := make([]int64, len(records))
	for index, record := range records {
		identities[index] = record.MovieID
	}
	movieID, found, err := servarr.SelectHistoryIdentity(
		identities,
		func(identity int64) bool { return identity > 0 },
	)
	if err != nil {
		return 0, false, fmt.Errorf("select Radarr history movie ID: %w", err)
	}
	return movieID, found, nil
}

func (client *Client) readHistoryRecords(
	ctx context.Context,
	movieID int64,
	downloadID string,
) ([]*servarr.HistoryRecord, error) {
	if err := validateHistoryQuery(movieID, downloadID); err != nil {
		return nil, err
	}
	query := &starr.PageReq{SortKey: "date", SortDir: starr.SortAscend}
	if movieID > 0 {
		query.Set("movieIds", strconv.FormatInt(movieID, 10))
	}
	query.Set("downloadId", downloadID)
	query.Set("includeMovie", "false")
	records, err := servarr.ReadHistory(ctx, client.api, "Radarr", starrRadarr.APIver, query)
	if err != nil {
		return nil, err
	}
	for _, record := range records {
		if record.MovieID <= 0 {
			return nil, fmt.Errorf("record movie ID must be positive")
		}
		if movieID > 0 && record.MovieID != movieID {
			return nil, fmt.Errorf("record movie ID %d does not match requested ID %d", record.MovieID, movieID)
		}
		if record.DownloadID != downloadID {
			return nil, fmt.Errorf("record download ID does not match request")
		}
	}
	sort.Slice(records, func(i, j int) bool {
		if records[i].Date.Equal(records[j].Date) {
			return records[i].ID < records[j].ID
		}
		return records[i].Date.Before(records[j].Date)
	})
	return records, nil
}

func validateHistoryQuery(movieID int64, downloadID string) error {
	if movieID < 0 {
		return fmt.Errorf("Radarr movie ID must not be negative")
	}
	if downloadID == "" || strings.TrimSpace(downloadID) != downloadID ||
		strings.ContainsRune(downloadID, '\x00') {
		return fmt.Errorf("Radarr download ID is invalid")
	}
	return nil
}

func mapHistoryRecord(
	record *servarr.HistoryRecord,
) (controller.RadarrHistoryEvent, error) {
	if strings.TrimSpace(record.SourceTitle) == "" {
		return controller.RadarrHistoryEvent{}, fmt.Errorf("record source title is missing")
	}

	languages, err := mapLanguages(record.Languages)
	if err != nil {
		return controller.RadarrHistoryEvent{}, fmt.Errorf("record %w", err)
	}

	return controller.RadarrHistoryEvent{
		ReleaseSource: record.Data.ReleaseSource,
		ID:            record.ID,
		MovieID:       record.MovieID,
		DownloadID:    record.DownloadID,
		EventType:     controller.RadarrHistoryEventType(record.EventType),
		OccurredAt:    record.Date.UTC(),
		SourceTitle:   record.SourceTitle,
		Quality:       mapQuality(record.Quality),
		Languages:     languages,
	}, nil
}
