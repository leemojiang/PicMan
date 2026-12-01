"""Read camera metadata and write Bridge's XMP Select label via ExifTool."""

import shutil
import subprocess
from collections import defaultdict
from collections.abc import Collection
from pathlib import Path


def require_exiftool() -> str:
    tool = shutil.which("exiftool")
    if tool is None:
        raise RuntimeError(
            "找不到 ExifTool，请安装后加入 PATH（https://exiftool.org/）。"
        )
    return tool


def run_exiftool(
    options: list[str], files: Collection[Path]
) -> subprocess.CompletedProcess:
    # ExifTool reads UTF-8 paths reliably on Windows from an argument file.
    paths = [str(file.absolute()) for file in files]
    if any("\n" in path or "\r" in path for path in paths):
        raise ValueError("ExifTool 无法处理带换行的文件名。")
    return subprocess.run(
        [require_exiftool(), "-charset", "filename=UTF8", *options, "-@", "-"],
        input="\n".join(paths).encode("utf-8") + b"\n",
        capture_output=True,
        check=False,
    )


def find_xmp_sidecars(assets: Collection[Path]) -> dict[Path, list[Path]]:
    by_directory = defaultdict(list)
    for asset in assets:
        by_directory[asset.parent].append(asset)
    sidecars = {}
    for directory, directory_assets in by_directory.items():
        xmp_files = defaultdict(list)
        for file in directory.iterdir():
            if file.suffix.lower() == ".xmp":
                xmp_files[file.name.casefold()].append(file)
        for asset in directory_assets:
            sidecars[asset] = (
                xmp_files[asset.with_suffix(".xmp").name.casefold()]
                + xmp_files[f"{asset.name}.xmp".casefold()]
            )
    return sidecars


def write_select_labels(
    assets: Collection[Path], raw_sidecar_assets: Collection[Path]
) -> None:
    """Set the XMP label on writable images and the sidecars Bridge uses for RAW."""
    raw_assets = set(raw_sidecar_assets)
    targets = set(assets) - raw_assets
    for asset, existing_sidecars in find_xmp_sidecars(assets).items():
        targets.update(existing_sidecars)
        if asset in raw_assets and not existing_sidecars:
            targets.add(asset.with_suffix(".xmp"))

    if not targets:
        return
    linked = next((path for path in targets if path.is_symlink()), None)
    if linked:
        raise RuntimeError(f"无法写入指向其他文件的 XMP 标签路径 {linked}。")
    result = run_exiftool(
        ["-XMP-xmp:Label=Select", "-P", "-overwrite_original"],
        sorted(targets),
    )
    if result.returncode:
        errors = result.stderr.decode("utf-8", errors="replace").strip()
        raise RuntimeError(
            f"部分标签可能已写入。ExifTool 报错：\n{errors or result.stdout.decode().strip()}"
        )
