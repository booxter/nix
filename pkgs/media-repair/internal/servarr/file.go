package servarr

import (
	"time"

	"golift.io/starr"
)

// File IDs belong to the library, independently of download and workspace IDs.
type LibraryFile struct {
	ID          int64
	Size        int64
	Added       time.Time
	Quality     *starr.Quality
	Languages   []string
	AudioFormat string `json:",omitempty"`
}

func (file LibraryFile) QualityName() string {
	if file.Quality == nil || file.Quality.Quality == nil {
		return "unknown"
	}
	return file.Quality.Quality.Name
}
