package servarr

import (
	"testing"

	"golift.io/starr"
)

func TestNormalizeDownloadProtocol(t *testing.T) {
	t.Parallel()

	for input, want := range map[starr.Protocol]starr.Protocol{
		"TorrentDownloadProtocol": "torrent",
		"UsenetDownloadProtocol":  "usenet",
		"torrent":                 "torrent",
		"usenet":                  "usenet",
		"futureProtocol":          "futureProtocol",
		"":                        "",
	} {
		t.Run(string(input), func(t *testing.T) {
			if got := NormalizeDownloadProtocol(input); got != want {
				t.Fatalf("protocol = %q, want %q", got, want)
			}
		})
	}
}
