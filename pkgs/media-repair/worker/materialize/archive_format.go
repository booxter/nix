package materialize

import (
	"fmt"
	"io"
	"path/filepath"
	"strings"
)

// ISO 9660 starts its volume descriptor set at logical sector 16. The
// extractor validates the image and its members after this routing check.
func IsISO9660(file io.ReaderAt, size int64) (bool, error) {
	const offset = 16 * 2048
	var header [7]byte
	if size < offset+int64(len(header)) {
		return false, nil
	}
	if _, err := file.ReadAt(header[:], offset); err != nil {
		return false, fmt.Errorf("read ISO volume descriptor: %w", err)
	}
	return header[0] <= 3 && string(header[1:6]) == "CD001" && header[6] == 1, nil
}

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
