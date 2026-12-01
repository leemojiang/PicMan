"""Discover photo captures and read display-oriented previews."""

import base64
import json
import shutil
from dataclasses import dataclass
from datetime import datetime
from io import BytesIO
from pathlib import Path

from PIL import Image, ImageOps
from pillow_heif import register_heif_opener

from .photo_metadata import run_exiftool


RAW_SUFFIXES = {
    ".3fr",
    ".arw",
    ".cr2",
    ".cr3",
    ".dng",
    ".iiq",
    ".nef",
    ".nrw",
    ".orf",
    ".pef",
    ".raf",
    ".rw2",
    ".sr2",
    ".srf",
}
JPEG_SUFFIXES = {".jpg", ".jpeg"}
HEIF_SUFFIXES = {".heic", ".heif"}
IMAGE_SUFFIXES = (
    RAW_SUFFIXES | JPEG_SUFFIXES | HEIF_SUFFIXES | {".png", ".tif", ".tiff", ".webp"}
)
_RAW_PREVIEWS = ("JpgFromRaw", "PreviewImage", "OtherImage", "ThumbnailImage")


@dataclass(frozen=True)
class Photo:
    paths: tuple[Path, ...]
    captured_at: datetime | None = None


class PreviewError(RuntimeError):
    """No decodable preview was available for the capture."""


def _parse_capture_time(value: str) -> datetime | None:
    # Compare the camera's local wall-clock time for both EXIF and ExifTool.
    if len(value) >= 10 and value[4] == ":":
        value = value[:10].replace(":", "-") + value[10:]
    try:
        return datetime.fromisoformat(value).replace(tzinfo=None)
    except ValueError:
        return None


def _open_image(path: Path) -> Image.Image:
    if path.suffix.lower() in HEIF_SUFFIXES:
        register_heif_opener()
    return Image.open(path)


def _capture_time(path: Path) -> datetime | None:
    try:
        with _open_image(path) as image:
            exif = image.getexif()
            camera = exif.get_ifd(34665)
            original = camera.get(36867) or exif.get(36867)
            digitized = camera.get(36868) or exif.get(36868)
            for date, subsecond in (
                (original, camera.get(37521)),
                (digitized, camera.get(37522)),
            ):
                if isinstance(date, str):
                    if (
                        isinstance(subsecond, str)
                        and subsecond.isascii()
                        and subsecond.isdigit()
                    ):
                        date = f"{date}.{subsecond[:6]}"
                    if captured := _parse_capture_time(date):
                        return captured
    except (OSError, ValueError, SyntaxError, Image.DecompressionBombError):
        pass
    return None


def _raw_capture_times(paths: list[Path]) -> dict[Path, datetime]:
    if not paths or not shutil.which("exiftool"):
        return {}
    result = run_exiftool(
        ["-j", "-SubSecDateTimeOriginal", "-DateTimeOriginal", "-CreateDate"], paths
    )
    if not result.stdout:
        return {}
    captures = {}
    for row in json.loads(result.stdout):
        for tag in ("SubSecDateTimeOriginal", "DateTimeOriginal", "CreateDate"):
            if isinstance(value := row.get(tag), str) and (
                captured := _parse_capture_time(value)
            ):
                captures[Path(row["SourceFile"])] = captured
                break
    return captures


def discover_photos(
    directory: Path, *, recursive: bool = False, read_capture_times: bool = True
) -> list[Photo]:
    """Pair same-stem RAW and JPEG in one directory, preferring JPEG for the preview."""
    files = directory.rglob("*") if recursive else directory.iterdir()
    assets = sorted(
        (
            path
            for path in files
            if path.suffix.lower() in IMAGE_SUFFIXES
            and not path.is_symlink()
            and path.is_file()
        ),
        key=lambda path: (str(path).casefold(), str(path)),
    )
    pairs: dict[tuple[Path, str], list[Path]] = {}
    captures: list[tuple[Path, ...]] = []
    for path in assets:
        if path.suffix.lower() in RAW_SUFFIXES | JPEG_SUFFIXES:
            pairs.setdefault((path.parent, path.stem.casefold()), []).append(path)
        else:
            captures.append((path,))
    for paths in pairs.values():
        if any(path.suffix.lower() in RAW_SUFFIXES for path in paths):
            paths.sort(key=lambda path: path.suffix.lower() in RAW_SUFFIXES)
            captures.append(tuple(paths))
        else:
            captures.extend((path,) for path in paths)
    captures.sort(key=lambda paths: (str(paths[0]).casefold(), str(paths[0])))

    if not read_capture_times:
        return [Photo(paths) for paths in captures]
    photos = [
        Photo(
            paths,
            next(
                (
                    captured
                    for path in paths
                    if path.suffix.lower() not in RAW_SUFFIXES
                    and (captured := _capture_time(path))
                ),
                None,
            ),
        )
        for paths in captures
    ]
    raw_dates = _raw_capture_times(
        [
            path
            for photo in photos
            if photo.captured_at is None
            for path in photo.paths
            if path.suffix.lower() in RAW_SUFFIXES
        ]
    )
    return [
        Photo(
            photo.paths,
            photo.captured_at
            or next(
                (raw_dates[path] for path in photo.paths if path in raw_dates),
                None,
            ),
        )
        for photo in photos
    ]


def _preview(image: Image.Image) -> Image.Image:
    image.thumbnail((1200, 1200), Image.Resampling.LANCZOS)
    return ImageOps.exif_transpose(image).convert("RGB")


def _raw_preview(path: Path) -> Image.Image | None:
    # JSON keeps the binary previews separate when more than one tag is available.
    output = run_exiftool(["-j", "-b", *(f"-{tag}" for tag in _RAW_PREVIEWS)], [path])
    if not output.stdout:
        return None
    metadata = next(iter(json.loads(output.stdout)), {})
    for tag in _RAW_PREVIEWS:
        data = metadata.get(tag)
        if isinstance(data, str) and data.startswith("base64:"):
            try:
                with Image.open(BytesIO(base64.b64decode(data[7:]))) as image:
                    return _preview(image)
            except (OSError, ValueError, SyntaxError, Image.DecompressionBombError):
                continue
    return None


def load_preview(photo: Photo) -> Image.Image:
    """Load a small raster preview, using an embedded preview for camera RAW."""
    error = None
    for path in photo.paths:
        try:
            if path.suffix.lower() in RAW_SUFFIXES:
                if preview := _raw_preview(path):
                    return preview
                continue
            with _open_image(path) as image:
                return _preview(image)
        except (
            OSError,
            ValueError,
            SyntaxError,
            RuntimeError,
            Image.DecompressionBombError,
        ) as exc:
            error = exc
    message = f"{photo.paths[0].name}，无法读取预览"
    if error:
        message += f"（{error}）"
    raise PreviewError(message)
