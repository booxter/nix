package servarr

import "time"

type ImportReceipt struct {
	Files []ImportedFile `json:"files"`
}

// Each file is one confirmed import from service history. Its library paths
// belong in the receipt and must stay out of the case sent to the planner.
type ImportedFile struct {
	HistoryID    int64     `json:"historyId"`
	DownloadID   string    `json:"downloadId"`
	DroppedPath  string    `json:"droppedPath"`
	ImportedPath string    `json:"importedPath"`
	OccurredAt   time.Time `json:"occurredAt"`

	MovieID     int64 `json:"movieId,omitempty"`
	MovieFileID int64 `json:"movieFileId,omitempty"`
	ArtistID    int64 `json:"artistId,omitempty"`
	AlbumID     int64 `json:"albumId,omitempty"`
	TrackID     int64 `json:"trackId,omitempty"`
	TrackFileID int64 `json:"trackFileId,omitempty"`
}

// Record the last history ID before submission so older imports cannot confirm this attempt.
func HighestHistoryID(files []ImportedFile) int64 {
	var highest int64
	for _, file := range files {
		highest = max(highest, file.HistoryID)
	}
	return highest
}
