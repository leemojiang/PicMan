"""Automatically select photos after scoring the captures in a directory."""

from enum import Enum
from math import ceil
from typing import Annotated

import typer
from tqdm import tqdm

from .cli_paths import (
    SourceArgument,
    SourceOption,
    YesOption,
    confirm_paths,
    resolve_source,
)
from .llm_config import LLMConfig, load_llm_config
from .photo_metadata import find_xmp_sidecars, write_select_labels
from .photo_scoring import SCORING_METHODS, score_photo
from .photos import RAW_SUFFIXES, Photo, PreviewError, discover_photos, load_preview
from .stack_manifest import read_stacks
from .xmp_metadata import read_xmp_metadata


class StackPolicy(str, Enum):
    SKIP = "skip"
    SELECTED = "selected"
    ALL = "all"


def scoring_config(method: str) -> LLMConfig | None:
    if method not in SCORING_METHODS:
        raise typer.BadParameter(
            "请选择 local、sharpness 或 llm。", param_hint="--method"
        )
    return load_llm_config() if method == "llm" else None


def rank_photos(
    photos: list[Photo],
    method: str,
    config: LLMConfig | None,
) -> list[tuple[Photo, float]]:
    """Score each capture once and preserve input order on ties."""
    ranked = []
    for photo in tqdm(photos, desc="Scoring photos", unit="photo", disable=None):
        try:
            preview = load_preview(photo)
        except PreviewError as exc:
            typer.echo(f"跳过 {exc}", err=True)
            continue
        with preview:
            ranked.append((photo, score_photo(preview, method, config)))
    return sorted(ranked, key=lambda item: item[1], reverse=True)


def label_photos(photos: list[Photo]) -> None:
    assets = [path for photo in photos for path in photo.paths]
    raw = [path for path in assets if path.suffix.lower() in RAW_SUFFIXES - {".dng"}]
    write_select_labels(assets, raw)


def culling_candidates(photos: list[Photo], policy: StackPolicy) -> list[Photo]:
    if policy == StackPolicy.ALL:
        return photos

    by_asset = {asset: photo for photo in photos for asset in photo.paths}
    grouped = set()
    for directory in {asset.parent for asset in by_asset}:
        for stack in read_stacks(directory):
            captures = {by_asset[asset] for asset in stack if asset in by_asset}
            # A RAW/JPEG pair alone is one capture and needs no group filtering.
            if len(captures) > 1:
                grouped.update(captures)

    excluded = grouped
    if policy == StackPolicy.SELECTED and grouped:
        assets = [asset for photo in grouped for asset in photo.paths]
        sidecars = find_xmp_sidecars(assets)
        xmp = read_xmp_metadata(set(assets).union(*sidecars.values()))
        excluded = {
            photo
            for photo in grouped
            if not any(
                xmp[file].get("Label") == "Select"
                for asset in photo.paths
                for file in (asset, *sidecars[asset])
            )
        }
    return [photo for photo in photos if photo not in excluded]


def select_photos(
    source: SourceArgument = None,
    method: Annotated[
        str, typer.Option(help="评分方式：local、sharpness 或 llm。")
    ] = "local",
    top_percent: Annotated[
        float, typer.Option(min=0.01, max=100, help="最多选取得分最高的百分比。")
    ] = 20,
    min_score: Annotated[float, typer.Option(min=0, max=100, help="入选最低分。")] = 0,
    stack_policy: Annotated[
        StackPolicy,
        typer.Option(
            help="组内处理策略：skip 跳过组员，selected 只评已有 Select，all 逐张评分。"
        ),
    ] = StackPolicy.SKIP,
    recursive: Annotated[
        bool, typer.Option(help="把子目录照片纳入同一次排名。")
    ] = False,
    dry_run: Annotated[
        bool,
        typer.Option("--debug", "--dry-run", help="显示入选结果，预览模式不写标签。"),
    ] = False,
    source_dir: SourceOption = None,
    yes: YesOption = False,
):
    try:
        source_dir = resolve_source(source, source_dir)
        if not confirm_paths(source_dir, debug=dry_run, yes=yes):
            return
        config = scoring_config(method)
        photos = discover_photos(
            source_dir, recursive=recursive, read_capture_times=False
        )
        candidates = culling_candidates(photos, stack_policy)
        ranked = rank_photos(candidates, method, config)
        quota = ceil(len(ranked) * top_percent / 100)
        selected = [
            (photo, score) for photo, score in ranked[:quota] if score >= min_score
        ]
        for photo, score in selected:
            paths = ", ".join(str(path.relative_to(source_dir)) for path in photo.paths)
            typer.echo(f"{score:6.2f}  {paths}")
        if not dry_run:
            label_photos([photo for photo, _ in selected])
    except (OSError, RuntimeError, ValueError) as exc:
        typer.echo(str(exc), err=True)
        raise typer.Exit(1) from None
    verb = "拟标记" if dry_run else "已标记"
    typer.echo(
        f"扫描 {len(photos)} 张照片，按分组策略跳过 {len(photos) - len(candidates)} 张，"
        f"{len(ranked)}/{len(candidates)} 张候选完成评分，{verb} {len(selected)} 张为 Select。"
    )
