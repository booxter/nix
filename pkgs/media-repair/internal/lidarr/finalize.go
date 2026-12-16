package lidarr

import (
	"context"
	"fmt"

	"github.com/booxter/nix-config/media-repair/internal/queuefinalize"
)

type FinalizationReader interface {
	AlbumIdentityReader
	ReadAlbum(context.Context, int64) (Album, error)
	ReadReleaseTracks(context.Context, int64, int64) ([]Track, error)
}

func FinalizationCandidates(
	ctx context.Context,
	reader FinalizationReader,
	records []QueueRecord,
) ([]queuefinalize.Entry, error) {
	if reader == nil {
		return nil, fmt.Errorf("Lidarr finalization reader is required")
	}
	records, err := recoverFinalizationIdentities(ctx, reader, records)
	if err != nil {
		return nil, fmt.Errorf("recover Lidarr queue identities for finalization: %w", err)
	}
	complete := make(map[int64]bool)
	checked := make(map[int64]bool)
	result := make([]queuefinalize.Entry, 0)
	for _, record := range records {
		entry := FinalizationEntry(record)
		if !entry.Eligible() || record.AlbumID == nil || record.ArtistID == nil {
			continue
		}
		if !checked[*record.AlbumID] {
			complete[*record.AlbumID], err = monitoredReleaseComplete(ctx, reader, *record.AlbumID)
			if err != nil {
				return nil, fmt.Errorf("inspect Lidarr album %d for finalization: %w", *record.AlbumID, err)
			}
			checked[*record.AlbumID] = true
		}
		if complete[*record.AlbumID] {
			result = append(result, entry)
		}
	}
	return result, nil
}

func recoverFinalizationIdentities(
	ctx context.Context,
	reader AlbumIdentityReader,
	records []QueueRecord,
) ([]QueueRecord, error) {
	records = append([]QueueRecord(nil), records...)
	for index, record := range records {
		if record.AlbumID != nil && record.ArtistID != nil {
			continue
		}
		if record.ID <= 0 || record.DownloadID == "" || record.Status != "completed" ||
			record.TrackedDownloadStatus != "warning" {
			continue
		}
		recovered, recoverErr := RecoverQueueIdentity(ctx, reader, record)
		if recoverErr != nil {
			return nil, fmt.Errorf("recover Lidarr queue %d identity: %w", record.ID, recoverErr)
		}
		records[index] = recovered
	}
	return records, nil
}

func FinalizationEntry(record QueueRecord) queuefinalize.Entry {
	subjectID := int64(0)
	if record.AlbumID != nil && record.ArtistID != nil {
		subjectID = *record.AlbumID
	}
	return queuefinalize.Entry{
		Protocol: string(record.Protocol), DownloadClient: record.DownloadClient,
		QueueID: record.ID, DownloadID: record.DownloadID, SubjectID: subjectID,
		Status: string(record.Status), TrackedDownloadStatus: string(record.TrackedDownloadStatus),
	}
}

func monitoredReleaseComplete(
	ctx context.Context,
	reader FinalizationReader,
	albumID int64,
) (bool, error) {
	album, err := reader.ReadAlbum(ctx, albumID)
	if err != nil {
		return false, err
	}
	if !album.Monitored {
		return false, nil
	}
	var monitored *Release
	for index := range album.Releases {
		release := &album.Releases[index]
		if !release.Monitored {
			continue
		}
		if monitored != nil {
			return false, nil
		}
		monitored = release
	}
	if monitored == nil {
		return false, nil
	}
	tracks, err := reader.ReadReleaseTracks(ctx, album.ID, monitored.ID)
	if err != nil {
		return false, err
	}
	if len(tracks) != monitored.TrackCount {
		return false, nil
	}
	for _, track := range tracks {
		if !track.HasFile || track.TrackFileID <= 0 {
			return false, nil
		}
	}
	return true, nil
}
