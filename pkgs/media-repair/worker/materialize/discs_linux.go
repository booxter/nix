package materialize

import (
	"fmt"
	"path"
	"regexp"
	"slices"
	"strconv"
	"strings"

	"github.com/booxter/nix-config/media-repair/worker/cuesheet"
)

type imageSheet struct {
	path string
	plan cuesheet.Plan
}

var discDirectory = regexp.MustCompile(`(?i)^(?:disc|cd)\s*0*([1-9][0-9]*)$`)

func uniqueImageSheets(sheets []imageSheet, audio []directoryFile) ([]imageSheet, error) {
	if len(sheets) < 2 {
		return sheets, nil
	}

	files := indexCueAudio(audio)
	seen := make(map[string]imageSheet)
	var unique []imageSheet
	for _, sheet := range sheets {
		if len(sheet.plan.Segments) == 0 {
			unique = append(unique, sheet)
			continue
		}

		image, err := resolveCueImage(sheet, files)
		if err != nil {
			return nil, err
		}
		if previous, found := seen[image.relative]; found {
			// WAV and lossless references may describe the same image. Only
			// discard a sheet when its boundaries and track metadata agree.
			if !slices.EqualFunc(previous.plan.Segments, sheet.plan.Segments, sameCueSegment) {
				return nil, fmt.Errorf("%w: conflicting cue sheets for %q", errDirectoryCue, image.relative)
			}
			continue
		}

		seen[image.relative] = sheet
		unique = append(unique, sheet)
	}
	return unique, nil
}

func sameCueSegment(left, right cuesheet.Segment) bool {
	// File references were already resolved to the same audio image.
	left.Track.Name = ""
	right.Track.Name = ""
	return left == right
}

func resolveCueImage(sheet imageSheet, files cueAudio) (directoryFile, error) {
	name := sheet.plan.Segments[0].Track.Name
	if name == "" || name == "." || name == ".." || strings.ContainsAny(name, "/\\") {
		return directoryFile{}, fmt.Errorf("%w: invalid disc image reference", errDirectoryCue)
	}
	image, ok := files.resolve(path.Join(path.Dir(sheet.path), name))
	if !ok {
		return directoryFile{}, fmt.Errorf("%w: unmatched disc image", errDirectoryCue)
	}
	return image, nil
}

// Keep disc identity independent of directory traversal order. Each numbered
// disc must identify its own image before we create any workspace files.
func matchDiscs(sheets []imageSheet, audio []directoryFile) (*cuePlan, error) {
	if len(sheets) != len(audio) {
		return nil, fmt.Errorf("%w: expected one cue per image", errDirectoryCue)
	}
	files := indexCueAudio(audio)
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
		image, err := resolveCueImage(sheet, files)
		if err != nil {
			return nil, err
		}
		tracks += len(sheet.plan.Segments)
		if tracks > maximumEntries {
			return nil, errDirectoryLimit
		}
		for i := range sheet.plan.Segments {
			sheet.plan.Segments[i].Track.Disc = disc
		}
		result.images = append(result.images, imageSplit{plan: sheet.plan, image: image, directory: directory})
		seen[disc] = true
	}
	return result, nil
}
