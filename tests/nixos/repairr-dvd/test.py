# ruff: noqa: F821
# The NixOS test driver supplies machine and subtest.
import json
import re
import shlex
from datetime import timedelta

start_all()
machine.wait_for_open_port(7878)
machine.wait_until_succeeds("test -S /run/repairr-planner/planner.sock")
source_hashes = machine.succeed(
    "find /srv/downloads/Menu.Movie.2026 -type f -exec sha256sum {} + | sort"
)

try:
    machine.wait_until_succeeds(
        "curl -fsS --unix-socket /run/repairr-planner/planner.sock http://localhost/ready",
        timeout=timedelta(seconds=20),
    )
    machine.succeed("systemctl start repairr.service")
    machine.wait_until_succeeds(
        "curl -fsS http://127.0.0.1:8790/api/jobs", timeout=timedelta(seconds=10)
    )
    with subtest("real DVD menu OCR reaches the production planner"):
        machine.wait_until_succeeds(
            "test -s /var/lib/repairr/model-case.json", timeout=timedelta(seconds=120)
        )
        case = json.loads(machine.succeed("cat /var/lib/repairr/model-case.json"))
        if source_format == "iso":
            with subtest("two ISO images retain independent DVD navigation trees"):
                files = ["/".join(item["path_components"]) for item in case["files"]]
                for image in ("Menu.Movie.iso", "Other.Movie.iso"):
                    navigation = image + "/VIDEO_TS/VIDEO_TS.IFO"
                    assert any(path.endswith(navigation) for path in files), files
        titles = {
            item["title_number"]: item
            for item in case["capabilities"]
            if item["action"] == "remux_dvd_v2" and item.get("menu_buttons")
        }
        buttons = {
            number: {button["button_number"]: button["label"] for button in title["menu_buttons"]}
            for number, title in titles.items()
            if title.get("menu_buttons")
        }
        assert re.search(r"\b2\.\s*d[ií]l\b", buttons.get(1, {}).get(3, ""), re.IGNORECASE), buttons
        assert re.search(r"\b1\.\s*d[ií]l\b", buttons.get(3, {}).get(4, ""), re.IGNORECASE), buttons
        assert "part 2" in buttons.get(1, {}).get(1, "").casefold(), buttons
        assert "part 1" in buttons.get(3, {}).get(2, "").casefold(), buttons
        assert all("continues_to" not in item for item in titles.values()), titles
        machine.wait_until_succeeds(
            "curl -fsS http://127.0.0.1:8790/api/jobs | jq -e 'any(.[]; .state == \"ready\")'"
        )

    with subtest("repair follows menu part labels rather than title or button order"):
        machine.succeed("rm /run/pause-repairs")
        machine.wait_until_succeeds(
            "curl -fsS http://127.0.0.1:8790/api/jobs | jq -e 'any(.[]; .state == \"imported\")'",
            timeout=timedelta(seconds=180),
        )
        imported = json.loads(machine.succeed("cat /var/lib/repairr/import.json"))
        output = imported["files"][0]["path"]
        probe = json.loads(
            machine.succeed(
                "ffprobe -v error -show_format -show_streams -show_chapters -of json "
                + shlex.quote(output)
            )
        )
        assert 11 <= float(probe["format"]["duration"]) <= 14, probe
        assert len(probe["chapters"]) == 2, probe
        audio = [stream for stream in probe["streams"] if stream["codec_type"] == "audio"]
        assert [(stream["codec_name"], stream["channels"]) for stream in audio] == [
            ("flac", 6),
            ("ac3", 1),
        ], audio
        # Each title has a different solid color. Verify that the joined movie
        # starts with blue Part 1 and ends with red Part 2.
        for timestamp, expected in [(1, "blue"), (8, "red")]:
            command = (
                f"ffmpeg -v error -ss {timestamp} -i {shlex.quote(output)} "
                "-frames:v 1 -vf scale=1:1 -pix_fmt rgb24 -f rawvideo pipe:1 | od -An -tu1"
            )
            red, green, blue = map(int, machine.succeed(command).split())
            if expected == "blue":
                assert blue > 150 and red < 50 and green < 50, (red, green, blue)
            else:
                assert red > 150 and blue < 50 and green < 50, (red, green, blue)

    with subtest("joining normalizes surround while copying video and mono audio"):
        source = "/etc/reference-dvd"

        def packet_hashes(arguments, stream):
            command = shlex.join(
                [
                    "ffprobe",
                    "-v",
                    "error",
                    *arguments,
                    "-select_streams",
                    stream,
                    "-show_packets",
                    "-show_data_hash",
                    "sha256",
                    "-show_entries",
                    "packet=data_hash",
                    "-of",
                    "json",
                ]
            )
            return [
                packet["data_hash"] for packet in json.loads(machine.succeed(command))["packets"]
            ]

        for stream in ("v:0", "a:1"):
            expected = []
            for title in (3, 1):
                expected.extend(
                    packet_hashes(
                        ["-f", "dvdvideo", "-title", str(title), "-chapter_end", "1", "-i", source],
                        stream,
                    )
                )
            assert packet_hashes(["-i", output], stream) == expected, stream

        for timestamp, silent in ((1, True), (8, False)):
            command = shlex.join(
                [
                    "ffmpeg",
                    "-v",
                    "info",
                    "-ss",
                    str(timestamp),
                    "-i",
                    output,
                    "-t",
                    "0.2",
                    "-map",
                    "0:a:0",
                    "-af",
                    "pan=mono|c0=LFE,volumedetect",
                    "-f",
                    "null",
                    "-",
                ]
            )
            diagnostic = machine.succeed(command + " 2>&1")
            (level,) = re.findall(r"max_volume: ([\d.-]+) dB", diagnostic)
            assert (float(level) < -80) == silent, diagnostic
    with subtest("original download files remain unchanged"):
        machine.succeed("printf %s " + shlex.quote(source_hashes) + " | sha256sum --check --status")
finally:
    print(machine.succeed("curl -fsS http://127.0.0.1:8790/api/jobs"))
    print(machine.succeed("journalctl -u repairr -u repairr-planner --no-pager -n 100"))
