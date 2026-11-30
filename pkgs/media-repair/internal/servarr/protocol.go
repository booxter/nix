package servarr

import "golift.io/starr"

// Some Servarr APIs expose protocol class names instead of the usual enum values.
// Preserve unknown values so source validation can reject them.
func NormalizeDownloadProtocol(protocol starr.Protocol) starr.Protocol {
	switch protocol {
	case "TorrentDownloadProtocol":
		return starr.ProtocolTorrent
	case "UsenetDownloadProtocol":
		return starr.ProtocolUsenet
	default:
		return protocol
	}
}
