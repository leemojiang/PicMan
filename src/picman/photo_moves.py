"""Move related files together and carry their stack memberships along."""

import shutil
from collections import defaultdict
from pathlib import Path

from tqdm import tqdm
from typer import echo

from .photos import IMAGE_SUFFIXES, JPEG_SUFFIXES, RAW_SUFFIXES
from .stack_manifest import MANIFEST_NAME, read_stacks, write_stacks


def files_in(directory: Path) -> list[Path]:
    return sorted(
        file
        for file in directory.iterdir()
        if file.name.casefold() != MANIFEST_NAME
        and not file.is_symlink()
        and file.is_file()
    )


def capture_stem(file: Path) -> str:
    # Bridge can use either capture.xmp or capture.jpg.xmp.
    stem = file.with_suffix("")
    if (
        file.suffix.lower() in (".xmp", ".xml")
        and stem.suffix.lower() in IMAGE_SUFFIXES
    ):
        return stem.stem.casefold()
    return file.stem.casefold()


def _plan_moves(units: list[tuple[list[Path], Path]]) -> dict[Path, Path]:
    moves = {}
    reserved = set()
    for assets, directory in units:
        planned = {
            asset: directory / asset.name
            for asset in assets
            if asset.parent != directory
        }
        destinations = set(planned.values())
        if len(destinations) != len(planned) or any(
            path in reserved or path.exists() or path.is_symlink()
            for path in destinations
        ):
            echo(
                f"Skipping {assets[0].name} and its related files because a destination already exists."
            )
            continue
        moves.update(planned)
        reserved.update(destinations)
    return moves


def _is_single_raw_capture(members: list[Path]) -> bool:
    stem = members[0].stem.casefold()
    suffixes = {member.suffix.lower() for member in members}
    return (
        bool(suffixes & RAW_SUFFIXES)
        and suffixes <= RAW_SUFFIXES | JPEG_SUFFIXES
        and all(member.stem.casefold() == stem for member in members)
    )


def _redistribute_stacks(
    original: dict[Path, list[tuple[Path, ...]]], moves: dict[Path, Path]
) -> dict[Path, list[tuple[Path, ...]]]:
    kept = {}
    moved_stacks = defaultdict(list)
    for directory, stacks in original.items():
        kept[directory] = []
        for stack in stacks:
            partitions = defaultdict(list)
            for member in stack:
                if not member.is_file():
                    continue
                destination = moves.get(member, member)
                partitions[destination.parent].append(destination)
            for target, members in partitions.items():
                if len(members) < 2 or _is_single_raw_capture(members):
                    continue
                # Preserve the top photo when it stays with that subset.
                if target == directory:
                    kept[directory].append(tuple(members))
                else:
                    moved_stacks[target].append(tuple(members))
    for directory, stacks in moved_stacks.items():
        kept[directory].extend(stacks)
    return kept


def move_units(units: list[tuple[list[Path], Path]], *, debug: bool = False) -> None:
    moves = _plan_moves(units)
    if debug:
        for source, target in moves.items():
            echo(f"{source} -> {target}")
        return
    directories = sorted({path.parent for path in (*moves.keys(), *moves.values())})
    original = {directory: read_stacks(directory) for directory in directories}
    had_manifest = {
        directory for directory in directories if (directory / MANIFEST_NAME).exists()
    }
    updated = _redistribute_stacks(original, moves)

    completed = []
    manifests_written = []
    try:
        for source, target in tqdm(
            moves.items(), desc="Moving files", unit="file", disable=None
        ):
            target.parent.mkdir(parents=True, exist_ok=True)
            # The destination could have appeared after planning the operation.
            if target.exists() or target.is_symlink():
                raise FileExistsError(target)
            shutil.move(source, target)
            completed.append((source, target))
        for directory in directories:
            if updated[directory] != original[directory]:
                write_stacks(directory, updated[directory])
                manifests_written.append(directory)
    except (OSError, ValueError, KeyboardInterrupt):
        for source, target in reversed(completed):
            shutil.move(target, source)
        for directory in manifests_written:
            if directory in had_manifest:
                write_stacks(directory, original[directory])
            else:
                (directory / MANIFEST_NAME).unlink()
        raise
    echo(f"Moved {len(completed)} file(s).")
