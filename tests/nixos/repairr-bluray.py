"""Exercise playlist identification and remux in the production worker sandbox."""

import hashlib
import json
import struct
import subprocess
import sys
from pathlib import Path

root = Path("/srv/downloads")
disc = root / "Movie/BDMV"
playlist = disc / "PLAYLIST/00000.mpls"
clip = disc / "stream/00000.m2ts"


def author_disc():
    playlist.parent.mkdir(parents=True)
    clip.parent.mkdir()
    (disc / "index.bdmv").touch()
    # Use small silent video streams to exercise the observed 44-track count.
    subprocess.run(
        [
            "ffmpeg",
            "-v",
            "error",
            "-f",
            "lavfi",
            "-i",
            "color=s=64x64:r=25:d=3",
            *(["-map", "0:v"] * 44),
            "-c:v",
            "mpeg2video",
            "-threads",
            "1",
            "-f",
            "mpegts",
            "-mpegts_m2ts_mode",
            "0",
            str(clip),
        ],
        check=True,
    )
    # MPLS 2.0, one play item, 45 kHz timestamps and no chapter marks.
    streams = struct.pack(">2xB11x", 44)
    for pid in range(256, 300):
        streams += struct.pack(">BBH6xBBB3x", 9, 1, pid, 5, 2, 0x32)
    item = struct.pack(">9sHBII12xH", b"00000M2TS", 1, 0, 0, 135000, len(streams)) + streams
    body = struct.pack(">2xHHH", 1, 0, len(item)) + item
    header = struct.pack(">8sII24xI14x", b"MPLS0200", 58, 62 + len(body), 14)
    playlist.write_bytes(header + struct.pack(">I", len(body)) + body + struct.pack(">IH", 2, 0))


def metadata(path):
    stat = path.stat()
    return {
        "Device": stat.st_dev,
        "Inode": stat.st_ino,
        "SizeBytes": stat.st_size,
        "MTimeNS": stat.st_mtime_ns,
    }


def invoke(operation, request):
    output = subprocess.check_output(
        [sys.argv[1], "--operation", operation, "--timeout", "30s", "--media-timeout", "60s"],
        input=json.dumps(request),
        text=True,
    )
    return json.loads(output)


author_disc()
original = metadata(clip)
digest = hashlib.sha256(
    b"radarr-repair-file-metadata-v1\0" + struct.pack(">4Q", *metadata(playlist).values())
)
request = {
    "schema_version": "radarr-repair-worker/v1",
    "request_id": "request:bluray",
    "operation": "identify_bluray_v1",
    "root_id": "root:downloads",
    "path_components": playlist.relative_to(root).parts,
    "expected_fingerprint": "sha256:" + digest.hexdigest(),
}
result = invoke("/v1/bluray/identify", request)
assert result["status"] == "ok", result
assert result["stream_directory"] == "stream" and result["clip_names"] == [clip.name], result
assert len(result["tracks"]) == 44, result
output = invoke(
    "transform",
    {
        "JobID": 1,
        "Attempt": 1,
        "Paths": {"playlist": str(playlist), "clip": str(clip)},
        "Bluray": {
            "CaseID": "case:bluray",
            "CapabilityID": "capability:bluray",
            "Playlist": {"FileID": "playlist", "Fingerprint": metadata(playlist)},
            "Clips": [{"FileID": "clip", "Fingerprint": original}],
            "ExpectedDurationMS": result["duration_ms"],
            "ExpectedChapters": result["chapter_count"],
            "ExpectedTracks": result["tracks"],
        },
    },
)
tracks = subprocess.check_output(
    ["ffprobe", "-v", "error", "-show_entries", "stream=index", "-of", "json", output["Path"]]
)
assert len(json.loads(tracks)["streams"]) == 44
assert metadata(clip) == original
(disc / "STREAM").mkdir()
assert invoke("/v1/bluray/identify", request)["reason"] == "invalid_path"
(disc / "STREAM").rmdir()
clip.parent.rename(disc / "elsewhere")
clip.parent.symlink_to(disc / "elsewhere")
assert invoke("/v1/bluray/identify", request)["reason"] == "invalid_path"
