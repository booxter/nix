package controller

import (
	"reflect"
	"testing"
	"time"
)

func TestBindRadarrManualImportFile(t *testing.T) {
	t.Parallel()

	file, path, manualImport := manualImportBindingFixture()
	binding, ok := BindRadarrManualImportFile(file, path, manualImport, nil)
	if !ok {
		t.Fatal("complete manual import was not bound")
	}
	want := RadarrManualImportBinding{
		FileID:              file.ID,
		ExpectedFingerprint: file.Fingerprint,
		ImportMode:          RadarrImportModeCopy,
		File: RadarrManualImportCommandFile{
			Path:         path,
			FolderName:   "Example.Movie.2026",
			Quality:      *manualImport.Quality,
			Languages:    []RadarrLanguage{{ID: 1, Name: "English"}},
			ReleaseGroup: "GROUP",
			IndexerFlags: 4,
			DownloadID:   "ABCDEF0123456789",
			MovieID:      42,
		},
	}
	if !reflect.DeepEqual(binding, want) {
		t.Fatalf("binding = %#v, want %#v", binding, want)
	}

	manualImport.Quality.Quality.Name = "changed"
	manualImport.Quality.Revision.Version = 99
	manualImport.Languages[0].Name = "changed"
	if binding.File.Quality.Quality.Name != "Bluray-1080p" ||
		binding.File.Quality.Revision.Version != 2 ||
		binding.File.Languages[0].Name != "English" {
		t.Fatalf("binding changed with its input: %#v", binding)
	}
}

func TestLatestGrabMatchesDownloadAndMovieAcrossTimestampTies(t *testing.T) {
	at := time.Now()
	events := []RadarrHistoryEvent{
		{ID: 2, MovieID: 42, DownloadID: "ABC", EventType: "grabbed", OccurredAt: at},
		{ID: 1, MovieID: 42, DownloadID: "ABC", EventType: "grabbed", OccurredAt: at},
		{ID: 3, MovieID: 42, DownloadID: "ABC", EventType: "downloadIgnored", OccurredAt: at},
		{ID: 4, MovieID: 43, DownloadID: "ABC", EventType: "grabbed", OccurredAt: at},
		{ID: 5, MovieID: 42, DownloadID: "DEF", EventType: "grabbed", OccurredAt: at},
	}
	if grab := LatestMatchingGrab(events, 42, "abc"); grab == nil || grab.ID != 2 {
		t.Fatalf("wrong release selected: %+v", grab)
	}
}

func TestBindRadarrManualImportFileUsesLatestGrabMetadata(t *testing.T) {
	t.Parallel()

	file, path, manualImport := manualImportBindingFixture()
	// Radarr does not provide a folder name when the download itself is one file.
	manualImport.FolderName = ""
	manualImport.Quality = nil
	manualImport.Languages = nil
	olderQuality := bindingQuality(3, "WEBDL-1080p")
	newerQuality := bindingQuality(7, "Bluray-1080p")
	history := []RadarrHistoryEvent{
		{
			ID: 10, MovieID: 42, DownloadID: "abcdef0123456789",
			EventType:  RadarrHistoryEventGrabbed,
			OccurredAt: time.Date(2026, 9, 6, 12, 0, 0, 0, time.UTC),
			Quality:    olderQuality,
			Languages:  []RadarrLanguage{{ID: 2, Name: "French"}},
		},
		{
			ID: 11, MovieID: 42, DownloadID: "ABCDEF0123456789",
			EventType:  RadarrHistoryEventGrabbed,
			OccurredAt: time.Date(2026, 9, 6, 13, 0, 0, 0, time.UTC),
			Quality:    newerQuality,
			Languages:  []RadarrLanguage{{ID: 1, Name: "English"}},
		},
	}

	binding, ok := BindRadarrManualImportFile(file, path, manualImport, history)
	if !ok {
		t.Fatal("manual import was not completed from grab history")
	}
	if binding.File.FolderName != "" ||
		!reflect.DeepEqual(binding.File.Quality, *newerQuality) ||
		!reflect.DeepEqual(binding.File.Languages, history[1].Languages) {
		t.Fatalf("bound metadata = %#v", binding.File)
	}
}

