package materialize

import (
	"path"
	"strings"
)

type cueAudio map[string]directoryFile

func indexCueAudio(audio []directoryFile) cueAudio {
	files := make(cueAudio, len(audio))
	for _, file := range audio {
		files[file.relative] = file
	}
	return files
}

func (files cueAudio) resolve(reference string) (directoryFile, bool) {
	if exact, found := files[reference]; found {
		return exact, true
	}
	// Some rippers retain the original WAV filename after lossless compression.
	ext := path.Ext(reference)
	if !strings.EqualFold(ext, ".wav") {
		return directoryFile{}, false
	}
	stem := strings.TrimSuffix(reference, ext)
	var match directoryFile
	for name, file := range files {
		ext := path.Ext(name)
		if !strings.EqualFold(ext, ".flac") && !strings.EqualFold(ext, ".ape") {
			continue
		}
		if strings.TrimSuffix(name, ext) == stem {
			if match.relative != "" {
				return directoryFile{}, false
			}
			match = file
		}
	}
	return match, match.relative != ""
}
