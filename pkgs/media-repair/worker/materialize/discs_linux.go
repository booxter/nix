package materialize

import (
	"fmt"
	"path"
	"regexp"
	"strconv"
	"strings"

	"github.com/booxter/nix-config/media-repair/worker/cuesheet"
)

type imageSheet struct {
	path string
	plan cuesheet.Plan
}

var discDirectory = regexp.MustCompile(`(?i)^(?:disc|cd)\s*0*([1-9][0-9]*)$`)

// Keep disc identity independent of directory traversal order. Each numbered
// disc must identify its own image before we create any workspace files.
func matchDiscs(sheets []imageSheet, audio []directoryFile) (*cuePlan, error) {
	if len(sheets) != len(audio) {
		return nil, fmt.Errorf("%w: expected one cue per image", errDirectoryCue)
	}
	files := make(map[string]directoryFile, len(audio))
	for _, file := range audio {
		files[file.relative] = file
	}
	seen := make(map[string]bool)
	result := &cuePlan{}
	var tracks int
	for _, sheet := range sheets {
		directory := path.Dir(sheet.path)
		match := discDirectory.FindStringSubmatch(path.Base(directory))
		if match == nil || seen[match[1]] || len(sheet.plan.Segments) == 0 {
			return nil, fmt.Errorf("%w: expected one image per numbered disc", errDirectoryCue)
		}
		disc := match[1]
		if _, err := strconv.Atoi(disc); err != nil {
			return nil, fmt.Errorf("%w: invalid disc number", errDirectoryCue)
		}
		image, ok := discImage(directory, sheet.plan.Segments[0].Track.Name, files)
		if !ok {
			return nil, fmt.Errorf("%w: unmatched disc image", errDirectoryCue)
		}
		tracks += len(sheet.plan.Segments)
		if tracks > maximumEntries {
			return nil, errDirectoryLimit
		}
		for i := range sheet.plan.Segments {
			sheet.plan.Segments[i].Track.Disc = disc
		}
		result.images = append(result.images, imageSplit{plan: sheet.plan, image: image, directory: directory})
		delete(files, image.relative)
		seen[disc] = true
	}
	return result, nil
}

func discImage(directory, name string, files map[string]directoryFile) (directoryFile, bool) {
	if name == "" || name == "." || name == ".." || strings.ContainsAny(name, "/\\") {
		return directoryFile{}, false
	}
	reference := path.Join(directory, name)
	if exact, found := files[reference]; found {
		return exact, true
	}
	// Ripping software often writes the original WAV name in the cue.
	ext := path.Ext(reference)
	if !strings.EqualFold(ext, ".wav") {
		return directoryFile{}, false
	}
	var candidate directoryFile
	for _, file := range files {
		actualExt := path.Ext(file.relative)
		if strings.EqualFold(actualExt, ".flac") && strings.TrimSuffix(file.relative, actualExt) == strings.TrimSuffix(reference, ext) {
			if candidate.relative != "" {
				return directoryFile{}, false
			}
			candidate = file
		}
	}
	return candidate, candidate.relative != ""
}
