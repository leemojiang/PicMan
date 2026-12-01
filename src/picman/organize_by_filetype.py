"""Move videos and their related files into the Videos folder."""

from typing import Annotated

import typer

from .cli_paths import SourceOption, confirm_paths, resolve_source
from .photo_moves import capture_stem, files_in, move_units


def organize_photos_by_filetype(
    source_dir: SourceOption = None,
    suffix: Annotated[list[str], typer.Option()] = [".mkv", ".mp4"],
    debug: bool = False,
):
    source = resolve_source(None, source_dir)
    target = source / "Videos"
    if not confirm_paths(source, debug=debug, target=target):
        return
    try:
        files = files_in(source)
        extensions = {extension.lower() for extension in suffix}
        stems = {
            capture_stem(file) for file in files if file.suffix.lower() in extensions
        }
        if not stems:
            typer.echo("No matching files found in source directory.")
            return

        by_capture = {stem: [] for stem in stems}
        for file in files:
            if (stem := capture_stem(file)) in stems:
                by_capture[stem].append(file)
        move_units([(assets, target) for assets in by_capture.values()], debug=debug)
    except (OSError, ValueError) as exc:
        typer.echo(str(exc), err=True)
        raise typer.Exit(1) from None
