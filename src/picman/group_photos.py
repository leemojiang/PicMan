"""Plan similar-photo stacks for Adobe Bridge."""

from collections import defaultdict
from dataclasses import dataclass
from datetime import datetime, timedelta
from importlib.resources import files
from pathlib import Path
from tempfile import NamedTemporaryFile
from typing import Annotated
from urllib.parse import quote

from PIL import Image
import typer
from tqdm import tqdm

from .photos import Photo, PreviewError, discover_photos, load_preview
from .select_photos import label_photos, rank_photos, scoring_config


_MANIFEST = ".picman-stacks.txt"
_HEADER = "PICMAN_STACKS_V1"


@dataclass(frozen=True)
class Fingerprint:
    edges: int
    colors: bytes
    aspect: float


def fingerprint(image: Image.Image) -> Fingerprint:
    small = image.convert("L").resize((9, 9), Image.Resampling.LANCZOS).tobytes()
    bits = 0
    for y in range(8):
        for x in range(8):
            index = y * 9 + x
            bits = (bits << 1) | (small[index] > small[index + 1])
            bits = (bits << 1) | (small[index] > small[index + 9])
    colors = image.convert("RGB").resize((12, 12), Image.Resampling.LANCZOS).tobytes()
    return Fingerprint(bits, colors, image.width / image.height)


def similarity(left: Fingerprint, right: Fingerprint) -> float:
    if max(left.aspect, right.aspect) > 1.25 * min(left.aspect, right.aspect):
        return 0.0
    edges = 1 - (left.edges ^ right.edges).bit_count() / 128
    color_diff = sum(abs(a - b) for a, b in zip(left.colors, right.colors)) / (
        255 * len(left.colors)
    )
    return 0.7 * edges + 0.3 * (1 - color_diff)


def group_similar(
    photos: list[Photo], window: timedelta, threshold: float
) -> list[list[Photo]]:
    """Build same-folder stacks whose dated captures all satisfy both limits."""
    by_directory: dict[Path, list[Photo]] = defaultdict(list)
    for photo in photos:
        by_directory[photo.paths[0].parent].append(photo)

    stacks = []
    for captures in by_directory.values():
        dated = sorted(
            (
                (photo.captured_at, photo)
                for photo in captures
                if photo.captured_at is not None
            ),
            key=lambda item: item[0],
        )
        groups: list[tuple[list[Photo], list[Fingerprint], datetime]] = []
        first_active = 0
        for index, (captured, photo) in enumerate(
            tqdm(dated, desc="Comparing photos", unit="photo", disable=None),
        ):
            has_neighbor = (index > 0 and captured - dated[index - 1][0] <= window) or (
                index + 1 < len(dated) and dated[index + 1][0] - captured <= window
            )
            if not has_neighbor:
                if len(photo.paths) > 1:
                    stacks.append([photo])
                continue
            try:
                with load_preview(photo) as preview:
                    visual = fingerprint(preview)
            except PreviewError as exc:
                typer.echo(f"跳过相似度比较 {exc}", err=True)
                if len(photo.paths) > 1:
                    stacks.append([photo])
                continue

            while (
                first_active < len(groups)
                and captured - groups[first_active][2] > window
            ):
                first_active += 1
            for members, signatures, _ in groups[first_active:]:
                if all(similarity(visual, other) >= threshold for other in signatures):
                    members.append(photo)
                    signatures.append(visual)
                    break
            else:
                groups.append(([photo], [visual], captured))

        stacks.extend(
            members
            for members, _, _ in groups
            if sum(len(photo.paths) for photo in members) > 1
        )
        stacks.extend(
            [photo]
            for photo in captures
            if photo.captured_at is None and len(photo.paths) > 1
        )
    return stacks


