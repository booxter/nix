"""Author separately selectable movie parts whose labels reverse the title order."""

import os
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ET
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont


def run(*arguments: str) -> None:
    subprocess.run(arguments, check=True)


def video(path: str, source: list[str], duration: str) -> None:
    run(
        "ffmpeg",
        "-v",
        "error",
        *source,
        "-f",
        "lavfi",
        "-i",
        "anullsrc=r=48000:cl=stereo",
        "-t",
        duration,
        "-target",
        "pal-dvd",
        "-aspect",
        "4:3",
        "-y",
        path,
    )


def author(destination: str, font_path: str) -> None:
    menu = Image.new("RGB", (720, 576), "black")
    draw = ImageDraw.Draw(menu)
    font = ImageFont.truetype(font_path, 40)
    buttons = [("second", "Part 2", 160), ("first", "Part 1", 300)]
    for name, label, top in buttons:
        if name == "first":
            draw.rectangle((104, top - 16, 308, top + 58), fill="white")
        color = "black" if name == "first" else "white"
        draw.text((120, top), label, font=font, fill=color, anchor="lt")
    menu.save("menu.png")
    highlight = Image.new("RGBA", menu.size)
    draw = ImageDraw.Draw(highlight)
    for _, _, top in buttons:
        draw.rectangle((110, top - 10, 300, top + 50), outline="yellow", width=2)
    highlight.save("highlight.png")

    video("background.mpg", ["-loop", "1", "-i", "menu.png"], "3")
    for name, color, duration in [
        ("second", "red", "6"),
        ("dummy", "black", "0.4"),
        ("first", "blue", "6"),
    ]:
        video(name + ".mpg", ["-f", "lavfi", "-i", f"color={color}:size=720x576:rate=25"], duration)

    subtitles = ET.Element("subpictures")
    stream = ET.SubElement(subtitles, "stream")
    spu = ET.SubElement(
        stream, "spu", start="00:00:00.00", highlight="highlight.png", select="highlight.png"
    )
    for name, _, top in buttons:
        ET.SubElement(
            spu, "button", name=name, x0="110", x1="300", y0=str(top - 10), y1=str(top + 50)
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
    menus = ET.SubElement(titleset, "menus")
    ET.SubElement(menus, "video", format="pal", aspect="4:3")
    pgc = ET.SubElement(menus, "pgc", entry="root")
    ET.SubElement(pgc, "vob", file="menu.mpg", pause="inf")
    ET.SubElement(pgc, "button", name="second").text = "jump title 1;"
    ET.SubElement(pgc, "button", name="first").text = "jump title 3;"
    titles = ET.SubElement(titleset, "titles")
    ET.SubElement(titles, "video", format="pal", aspect="4:3")
    for name in ["second", "dummy", "first"]:
        pgc = ET.SubElement(titles, "pgc")
        ET.SubElement(pgc, "vob", file=name + ".mpg")
        ET.SubElement(pgc, "post").text = "call menu;"
    ET.ElementTree(dvd).write("dvd.xml")
    run("dvdauthor", "-x", "dvd.xml")


destination, font_path = sys.argv[1:]
with tempfile.TemporaryDirectory() as work:
    os.chdir(work)
    author(destination, font_path)
