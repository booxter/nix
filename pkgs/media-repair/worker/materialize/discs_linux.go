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
		name := sheet.plan.Segments[0].Track.Name
		if name == "" || name == "." || name == ".." || strings.ContainsAny(name, "/\\") {
			return nil, fmt.Errorf("%w: invalid disc image reference", errDirectoryCue)
		}
		image, ok := files.resolve(path.Join(directory, name))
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
		seen[disc] = true
	}
	return result, nil
}