def write_manifests(by_directory: dict[Path, list[tuple[Path, ...]]]) -> None:
    for directory, stacks in by_directory.items():
        path = directory / _MANIFEST
        if path.is_symlink():
            raise ValueError(f"无法写入指向其他文件的堆栈清单 {path}。")
        if path.exists():
            with path.open("r", encoding="utf-8") as original:
                if original.readline().rstrip() != _HEADER:
                    raise ValueError(f"{path} 已存在，请先处理其中的内容。")
        elif not stacks:
            continue

        temporary = None
        try:
            with NamedTemporaryFile(
                mode="w", encoding="utf-8", dir=directory, delete=False
            ) as stream:
                temporary = Path(stream.name)
                stream.write(_HEADER + "\n")
                for members in stacks:
                    stream.write(
                        "\t".join(quote(asset.name, safe="") for asset in members)
                        + "\n"
                    )
            temporary.replace(path)
        finally:
            if temporary is not None:
                temporary.unlink(missing_ok=True)
        typer.echo(f"已写入 {path}")


def export_bridge_script(path: Path) -> None:
    content = files("picman").joinpath("picman_bridge.jsx").read_bytes()
    try:
        with path.open("xb") as stream:
            stream.write(content)
    except FileExistsError:
        if path.read_bytes() != content:
            raise ValueError(f"{path} 已存在，请选择新的脚本路径。") from None
    typer.echo(f"Bridge 脚本位于 {path}，请放入 Bridge 的 Startup Scripts 文件夹。")


def group_photos(
    source_dir: Annotated[
        Path, typer.Argument(exists=True, file_okay=False, resolve_path=True)
    ] = Path("."),
    seconds: Annotated[
        float, typer.Option(min=0, max=86400, help="同组首尾拍摄时间最大间隔（秒）。")
    ] = 12,
    min_similarity: Annotated[
        float, typer.Option(min=0.01, max=1, help="同组照片的最低画面相似度。")
    ] = 0.81,
    select: Annotated[
        bool, typer.Option(help="按评分选出每组代表，并标记 Select。")
    ] = False,
    method: Annotated[
        str,
        typer.Option(help="启用 --select 后使用的评分方式：local、sharpness 或 llm。"),
    ] = "local",
    recursive: Annotated[
        bool, typer.Option(help="扫描子目录，每个目录分别建立堆栈。")
    ] = False,
    dry_run: Annotated[
        bool, typer.Option("--dry-run", "--debug", help="预览堆栈和代表照片。")
    ] = False,
    bridge_script: Annotated[
        Path | None,
        typer.Option(
            dir_okay=False,
            help="只导出 Bridge 的一次性安装脚本到指定 .jsx 路径。",
        ),
    ] = None,
):
    try:
        if bridge_script is not None:
            export_bridge_script(bridge_script)
            return
        config = scoring_config(method) if select else None
        photos = discover_photos(source_dir, recursive=recursive)
        stacks = group_similar(photos, timedelta(seconds=seconds), min_similarity)
        manifests: dict[Path, list[tuple[Path, ...]]] = {
            photo.paths[0].parent: [] for photo in photos
        }
        manifests.setdefault(source_dir, [])
        representatives = []
        for stack in stacks:
            ranked = rank_photos(stack, method, config) if select else []
            if ranked:
                best, score = ranked[0]
                representatives.append(best)
                stack = [best, *(photo for photo in stack if photo != best)]
                typer.echo(
                    f"代表 {best.paths[0].relative_to(source_dir)}（{score:.2f}）"
                )
            members = tuple(path for photo in stack for path in photo.paths)
            manifests[members[0].parent].append(members)
            typer.echo(
                "  " + ", ".join(str(path.relative_to(source_dir)) for path in members)
            )
        if not dry_run:
            write_manifests(manifests)
            label_photos(representatives)
    except (OSError, RuntimeError, ValueError) as exc:
        typer.echo(str(exc), err=True)
        raise typer.Exit(1) from None
    undated = sum(photo.captured_at is None for photo in photos)
    typer.echo(
        f"扫描 {len(photos)} 张照片，得到 {len(stacks)} 个堆栈。{undated} 张缺少拍摄时间。"
    )
