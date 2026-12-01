"""Organize captures by their Bridge rating and label."""

from collections import defaultdict

import typer

from .cli_paths import SourceOption, resolve_source
from .photo_moves import capture_stem, files_in, move_units
from .xmp_metadata import (
    get_metadata as get_metadata,
    parse_bridge_xml as parse_bridge_xml,
    parse_image_exif as parse_image_exif,
    read_xmp_metadata,
)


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
        metadata_by_path = read_xmp_metadata(files)
        destinations = []
        for assets in by_capture.values():
            metadata = [metadata_by_path[file] for file in assets]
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
