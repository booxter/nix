package casebuilder

import (
	"fmt"
	"path/filepath"
	"strconv"
	"strings"

	"github.com/booxter/nix-config/media-repair/contracts"
	"github.com/booxter/nix-config/media-repair/internal/controller"
	"github.com/booxter/nix-config/media-repair/internal/repairartifact"
)

const (
	maximumStatusMessages = 32
	maximumMessageDetails = 16
	maximumHistoryEvents  = 32
)

func mapRadarr(
	observation Observation,
	downloadRef string,
	manualImports []manualImportMatch,
) (contracts.Radarr, error) {
	failure := observation.Queue
	includedStatuses := failure.StatusMessages
	if len(includedStatuses) > maximumStatusMessages {
		includedStatuses = includedStatuses[:maximumStatusMessages]
	}
	statusMessages := make([]contracts.StatusMessageElement, len(includedStatuses))
	for index, status := range includedStatuses {
		includedMessages := status.Messages
		if len(includedMessages) > maximumMessageDetails {
			includedMessages = includedMessages[:maximumMessageDetails]
		}
		statusMessages[index] = contracts.StatusMessageElement{
			EvidenceID:   opaqueID("evidence", "queue", strconv.FormatInt(failure.ID, 10), strconv.Itoa(index)),
			Title:        status.Title,
			Messages:     clone(includedMessages),
			MessageCount: int64(len(status.Messages)),
		}
	}

	// Radarr history arrives oldest first. Validate every event, but send
	// only the most recent ones that fit in the planner's repair case.
	count := min(len(observation.History), maximumHistoryEvents)
	first := len(observation.History) - count
	history := make([]contracts.HistoryElement, count)
	for index, event := range observation.History {
		if failure.MovieID == nil || event.MovieID != *failure.MovieID {
			return contracts.Radarr{}, fmt.Errorf("history event %d refers to another movie", event.ID)
		}
		if !strings.EqualFold(event.DownloadID, failure.DownloadID) {
			return contracts.Radarr{}, fmt.Errorf("history event %d refers to another download", event.ID)
		}
		if index < first {
			continue
		}
		history[index-first] = contracts.HistoryElement{
			EvidenceID:  opaqueID("evidence", "history", strconv.FormatInt(event.ID, 10)),
			EventType:   string(event.EventType),
			OccurredAt:  event.OccurredAt.UTC(),
			SourceTitle: event.SourceTitle,
			Quality:     qualityName(event.Quality),
			Languages:   languageNames(event.Languages),
		}
	}

	return contracts.Radarr{
		Failure: contracts.Failure{
			QueueID:               failure.ID,
			DownloadRef:           downloadRef,
			Title:                 failure.Title,
			ErrorMessage:          failure.ErrorMessage,
			Status:                string(failure.Status),
			TrackedDownloadStatus: string(failure.TrackedDownloadStatus),
			TrackedDownloadState:  string(failure.TrackedDownloadState),
			StatusMessages:        statusMessages,
			StatusMessageCount:    int64(len(failure.StatusMessages)),
		},
		Movie:         mapMovie(observation.Movie),
		History:       history,
		ManualImports: mapManualImports(manualImports),
	}, nil
}

func mapMovie(movie *controller.RadarrMovie) *contracts.MovieClass {
	if movie == nil {
		return nil
	}
	// Empty optional keywords are omitted when plans are persisted. Keep the
	// in-memory value consistent with the nil list read back from JSON.
	keywords := append([]string(nil), movie.Keywords...)
	return &contracts.MovieClass{
		RadarrID:        movie.ID,
		TmdbID:          movie.TMDBID,
		ImdbID:          movie.IMDbID,
		Title:           movie.Title,
		OriginalTitle:   movie.OriginalTitle,
		AlternateTitles: clone(movie.AlternateTitles),
		Keywords:        keywords,
		Year:            int64(movie.Year),
		RuntimeMinutes:  intToInt64(movie.RuntimeMinutes),
	}
}

type manualImportMatch struct {
	File         controller.InventoryFile
	AbsolutePath string
	Import       controller.RadarrManualImport
}

func matchManualImports(
	imports []controller.RadarrManualImport,
	inventoryFiles map[controller.FileID]controller.InventoryFile,
	paths map[controller.FileID]string,
) ([]manualImportMatch, error) {
	pathIDs := make(map[string]controller.FileID, len(paths))
	for fileID, path := range paths {
		if _, duplicate := pathIDs[path]; duplicate {
			return nil, fmt.Errorf("multiple inventory files use local path %q", path)
		}
		pathIDs[path] = fileID
	}
	matches := make([]manualImportMatch, 0, len(imports))
	seen := make(map[controller.FileID]struct{}, len(imports))
	for _, item := range imports {
		// Published outputs are not source evidence, even when Radarr lists them.
		if repairartifact.IsPublishedName(filepath.Base(item.Path)) {
			continue
		}
		fileID, ok := pathIDs[item.Path]
		if !ok {
			return nil, fmt.Errorf("manual import path does not match the inventory")
		}
		if _, duplicate := seen[fileID]; duplicate {
			return nil, fmt.Errorf("multiple manual imports refer to file %q", fileID)
		}
		seen[fileID] = struct{}{}
		if item.SizeBytes != inventoryFiles[fileID].Fingerprint.SizeBytes {
			return nil, fmt.Errorf("manual import size does not match file %q", fileID)
		}
		matches = append(matches, manualImportMatch{
			File: inventoryFiles[fileID], AbsolutePath: paths[fileID], Import: item,
		})
	}
	return matches, nil
}

func mapManualImports(matches []manualImportMatch) []contracts.ManualImportElement {
	mapped := make([]contracts.ManualImportElement, len(matches))
	for index, match := range matches {
		fileID := match.File.ID
		item := match.Import
		rejections := make([]contracts.RejectionElement, len(item.Rejections))
		for rejectionIndex, rejection := range item.Rejections {
			rejections[rejectionIndex] = contracts.RejectionElement{
				EvidenceID: opaqueID(
					"evidence", "manual_import", string(fileID), strconv.Itoa(rejectionIndex),
				),
				Type:   mapRejectionType(rejection.Type),
				Reason: rejection.Reason,
			}
		}
		mapped[index] = contracts.ManualImportElement{
			FileID:       string(fileID),
			Quality:      qualityName(item.Quality),
			Languages:    languageNames(item.Languages),
			ReleaseGroup: optionalText(item.ReleaseGroup),
			Rejections:   rejections,
		}
	}
	return mapped
}

func qualityName(quality *controller.RadarrQualityModel) *string {
	if quality == nil {
		return nil
	}
	return &quality.Quality.Name
}

func languageNames(languages []controller.RadarrLanguage) []string {
	names := make([]string, len(languages))
	for index, language := range languages {
		names[index] = language.Name
	}
	return names
}

func optionalText(value string) *string {
	if value == "" {
		return nil
	}
	return &value
}

func mapRejectionType(value controller.RadarrManualImportRejectionType) contracts.Type {
	switch strings.ToLower(string(value)) {
	case string(contracts.Permanent):
		return contracts.Permanent
	case string(contracts.Temporary):
		return contracts.Temporary
	default:
		return contracts.TypeUnknown
	}
}

func intToInt64(value *int) *int64 {
	if value == nil {
		return nil
	}
	converted := int64(*value)
	return &converted
}
