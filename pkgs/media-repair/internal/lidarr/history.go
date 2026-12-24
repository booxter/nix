package lidarr

import (
	"context"
	"fmt"
	"sort"
	"strconv"
	"strings"

	"github.com/booxter/nix-config/media-repair/internal/servarr"
	"golift.io/starr"
	starrLidarr "golift.io/starr/lidarr"
)

const trackFileImportedEvent = "trackFileImported"

type AlbumIdentity struct {
	AlbumID  int64
	ArtistID int64
}

type AlbumIdentityReader interface {
	RecoverAlbumIdentity(context.Context, string) (AlbumIdentity, bool, error)
}

func RecoverQueueIdentity(
	ctx context.Context,
	reader AlbumIdentityReader,
	queue QueueRecord,
) (QueueRecord, error) {
	if queue.AlbumID != nil && queue.ArtistID != nil {
		return queue, nil
	}
	identity, found, err := reader.RecoverAlbumIdentity(ctx, queue.DownloadID)
	if err != nil {
		return queue, err
	}
	if !found {
		return queue, nil
	}
	if queue.AlbumID != nil && *queue.AlbumID != identity.AlbumID {
		return queue, fmt.Errorf("recovered Lidarr album identity conflicts with queue")
	}
	if queue.ArtistID != nil && *queue.ArtistID != identity.ArtistID {
		return queue, fmt.Errorf("recovered Lidarr artist identity conflicts with queue")
	}
	queue.AlbumID = &identity.AlbumID
	queue.ArtistID = &identity.ArtistID
	return queue, nil
}

func (client *Client) RecoverAlbumIdentity(
	ctx context.Context,
	downloadID string,
) (AlbumIdentity, bool, error) {
	if downloadID == "" || downloadID != strings.TrimSpace(downloadID) ||
		strings.ContainsRune(downloadID, '\x00') {
		return AlbumIdentity{}, false, fmt.Errorf("Lidarr history download ID is invalid")
	}

	query := &starr.PageReq{SortKey: "date", SortDir: starr.SortDescend}
	query.Set("downloadId", downloadID)
	records, err := servarr.ReadHistory(ctx, client.api, "Lidarr", starrLidarr.APIver, query)
	if err != nil {
		return AlbumIdentity{}, false, err
	}

	var identities []AlbumIdentity
	for _, record := range records {
		if record.DownloadID != downloadID {
			return AlbumIdentity{}, false, fmt.Errorf("Lidarr history download ID does not match request")
		}
		if record.AlbumID > 0 && record.ArtistID > 0 {
			identities = append(identities, AlbumIdentity{AlbumID: record.AlbumID, ArtistID: record.ArtistID})
		}
	}
	return servarr.SelectHistoryIdentity(identities, func(identity AlbumIdentity) bool {
		return identity.AlbumID > 0 && identity.ArtistID > 0
	})
}

func (client *Client) ReadGrab(ctx context.Context, album AlbumIdentity, downloadID string) (*servarr.HistoryRecord, error) {
	if album.AlbumID <= 0 || album.ArtistID <= 0 || strings.TrimSpace(downloadID) == "" {
		return nil, fmt.Errorf("Lidarr grab requires an album, artist and download")
	}
	query := &starr.PageReq{SortKey: "date", SortDir: starr.SortDescend}
	query.Set("albumId", strconv.FormatInt(album.AlbumID, 10))
	query.Set("downloadId", downloadID)
	query.Set("eventType", strconv.Itoa(int(starrLidarr.FilterGrabbed)))
	records, err := servarr.ReadHistory(ctx, client.api, "Lidarr", starrLidarr.APIver, query)
	if err != nil {
		return nil, err
	}

	index := servarr.LatestGrabIndex(records, album.AlbumID, downloadID, func(record *servarr.HistoryRecord) servarr.HistoryKey {
		if record.ArtistID != album.ArtistID {
			return servarr.HistoryKey{}
		}
		return servarr.HistoryKey{
			ID: record.ID, SubjectID: record.AlbumID, DownloadID: record.DownloadID,
			EventType: record.EventType, OccurredAt: record.Date,
		}
	})
	if index < 0 || strings.TrimSpace(records[index].SourceTitle) == "" {
		return nil, nil
	}
	return records[index], nil
}

func (client *Client) ReadImportedTracks(
	ctx context.Context,
	albumID int64,
	downloadID string,
) ([]servarr.ImportedFile, error) {
	if albumID <= 0 || downloadID != strings.TrimSpace(downloadID) ||
		strings.ContainsRune(downloadID, '\x00') {
		return nil, fmt.Errorf("Lidarr imported-track history query is invalid")
	}
	query := &starr.PageReq{SortKey: "date", SortDir: starr.SortDescend}
	query.Set("albumId", strconv.FormatInt(albumID, 10))
	if downloadID != "" {
		query.Set("downloadId", downloadID)
	}
	query.Set("eventType", strconv.Itoa(int(starrLidarr.FilterTrackFileImported)))
	records, err := servarr.ReadHistory(ctx, client.api, "Lidarr", starrLidarr.APIver, query)
	if err != nil {
		return nil, err
	}

	var imports []servarr.ImportedFile
	for _, record := range records {
		if record.EventType != trackFileImportedEvent || record.AlbumID != albumID ||
			(downloadID != "" && record.DownloadID != downloadID) {
			continue
		}
		if record.ArtistID <= 0 || record.TrackID <= 0 ||
			record.Data.DroppedPath == "" || record.Data.ImportedPath == "" {
			return nil, fmt.Errorf("Lidarr imported-track history record %d is incomplete", record.ID)
		}
		// Older history can omit the ID. Such a record cannot prove a replacement.
		fileID, err := strconv.ParseInt(record.Data.FileID, 10, 64)
		if err != nil {
			fileID = 0
		}
		imports = append(imports, servarr.ImportedFile{
			TrackFileID: fileID,
			HistoryID:   record.ID, AlbumID: record.AlbumID, ArtistID: record.ArtistID,
			TrackID: record.TrackID, DownloadID: record.DownloadID,
			DroppedPath: record.Data.DroppedPath, ImportedPath: record.Data.ImportedPath,
			OccurredAt: record.Date.UTC(),
		})
	}
	sort.Slice(imports, func(i, j int) bool { return imports[i].HistoryID < imports[j].HistoryID })
	return imports, nil
}
