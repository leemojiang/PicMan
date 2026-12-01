from collections import defaultdict
from datetime import datetime
from pathlib import Path
from typing import Annotated, Optional

import piexif
from tqdm import tqdm  # 进度条库

import typer

from .cli_paths import SourceOption, confirm_paths, resolve_source
from .photo_moves import capture_stem, files_in, move_units
from .photos import discover_photos
from .stack_manifest import read_stacks


def get_exif_date(file_path: Path) -> Optional[str]:
    """
    Extract EXIF date from image file.
    Returns datetime string in format "YYYY:MM:DD HH:MM:SS" or None.
    """
    try:
        exif_dict = piexif.load(str(file_path))

        # Try to get DateTimeOriginal (拍摄时间)
        if "Exif" in exif_dict:
            exif_data = exif_dict["Exif"]
            if piexif.ExifIFD.DateTimeOriginal in exif_data:
                dt_bytes = exif_data[piexif.ExifIFD.DateTimeOriginal]
                return dt_bytes.decode("ascii")

        # Fallback to DateTime (modification time in EXIF)
        if "0th" in exif_dict:
            exif_data = exif_dict["0th"]
            if piexif.ImageIFD.DateTime in exif_data:
                dt_bytes = exif_data[piexif.ImageIFD.DateTime]
                return dt_bytes.decode("ascii")

        return None
    except Exception as e:
        # Log error and return None instead of crashing
        tqdm.write(f"Warning: Failed to read EXIF from {file_path.name}: {e}")
        return None


def organize_photos_by_date(
    source_dir: SourceOption = None,
    target_dir: Annotated[Path, typer.Option(file_okay=False)] = Path(".."),
    debug: bool = False,
):
    source = resolve_source(None, source_dir)
    target = Path(target_dir).resolve()
    if not confirm_paths(source, debug=debug, target=target):
        return

    try:
        files = files_in(source)
        if not files:
            typer.echo("No files found in source directory.")
            return
        camera_model = (
            ""
            if debug
            else typer.prompt("Camera model", default="", show_default=False)
        )
        if any(separator in camera_model for separator in ("/", "\\", ":")):
            raise ValueError("Camera model must be a single folder-name component.")

        captures = defaultdict(list)
        for file in files:
            captures[capture_stem(file)].append(file)
        remaining = dict(captures)
        inventory = set(files)
        units = []
        for stack in read_stacks(source):
            members = [
                file
                for member in stack
                if member in inventory
                for file in remaining.pop(capture_stem(member), [])
            ]
            if members:
                units.append((members, True))
        units.extend((members, False) for members in remaining.values())

        dates = {
            asset: photo.captured_at
            for photo in discover_photos(source)
            if photo.captured_at is not None
            for asset in photo.paths
        }
        for file in files:
            if file not in dates and file.suffix.lower() in (
                ".jpg",
                ".jpeg",
                ".tif",
                ".tiff",
            ):
                if value := get_exif_date(file):
                    try:
                        dates[file] = datetime.strptime(value, "%Y:%m:%d %H:%M:%S")
                    except ValueError:
                        pass

        destinations = []
        for unit, stacked in units:
            times = [dates[file] for file in unit if file in dates]
            if not stacked or not times:
                for file in unit:
                    info = file.stat()
                    times.append(
                        datetime.fromtimestamp(min(info.st_mtime, info.st_ctime))
                    )
            date = min(times).strftime("%Y-%m-%d")
            folder = f"{date}_{camera_model}" if camera_model else date
            destinations.append((unit, target / folder))
        move_units(destinations, debug=debug)
    except (OSError, RuntimeError, ValueError) as exc:
        typer.echo(str(exc), err=True)
        raise typer.Exit(1) from None
