package materialize

import (
	"path/filepath"
	"strings"
)

// ArchiveFormat identifies the extractor used for a selected download file.
func ArchiveFormat(name string) string {
	name = strings.ToLower(name)
	for _, suffix := range []string{".tar.gz", ".tgz", ".tar.bz2", ".tbz2", ".tbz", ".tar.xz", ".txz", ".tar.zst", ".tzst"} {
		if strings.HasSuffix(name, suffix) {
			return "compressed-tar"
		}
	}
	switch extension := filepath.Ext(name); extension {
	case ".tar", ".rar", ".iso":
		return extension
	}
	return ""
}
