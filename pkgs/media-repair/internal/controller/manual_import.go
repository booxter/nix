package controller

import (
	"strings"

	"github.com/booxter/nix-config/media-repair/internal/servarr"
)

type RadarrImportMode string

const (
	RadarrImportModeCopy      RadarrImportMode       = "copy"
	RadarrHistoryEventGrabbed RadarrHistoryEventType = "grabbed"
)

// RadarrManualImportCommandFile is the exact per-file payload retained by the
// controller. It is never sent to the planner.
type RadarrManualImportCommandFile struct {
	Path         string
	FolderName   string
	Quality      RadarrQualityModel
	Languages    []RadarrLanguage
	ReleaseGroup string
	IndexerFlags int64
	DownloadID   string
	MovieID      int64
}

type RadarrManualImportCommand struct {
	PreviousFileID int64 `json:",omitempty"`
	ImportMode     RadarrImportMode
	File           RadarrManualImportCommandFile
}

func (command RadarrManualImportCommand) Complete() bool {
	return command.ImportMode == RadarrImportModeCopy &&
		usableOutputPath(command.File.Path) &&
		(command.File.FolderName == "" || completeText(command.File.FolderName)) &&
		completeText(command.File.Quality.Quality.Name) &&
		validLanguages(command.File.Languages) &&
		(command.File.ReleaseGroup == "" || completeText(command.File.ReleaseGroup)) &&
		completeText(command.File.DownloadID) &&
		command.File.MovieID > 0
}

// RadarrManualImportBinding gives an opaque file choice one fixed meaning for
// later decision validation and execution.
type RadarrManualImportBinding struct {
	FileID              FileID
	ExpectedFingerprint FileFingerprint
	ImportMode          RadarrImportMode
	File                RadarrManualImportCommandFile
}

// Complete reports whether the binding contains everything needed to submit
// the controller-selected file to Radarr without filling fields later.
func (binding RadarrManualImportBinding) Complete() bool {
	return binding.FileID != "" &&
		binding.ExpectedFingerprint.SizeBytes > 0 &&
		(RadarrManualImportCommand{
			ImportMode: binding.ImportMode,
			File:       binding.File,
		}).Complete()
}

// BindRadarrManualImportFile returns a binding only when the controller can
// construct the complete, source-preserving Radarr command in advance. Media
// interpretation remains the planner's job, so probe and runtime evidence are
// intentionally not inputs to this function.
func BindRadarrManualImportFile(
	file InventoryFile,
	absolutePath string,
	manualImport RadarrManualImport,
	history []RadarrHistoryEvent,
) (RadarrManualImportBinding, bool) {
	assessment := classifyMediaFile(file)
	if !assessment.ProbeCandidate() || isRawDiscPath(file.PathComponents) ||
		manualImport.Path != absolutePath ||
		manualImport.SizeBytes != file.Fingerprint.SizeBytes {
		return RadarrManualImportBinding{}, false
	}

	quality := cloneRadarrQuality(manualImport.Quality)
	languages := cloneRadarrLanguages(manualImport.Languages)
	if quality == nil {
		grab := LatestMatchingGrab(history, manualImport.MovieID, manualImport.DownloadID)
		if grab != nil {
			quality = cloneRadarrQuality(grab.Quality)
			if len(languages) == 0 {
				languages = cloneRadarrLanguages(grab.Languages)
			}
		}
	}
	if quality == nil || !completeText(quality.Quality.Name) || !validLanguages(languages) {
		return RadarrManualImportBinding{}, false
	}

	binding := RadarrManualImportBinding{
		FileID:              file.ID,
		ExpectedFingerprint: file.Fingerprint,
		ImportMode:          RadarrImportModeCopy,
		File: RadarrManualImportCommandFile{
			Path:         manualImport.Path,
			FolderName:   manualImport.FolderName,
			Quality:      *quality,
			Languages:    languages,
			ReleaseGroup: manualImport.ReleaseGroup,
			IndexerFlags: manualImport.IndexerFlags,
			DownloadID:   manualImport.DownloadID,
			MovieID:      manualImport.MovieID,
		},
	}
	return binding, binding.Complete()
}

func BuildRadarrPublishedFileImport(
	path string,
	movieID int64,
	downloadID string,
	history []RadarrHistoryEvent,
) (RadarrManualImportCommand, bool) {
	grab := LatestMatchingGrab(history, movieID, downloadID)
	if grab == nil || grab.Quality == nil {
		return RadarrManualImportCommand{}, false
	}
	command := RadarrManualImportCommand{
		ImportMode: RadarrImportModeCopy,
		File: RadarrManualImportCommandFile{
			Path:       path,
			Quality:    *cloneRadarrQuality(grab.Quality),
			Languages:  cloneRadarrLanguages(grab.Languages),
			DownloadID: downloadID,
			MovieID:    movieID,
		},
	}
	return command, command.Complete()
}

func LatestMatchingGrab(history []RadarrHistoryEvent, movieID int64, downloadID string) *RadarrHistoryEvent {
	index := servarr.LatestGrabIndex(history, movieID, downloadID, func(event RadarrHistoryEvent) servarr.HistoryKey {
		return servarr.HistoryKey{
			ID: event.ID, SubjectID: event.MovieID, DownloadID: event.DownloadID,
			EventType: string(event.EventType), OccurredAt: event.OccurredAt,
		}
	})
	if index < 0 {
		return nil
	}
	return &history[index]
}

func cloneRadarrQuality(quality *RadarrQualityModel) *RadarrQualityModel {
	if quality == nil {
		return nil
	}
	cloned := *quality
	if quality.Revision != nil {
		revision := *quality.Revision
		cloned.Revision = &revision
	}
	return &cloned
}

func cloneRadarrLanguages(languages []RadarrLanguage) []RadarrLanguage {
	cloned := make([]RadarrLanguage, len(languages))
	copy(cloned, languages)
	return cloned
}

func validLanguages(languages []RadarrLanguage) bool {
	for _, language := range languages {
		if !completeText(language.Name) {
			return false
		}
	}
	return true
}

func completeText(value string) bool {
	return value != "" && strings.TrimSpace(value) == value
}
