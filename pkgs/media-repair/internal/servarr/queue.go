package servarr

import (
	"context"
	"fmt"
)

const (
	PageSize       = 250
	MaximumRecords = 10_000
	maximumPages   = 100
)

type Page[Record any] struct {
	Number       int      `json:"page"`
	Size         int      `json:"pageSize"`
	TotalRecords int      `json:"totalRecords"`
	Records      []Record `json:"records"`
}

// The client can report completion while the queue still lists bytes to download.
func DownloadComplete(status string, remainingBytes float64) bool {
	return status == "completed" && remainingBytes == 0
}

// Count actual records because a server can return fewer than the requested
// page size. Never treat a changing or truncated snapshot as complete.
func ReadPages[Record any](
	ctx context.Context,
	resource string,
	readPage func(context.Context, int, int) (Page[Record], error),
) ([]Record, error) {
	var records []Record
	total := -1
	for number := 1; number <= maximumPages; number++ {
		page, err := readPage(ctx, number, PageSize)
		if err != nil {
			return nil, err
		}
		if page.Number != number {
			return nil, fmt.Errorf("%s requested page %d but received page %d", resource, number, page.Number)
		}
		if page.Size <= 0 || page.Size > PageSize || len(page.Records) > page.Size {
			return nil, fmt.Errorf("%s page %d has invalid page size %d", resource, number, page.Size)
		}
		if page.TotalRecords < 0 || page.TotalRecords > MaximumRecords {
			return nil, fmt.Errorf("%s page %d has invalid total %d", resource, number, page.TotalRecords)
		}
		if total >= 0 && page.TotalRecords != total {
			return nil, fmt.Errorf("%s total changed from %d to %d while reading page %d", resource, total, page.TotalRecords, number)
		}
		total = page.TotalRecords
		records = append(records, page.Records...)
		if len(records) == total {
			return records, nil
		}
		if len(records) > total {
			return nil, fmt.Errorf("%s returned %d records for a reported total of %d", resource, len(records), total)
		}
		if len(page.Records) == 0 {
			return nil, fmt.Errorf("%s page %d was empty before the reported total of %d", resource, number, total)
		}
	}
	return nil, fmt.Errorf("%s exceeds %d pages", resource, maximumPages)
}