func TestBindRadarrManualImportFileAllowsEmptyOptionalMetadata(t *testing.T) {
	t.Parallel()

	file, path, manualImport := manualImportBindingFixture()
	manualImport.Languages = nil
	manualImport.ReleaseGroup = ""

	binding, ok := BindRadarrManualImportFile(file, path, manualImport, nil)
	if !ok {
		t.Fatal("empty optional metadata prevented binding")
	}
	if binding.File.Languages == nil || len(binding.File.Languages) != 0 ||
		binding.File.ReleaseGroup != "" {
		t.Fatalf("optional metadata = %#v", binding.File)
	}
}

func TestBindRadarrManualImportFileRejectsIncompleteBindings(t *testing.T) {
	t.Parallel()

	tests := []struct {
		name   string
		mutate func(*InventoryFile, *string, *RadarrManualImport)
	}{
		{
			name: "missing file ID",
			mutate: func(file *InventoryFile, _ *string, _ *RadarrManualImport) {
				file.ID = ""
			},
		},
		{
			name: "unwanted torrent file",
			mutate: func(file *InventoryFile, _ *string, _ *RadarrManualImport) {
				file.DownloadFile.Selected = false
			},
		},
		{
			name: "incomplete torrent file",
			mutate: func(file *InventoryFile, _ *string, _ *RadarrManualImport) {
				file.DownloadFile.BytesCompleted--
			},
		},
		{
			name: "unsupported extension",
			mutate: func(file *InventoryFile, _ *string, _ *RadarrManualImport) {
				file.PathComponents = []string{"Movie.txt"}
			},
		},
		{
			name: "raw disc tree",
			mutate: func(file *InventoryFile, _ *string, _ *RadarrManualImport) {
				file.PathComponents = []string{"BDMV", "STREAM", "00000.m2ts"}
			},
		},
		{
			name: "path mismatch",
			mutate: func(_ *InventoryFile, path *string, _ *RadarrManualImport) {
				*path += ".different"
			},
		},
		{
			name: "size mismatch",
			mutate: func(_ *InventoryFile, _ *string, manualImport *RadarrManualImport) {
				manualImport.SizeBytes++
			},
		},
		{
			name: "missing movie ID",
			mutate: func(_ *InventoryFile, _ *string, manualImport *RadarrManualImport) {
				manualImport.MovieID = 0
			},
		},
		{
			name: "invalid folder name",
			mutate: func(_ *InventoryFile, _ *string, manualImport *RadarrManualImport) {
				manualImport.FolderName = " "
			},
		},
		{
			name: "missing download ID",
			mutate: func(_ *InventoryFile, _ *string, manualImport *RadarrManualImport) {
				manualImport.DownloadID = ""
			},
		},
		{
			name: "missing quality",
			mutate: func(_ *InventoryFile, _ *string, manualImport *RadarrManualImport) {
				manualImport.Quality = nil
			},
		},
		{
			name: "invalid release group",
			mutate: func(_ *InventoryFile, _ *string, manualImport *RadarrManualImport) {
				manualImport.ReleaseGroup = " "
			},
		},
		{
			name: "invalid language",
			mutate: func(_ *InventoryFile, _ *string, manualImport *RadarrManualImport) {
				manualImport.Languages[0].Name = " "
			},
		},
	}

	for _, test := range tests {
		t.Run(test.name, func(t *testing.T) {
			t.Parallel()
			file, path, manualImport := manualImportBindingFixture()
			test.mutate(&file, &path, &manualImport)
			if binding, ok := BindRadarrManualImportFile(file, path, manualImport, nil); ok {
				t.Fatalf("incomplete input produced binding %#v", binding)
			}
		})
	}
}

