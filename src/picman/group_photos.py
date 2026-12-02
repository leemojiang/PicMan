"""Plan similar-photo stacks for Adobe Bridge."""

from collections import defaultdict
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from importlib.resources import files
from itertools import count
from pathlib import Path
from typing import Annotated, Any

from PIL import Image
import typer
from tqdm import tqdm

from .cli_paths import (
    SourceArgument,
    SourceOption,
    YesOption,
    confirm_paths,
    resolve_source,
)
from .filter_data import filter_document, filter_paths, update_records, write_filter
from .photos import Photo, PreviewError, discover_photos, load_preview
from .select_photos import label_photos, rank_photos, scoring_config
from .stack_manifest import MANIFEST_NAME, write_stacks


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


def export_bridge_script(path: Path) -> None:
    content = files("picman").joinpath("picman_bridge.jsx").read_bytes()
    try:
        with path.open("xb") as stream:
            stream.write(content)
    except FileExistsError:
        if path.read_bytes() != content:
            raise ValueError(f"{path} 已存在，请选择新的脚本路径。") from None
    typer.echo(f"Bridge 脚本位于 {path}，请放入 Bridge 的 Startup Scripts 文件夹。")


def _record_stack_scores(
    source: Path,
    document: dict[str, Any],
    stack_number: int,
    stack: list[Photo],
    ranked: list[tuple[Photo, float]],
) -> None:
    unscored = set(stack)
    for rank, (photo, score) in enumerate(ranked, 1):
        unscored.remove(photo)
        result = {
            "stack": stack_number,
            "score": score,
            "rank": rank,
            "select": rank == 1,
        }
        if rank == 1:
            result["suggested_label"] = "Select"
        update_records(source, document, photo.paths, status="complete", result=result)
    for photo in stack:
        if photo in unscored:
            update_records(
                source,
                document,
                photo.paths,
                status="error",
                result={"stack": stack_number, "error": "Could not load photo preview."},
            )


def _save_group_filter(source: Path, document: dict[str, Any]) -> None:
    base = document["filter"]["name"]
    for attempt in count(1):
        name = base if attempt == 1 else f"{base}-{attempt}"
        path, _ = filter_paths(source, name)
        document["filter"]["name"] = name
        try:
            write_filter(path, document, overwrite=False)
        except FileExistsError:
            continue
        typer.echo(f"已写入 filter {path}")
        return


def group_photos(
    source: SourceArgument = None,
    seconds: Annotated[
        float, typer.Option(min=0, max=86400, help="同组首尾拍摄时间最大间隔（秒）。")
    ] = 12,
    min_similarity: Annotated[
        float, typer.Option(min=0.01, max=1, help="同组照片的最低画面相似度。")
    ] = 0.81,
    select: Annotated[
        bool, typer.Option(help="在每个堆栈内评分，保存 filter，并标记代表为 Select。")
    ] = False,
    method: Annotated[
        str,
        typer.Option(help="启用 --select 后使用的评分方式：local、sharpness 或 llm。"),
    ] = "sharpness",
    recursive: Annotated[
        bool, typer.Option(help="扫描子目录，每个目录分别建立堆栈。")
    ] = False,
    dry_run: Annotated[
        bool,
        typer.Option("--debug", "--dry-run", help="预览堆栈和代表，不写清单、filter 或标签。"),
    ] = False,
    bridge_script: Annotated[
        Path | None,
        typer.Option(
            dir_okay=False,
            help="只导出 Bridge 的一次性安装脚本到指定 .jsx 路径。",
        ),
    ] = None,
    source_dir: SourceOption = None,
    yes: YesOption = False,
):
    try:
        if bridge_script is not None:
            export_bridge_script(bridge_script)
            return
        source_dir = resolve_source(source, source_dir)
        if not confirm_paths(source_dir, debug=dry_run, yes=yes):
            return
        config = scoring_config(method) if select else None
        photos = discover_photos(source_dir, recursive=recursive)
        stacks = group_similar(photos, timedelta(seconds=seconds), min_similarity)
        manifests: dict[Path, list[tuple[Path, ...]]] = {
            photo.paths[0].parent: [] for photo in photos
        }
        manifests.setdefault(source_dir, [])
        document = None
        if select and not dry_run:
            timestamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
            document = filter_document(
                f"group-{method}-{timestamp}",
                description="Scores and representatives for this PicMan grouping run.",
                method=method,
                recursive=recursive,
            )
        representatives = []
        for stack_number, stack in enumerate(stacks, 1):
            ranked = rank_photos(stack, method, config) if select else []
            if document is not None:
                _record_stack_scores(source_dir, document, stack_number, stack, ranked)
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
            if document is not None:
                _save_group_filter(source_dir, document)
            for directory, members in manifests.items():
                if write_stacks(directory, members):
                    typer.echo(f"已写入 {directory / MANIFEST_NAME}")
            label_photos(representatives)
    except (OSError, RuntimeError, ValueError) as exc:
        typer.echo(str(exc), err=True)
        raise typer.Exit(1) from None
    undated = sum(photo.captured_at is None for photo in photos)
    typer.echo(
        f"扫描 {len(photos)} 张照片，得到 {len(stacks)} 个堆栈。{undated} 张缺少拍摄时间。"
    )
