"""Read Bridge labels and ratings from images and sidecars."""

import json
import shutil
import xml.etree.ElementTree as ET
from collections.abc import Collection
from pathlib import Path

from PIL import Image

from .photo_metadata import run_exiftool
from .photos import IMAGE_SUFFIXES, _open_image


_XMP = "{http://ns.adobe.com/xap/1.0/}"


def _parse_xmp(root: ET.Element) -> dict:
    metadata = {}
    for element in root.iter():
        for name in ("Rating", "Label"):
            tag = _XMP + name
            value = element.attrib.get(tag) if element.tag != tag else element.text
            if not value:
                continue
            try:
                metadata[name] = float(value) if name == "Rating" else value.strip()
            except ValueError:
                continue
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
            if packet:
                return _parse_xmp(ET.fromstring(packet))
    except (
        ET.ParseError,
        OSError,
        SyntaxError,
        TypeError,
        ValueError,
        Image.DecompressionBombError,
    ):
        pass
    return {}


def get_metadata(file: Path) -> dict:
    suffix = file.suffix.lower()
    if suffix in (".xml", ".xmp"):
        return parse_bridge_xml(file)
    if suffix in IMAGE_SUFFIXES:
        return parse_image_exif(file)
    return {}


def read_xmp_metadata(files: Collection[Path]) -> dict[Path, dict]:
    images = [file for file in files if file.suffix.lower() in IMAGE_SUFFIXES]
    embedded = {}
    if images and shutil.which("exiftool"):
        result = run_exiftool(["-j", "-XMP-xmp:Rating", "-XMP-xmp:Label"], images)
        embedded = {
            Path(row["SourceFile"]): row for row in json.loads(result.stdout or b"[]")
        }
    return {file: embedded.get(file.absolute()) or get_metadata(file) for file in files}