func TestBuildRadarrPublishedFileImportUsesLatestGrab(t *testing.T) {
	t.Parallel()

	older := bindingQuality(3, "WEBDL-1080p")
	newer := bindingQuality(2, "DVD")
	history := []RadarrHistoryEvent{
		{
			ID: 10, MovieID: 42, DownloadID: "abcdef0123456789",
			EventType:  RadarrHistoryEventGrabbed,
			OccurredAt: time.Date(2026, 9, 6, 12, 0, 0, 0, time.UTC),
			Quality:    older, Languages: []RadarrLanguage{{ID: 2, Name: "French"}},
		},
		{
			ID: 11, MovieID: 42, DownloadID: "ABCDEF0123456789",
			EventType:  RadarrHistoryEventGrabbed,
			OccurredAt: time.Date(2026, 9, 6, 13, 0, 0, 0, time.UTC),
			Quality:    newer, Languages: []RadarrLanguage{{ID: 1, Name: "English"}},
		},
	}

	command, ok := BuildRadarrPublishedFileImport(
		"/downloads/Spellbound/radarr-repair-output.avi",
		42,
		"ABCDEF0123456789",
		history,
	)
	if !ok {
		t.Fatal("complete grab metadata did not produce an import command")
	}
	if command.ImportMode != RadarrImportModeCopy ||
		command.File.Path != "/downloads/Spellbound/radarr-repair-output.avi" ||
		command.File.MovieID != 42 || command.File.DownloadID != "ABCDEF0123456789" ||
		!reflect.DeepEqual(command.File.Quality, *newer) ||
		!reflect.DeepEqual(command.File.Languages, history[1].Languages) {
		t.Fatalf("command = %#v", command)
	}

	newer.Quality.Name = "changed"
	history[1].Languages[0].Name = "changed"
	if command.File.Quality.Quality.Name != "DVD" ||
		command.File.Languages[0].Name != "English" {
		t.Fatalf("command changed with its source history: %#v", command)
	}
}

func TestBuildRadarrPublishedFileImportRequiresCompleteGrabMetadata(t *testing.T) {
	t.Parallel()

	quality := bindingQuality(2, "DVD")
	history := []RadarrHistoryEvent{{
		ID: 11, MovieID: 42, DownloadID: "ABCDEF0123456789",
		EventType:  RadarrHistoryEventGrabbed,
		OccurredAt: time.Date(2026, 9, 6, 13, 0, 0, 0, time.UTC),
		Quality:    quality, Languages: []RadarrLanguage{{ID: 1, Name: "English"}},
	}}

	for name, mutate := range map[string]func(*[]RadarrHistoryEvent){
		"missing grab": func(events *[]RadarrHistoryEvent) { *events = nil },
		"missing quality": func(events *[]RadarrHistoryEvent) {
			(*events)[0].Quality = nil
		},
		"invalid language": func(events *[]RadarrHistoryEvent) {
			(*events)[0].Languages[0].Name = " "
		},
	} {
		t.Run(name, func(t *testing.T) {
			t.Parallel()
			candidate := append([]RadarrHistoryEvent(nil), history...)
			candidate[0].Languages = append([]RadarrLanguage(nil), history[0].Languages...)
			mutate(&candidate)
			if command, ok := BuildRadarrPublishedFileImport(
				"/downloads/Spellbound/output.avi",
				42,
				"ABCDEF0123456789",
				candidate,
			); ok {
				t.Fatalf("incomplete history produced command %#v", command)
			}
		})
	}
}

func manualImportBindingFixture() (InventoryFile, string, RadarrManualImport) {
	file := completeInventoryFile("file:one", []string{"Example.Movie.2026.mkv"})
	file.Fingerprint = FileFingerprint{Device: 1, Inode: 2, SizeBytes: 100, MTimeNS: 3}
	path := "/downloads/Example.Movie.2026/Example.Movie.2026.mkv"
	return file, path, RadarrManualImport{
		Path:         path,
		RelativePath: "Example.Movie.2026.mkv",
		FolderName:   "Example.Movie.2026",
		SizeBytes:    100,
		MovieID:      42,
		DownloadID:   "ABCDEF0123456789",
		Quality:      bindingQuality(7, "Bluray-1080p"),
		Languages:    []RadarrLanguage{{ID: 1, Name: "English"}},
		ReleaseGroup: "GROUP",
		IndexerFlags: 4,
		Rejections: []RadarrManualImportRejection{{
			Type: "permanent", Reason: "Unable to parse file",
		}},
	}
}

func bindingQuality(id int64, name string) *RadarrQualityModel {
	return &RadarrQualityModel{
		Quality: RadarrQuality{
			ID: id, Name: name, Source: "bluray", Resolution: 1080, Modifier: "none",
		},
		Revision: &RadarrQualityRevision{Version: 2, Real: 1, IsRepack: true},
	}
}
