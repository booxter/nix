package servarr

import (
	"time"

	"golift.io/starr"
)

// File IDs belong to the library, independently of download and workspace IDs.
type LibraryFile struct {
	ID        int64
	Size      int64
	Added     time.Time
	Quality   *starr.Quality
	Languages []string
}
