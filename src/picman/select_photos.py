"""Automatically select photos after scoring the captures in a directory."""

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
from .photo_metadata import write_select_labels
from .photo_scoring import SCORING_METHODS, score_photo
from .photos import RAW_SUFFIXES, Photo, PreviewError, discover_photos, load_preview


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


def select_photos(
    source: SourceArgument = None,
    method: Annotated[
        str, typer.Option(help="评分方式：local、sharpness 或 llm。")
    ] = "local",
    top_percent: Annotated[
        float, typer.Option(min=0.01, max=100, help="最多选取得分最高的百分比。")
    ] = 20,
    min_score: Annotated[float, typer.Option(min=0, max=100, help="入选最低分。")] = 0,
    recursive: Annotated[bool, typer.Option(help="同时扫描子目录。")] = False,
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
        ranked = rank_photos(photos, method, config)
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
        f"{len(ranked)}/{len(photos)} 张照片完成评分，{verb} {len(selected)} 张为 Select。"
    )
