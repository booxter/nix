"""Author separately selectable movie parts whose labels reverse the title order."""

import os
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont


@dataclass(frozen=True)
class Button:
    name: str
    bounds: tuple[int, int, int, int]
    title: int


def run(*arguments: str) -> None:
    subprocess.run(arguments, check=True)


def video(
    path: str, source: list[str], duration: str, layout: str = "stereo", *, feature: bool = False
) -> None:
    audio = ["-f", "lavfi", "-i", f"anullsrc=r=48000:cl={layout}"]
    if feature:
        # Both feature parts carry surround and mono soundtracks. Part 1 has
        # no LFE channel; Part 2 has a real low-frequency signal to preserve.
        channels = 5 if layout == "5.0(side)" else 6
        tone = "|".join(["0.1*sin(2*PI*60*t)"] * channels)
        audio = [
            "-f",
            "lavfi",
            "-i",
            f"aevalsrc={tone}:s=48000:c={layout}",
            "-f",
            "lavfi",
            "-i",
            "sine=frequency=880:sample_rate=48000",
            "-map",
            "0:v",
            "-map",
            "1:a",
            "-map",
            "2:a",
        ]
    run(
        "ffmpeg",
        "-v",
        "error",
        *source,
        *audio,
        "-t",
        duration,
        "-target",
        "pal-dvd",
        "-aspect",
        "4:3",
        "-y",
        path,
    )


def author(destination: str, font_path: str, part_one: str, part_two: str) -> None:
    menu = Image.new("RGB", (720, 576), "black")
    draw = ImageDraw.Draw(menu)
    font = ImageFont.truetype(font_path, 40)
    for name, label, top in [("second", "Part 2", 160), ("first", "Part 1", 300)]:
        if name == "first":
            draw.rectangle((94, top - 30, 318, top + 70), fill="white")
        color = "black" if name == "first" else "white"
        draw.text((120, top), label, font=font, fill=color, anchor="lt")

    # These small crops preserve the failing menu's narrow Czech lettering
    # and uneven background. The original click regions exclude an 8px margin.
    menu.paste(Image.open(part_two), (392, 150))
    menu.paste(Image.open(part_one), (392, 290))
    buttons = [
        Button("second", (110, 150, 300, 210), 1),
        Button("first", (110, 290, 300, 350), 3),
        Button("second-czech", (400, 158, 462, 202), 1),
        Button("first-czech", (400, 298, 458, 339), 3),
    ]
    menu.save("menu.png")
    highlight = Image.new("RGBA", menu.size)
    draw = ImageDraw.Draw(highlight)
    for button in buttons:
        draw.rectangle(button.bounds, outline="yellow", width=2)
    highlight.save("highlight.png")

    video("background.mpg", ["-loop", "1", "-i", "menu.png"], "3")
    for name, color, duration in [
        ("second", "red", "6"),
        ("dummy", "black", "0.4"),
        ("first", "blue", "6"),
    ]:
        layout = "5.0(side)" if name == "first" else "5.1(side)"
        video(
            name + ".mpg",
            ["-f", "lavfi", "-i", f"color={color}:size=720x576:rate=25"],
            duration,
            layout,
            feature=True,
        )

    subtitles = ET.Element("subpictures")
    stream = ET.SubElement(subtitles, "stream")
    spu = ET.SubElement(
        stream, "spu", start="00:00:00.00", highlight="highlight.png", select="highlight.png"
    )
    for button in buttons:
        left, top, right, bottom = button.bounds
        ET.SubElement(
            spu,
            "button",
            name=button.name,
            x0=str(left),
            x1=str(right),
            y0=str(top),
            y1=str(bottom),
        )
    ET.ElementTree(subtitles).write("buttons.xml")
    with Path("background.mpg").open("rb") as source, Path("menu.mpg").open("wb") as output:
        subprocess.run(["spumux", "buttons.xml"], stdin=source, stdout=output, check=True)

    dvd = ET.Element("dvdauthor", dest=destination)
    manager = ET.SubElement(ET.SubElement(dvd, "vmgm"), "menus")
    ET.SubElement(manager, "video", format="pal")
    ET.SubElement(
        ET.SubElement(manager, "pgc", entry="title"), "pre"
    ).text = "jump titleset 1 menu;"
    titleset = ET.SubElement(dvd, "titleset")
    menus = ET.SubElement(titleset, "menus", lang="cs")
    ET.SubElement(menus, "video", format="pal", aspect="4:3")
    pgc = ET.SubElement(menus, "pgc", entry="root")
    ET.SubElement(pgc, "vob", file="menu.mpg", pause="inf")
    for button in buttons:
        ET.SubElement(pgc, "button", name=button.name).text = f"jump title {button.title};"
    titles = ET.SubElement(titleset, "titles")
    ET.SubElement(titles, "video", format="pal", aspect="4:3")
    for name in ["second", "dummy", "first"]:
        pgc = ET.SubElement(titles, "pgc")
        ET.SubElement(pgc, "vob", file=name + ".mpg")
        ET.SubElement(pgc, "post").text = "call menu;"
    ET.ElementTree(dvd).write("dvd.xml")
    run("dvdauthor", "-x", "dvd.xml")


def author_other(destination: str) -> None:
    video(
        "other.mpg",
        ["-f", "lavfi", "-i", "color=green:size=720x576:rate=25"],
        "2",
    )
    dvd = ET.Element("dvdauthor", dest=destination)
    manager = ET.SubElement(ET.SubElement(dvd, "vmgm"), "menus")
    ET.SubElement(manager, "video", format="pal")
    titles = ET.SubElement(ET.SubElement(dvd, "titleset"), "titles")
    ET.SubElement(titles, "video", format="pal", aspect="4:3")
    ET.SubElement(ET.SubElement(titles, "pgc"), "vob", file="other.mpg")
    ET.ElementTree(dvd).write("other.xml")
    run("dvdauthor", "-x", "other.xml")


destination, font_path, part_one, part_two = sys.argv[1:]
Path(destination).mkdir()
with tempfile.TemporaryDirectory() as work:
    os.chdir(work)
    author(str(Path(destination) / "movie"), font_path, part_one, part_two)
    author_other(str(Path(destination) / "other"))
