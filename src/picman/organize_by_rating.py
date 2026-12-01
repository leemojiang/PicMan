"""Organize captures by their Bridge rating and label."""

import json
import shutil
import xml.etree.ElementTree as ET
from collections import defaultdict
from pathlib import Path

import typer
from PIL import Image

from .cli_paths import SourceOption, resolve_source
from .photo_metadata import run_exiftool
from .photo_moves import capture_stem, files_in, move_units
from .photos import IMAGE_SUFFIXES, _open_image


_XMP = "{http://ns.adobe.com/xap/1.0/}"


def _parse_xmp(root: ET.Element) -> dict:
    metadata = {}
    for element in root.iter():
        for name in ("Rating", "Label"):
            tag = _XMP + name
            value = element.attrib.get(tag) if element.tag != tag else element.text
            if value:
                metadata[name] = float(value) if name == "Rating" else value.strip()
    return metadata


def parse_bridge_xml(file: Path) -> dict:
    try:
        return _parse_xmp(ET.parse(file).getroot())
    except (ET.ParseError, OSError, ValueError):
        return {}


def parse_image_exif(file: Path) -> dict:
    try:
        with _open_image(file) as image:
            packet = image.info.get("xmp") or image.info.get("XML:com.adobe.xmp")
            if not packet and image.format == "TIFF":
                packet = image.tag_v2.get(700)
            return _parse_xmp(ET.fromstring(packet)) if packet else {}
    except (
        ET.ParseError,
        OSError,
        SyntaxError,
        TypeError,
        ValueError,
        Image.DecompressionBombError,
    ):
        return {}


def get_metadata(file: Path) -> dict:
    suffix = file.suffix.lower()
    if suffix in (".xml", ".xmp"):
        return parse_bridge_xml(file)
    if suffix in IMAGE_SUFFIXES:
        return parse_image_exif(file)
    return {}


def _embedded_metadata(files: list[Path]) -> dict[Path, dict]:
    images = [file for file in files if file.suffix.lower() in IMAGE_SUFFIXES]
    if not images or not shutil.which("exiftool"):
        return {}
    result = run_exiftool(["-j", "-XMP-xmp:Rating", "-XMP-xmp:Label"], images)
    return {Path(row["SourceFile"]): row for row in json.loads(result.stdout or b"[]")}


def organize_by_rating(
    source_dir: SourceOption = None,
    debug: bool = False,
):
    source = resolve_source(None, source_dir)
    typer.echo(f"Source: {source}")
    delete_dir, pending_dir = source / "delete", source / "pending"

    try:
        files = [
            file
            for directory in (source, delete_dir, pending_dir)
            if directory.is_dir()
            for file in files_in(directory)
        ]
        by_capture = defaultdict(list)
        for file in files:
            by_capture[capture_stem(file)].append(file)
        embedded = _embedded_metadata(files)
        destinations = []
        for assets in by_capture.values():
            metadata = [
                embedded[file] if file in embedded else get_metadata(file)
                for file in assets
            ]
            ratings = [
                rating for row in metadata if (rating := row.get("Rating")) is not None
            ]
            labels = {row.get("Label") for row in metadata}
            if any(rating > 0 for rating in ratings):
                target = source
            elif -1 in ratings or "Reject" in labels:
                target = delete_dir
            elif "Select" in labels:
                target = source
            else:
                target = pending_dir
            destinations.append((assets, target))
        move_units(destinations, debug=debug)
    except (OSError, RuntimeError, ValueError) as exc:
        typer.echo(str(exc), err=True)
        raise typer.Exit(1) from None
