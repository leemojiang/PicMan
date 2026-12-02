"""Create resumable photo-filter results for directory-wide culling."""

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
from .filter_data import (
    ensure_filter,
    filter_paths,
    read_filter,
    update_records,
    write_filter,
)
from .llm_config import LLMConfig
from .photo_metadata import find_xmp_sidecars, write_select_labels
from .photo_scoring import SCORING_METHODS, SCORING_REVISIONS, score_photo
from .photos import RAW_SUFFIXES, Photo, PreviewError, discover_photos, load_preview
from .stack_manifest import read_stacks
from .xmp_metadata import read_xmp_metadata


class StackPolicy(str, Enum):
    SKIP = "skip"
    SELECTED = "selected"
    ALL = "all"


def scoring_config(method: str, *, require: bool = True) -> LLMConfig | None:
    """Validate a scoring method and load credentials only for the LLM filter."""
    if method not in SCORING_METHODS:
        choices = "、".join(SCORING_METHODS)
        raise typer.BadParameter(f"请选择 {choices}。", param_hint="--method")
    if method != "llm":
        return None
    if not require:
        return None
    # Avoid loading an optional configuration until a photo really needs it.
    from .llm_config import load_llm_config

    return load_llm_config()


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
    """Apply Select to every asset in each capture, including RAW sidecars."""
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


def _relative(source: object, asset: object) -> str:
    # Path is imported lazily through the concrete values to keep this helper readable.
    return asset.resolve().relative_to(source.resolve()).as_posix()


def _cached_score(
    document: dict[str, object], source: object, photo: Photo, method: str
) -> float | None:
    records = document["photos"]
    assert isinstance(records, dict)
    revision = SCORING_REVISIONS.get(method)
    values = []
    for asset in photo.paths:
        record = records.get(_relative(source, asset))
        if not isinstance(record, dict) or record.get("status") != "complete":
            return None
        result = record.get("result")
        if not isinstance(result, dict) or result.get("method") != method:
            return None
        if revision is not None and result.get("scoring_revision") != revision:
            return None
        score = result.get("score")
        if type(score) not in (int, float):
            return None
        values.append(float(score))
    return max(values) if values else None


def _score_candidates(
    source: object,
    document: dict[str, object],
    filter_file: object,
    photos: list[Photo],
    method: str,
    config: LLMConfig | None,
    *,
    rescore: bool,
) -> tuple[list[tuple[Photo, float]], int, int]:
    ranked = []
    cached = 0
    failed = 0
    revision = SCORING_REVISIONS.get(method)
    for photo in tqdm(
        photos, desc="Scoring uncached photos", unit="photo", disable=None
    ):
        score = None if rescore else _cached_score(document, source, photo, method)
        if score is not None:
            ranked.append((photo, score))
            cached += 1
            continue
        try:
            preview = load_preview(photo)
            with preview:
                score = score_photo(preview, method, config)
        except (PreviewError, RuntimeError, ValueError) as exc:
            update_records(
                source,
                document,
                photo.paths,
                status="error",
                result={"method": method, "error": str(exc)},
            )
            write_filter(filter_file, document)
            failed += 1
            typer.echo(f"跳过 {photo.paths[0].name}: {exc}", err=True)
            continue
        result = {"score": score, "method": method}
        if revision is not None:
            result["scoring_revision"] = revision
        update_records(
            source,
            document,
            photo.paths,
            status="complete",
            result=result,
        )
        # Persist after every completed image so an interrupted run is resumable.
        write_filter(filter_file, document)
        ranked.append((photo, score))
    return ranked, cached, failed


def _apply_rank_hints(
    source: object,
    document: dict[str, object],
    filter_file: object,
    ranked: list[tuple[Photo, float]],
    *,
    select_percent: float,
    reject_percent: float,
    min_score: float,
) -> list[tuple[Photo, float, int, str]]:
    ordered = sorted(ranked, key=lambda item: item[1], reverse=True)
    count = len(ordered)
    select_count = ceil(count * select_percent / 100) if select_percent else 0
    reject_count = ceil(count * reject_percent / 100) if reject_percent else 0
    rows = []
    for index, (photo, score) in enumerate(ordered):
        rank = index + 1
        percentile = (
            100.0 if count == 1 else round(100 * (count - index - 1) / (count - 1), 2)
        )
        suggested = ""
        if index < select_count and score >= min_score:
            suggested = "Select"
        elif index >= count - reject_count:
            suggested = "Reject"
        records = document["photos"]
        assert isinstance(records, dict)
        for asset in photo.paths:
            record = records[_relative(source, asset)]
            assert isinstance(record, dict)
            result = dict(record["result"])
            result.update(
                {
                    "score": score,
                    "rank": rank,
                    "percentile": percentile,
                    "suggested_label": suggested,
                }
            )
            record["result"] = result
        rows.append((photo, score, rank, suggested))
    write_filter(filter_file, document)
    return rows


def select_photos(
    source: SourceArgument = None,
    method: Annotated[
        str,
        typer.Option(
            help="评分方式，默认 sharpness；local 可用，llm 仅保留为实验功能。"
        ),
    ] = "sharpness",
    filter_name: Annotated[
        str,
        typer.Option(
            "--filter-name",
            "-f",
            help="结果 filter 名称；默认与 method 相同。同名 filter 会断点续算。",
        ),
    ] = "",
    select_percent: Annotated[
        float,
        typer.Option(
            "--select-percent",
            "--top-percent",
            min=0,
            max=100,
            help="仅写入 Select 建议的前百分比，不直接修改 Bridge 标签。",
        ),
    ] = 10,
    reject_percent: Annotated[
        float,
        typer.Option(
            min=0,
            max=100,
            help="仅写入 Reject 建议的后百分比，不直接修改 Bridge 标签。",
        ),
    ] = 20,
    min_score: Annotated[
        float, typer.Option(min=0, max=100, help="生成 Select 建议所需的最低分。")
    ] = 0,
    stack_policy: Annotated[
        StackPolicy,
        typer.Option(
            help="组内策略：skip 跳过已分组照片，selected 只处理组内已有 Select，all 全部处理。"
        ),
    ] = StackPolicy.SKIP,
    recursive: Annotated[
        bool, typer.Option(help="递归处理子目录，filter 路径仍相对源目录。")
    ] = False,
    rescore: Annotated[
        bool, typer.Option(help="忽略已有 complete 缓存并重新计算所有候选照片。")
    ] = False,
    dry_run: Annotated[
        bool,
        typer.Option(
            "--debug",
            "--dry-run",
            help="显示结果但仍会更新 filter 缓存；不会修改任何 Bridge/XMP 标签。",
        ),
    ] = False,
    source_dir: SourceOption = None,
    yes: YesOption = False,
):
    """Score a folder into .picman-filters without directly writing photo labels."""
    try:
        source = resolve_source(source, source_dir)
        if not confirm_paths(source, debug=dry_run, yes=yes):
            return
        scoring_config(method)
        name = filter_name.strip() or method
        description = (
            f"PicMan {method} culling scores and suggested Select/Reject labels."
        )
        defaults = {
            "threshold": {
                "field": "score",
                "operator": ">=",
                "value": 50,
                "selected_label": "Select",
                "unselected_label": "Reject",
            },
            "rating": {"field": "score", "minimum": 0, "maximum": 100},
        }
        document = ensure_filter(
            source,
            name,
            description=description,
            method=method,
            recursive=recursive,
            apply_defaults=defaults,
        )
        result_file, _ = filter_paths(source, name)
        photos = discover_photos(source, recursive=recursive, read_capture_times=False)
        candidates = culling_candidates(photos, stack_policy)
        config = None
        if method == "llm":
            from .llm_config import load_llm_config

            config = load_llm_config()
        ranked, cached, failed = _score_candidates(
            source,
            document,
            result_file,
            candidates,
            method,
            config,
            rescore=rescore,
        )
        rows = _apply_rank_hints(
            source,
            document,
            result_file,
            ranked,
            select_percent=select_percent,
            reject_percent=reject_percent,
            min_score=min_score,
        )
        for photo, score, rank, suggested in rows:
            paths = ", ".join(str(path.relative_to(source)) for path in photo.paths)
            label = f" [{suggested}]" if suggested else ""
            typer.echo(f"{score:6.2f}  {paths}  #{rank}{label}")
        document = read_filter(result_file)
        records = document["photos"]
        assert isinstance(records, dict)
        statuses = {"pending": 0, "complete": 0, "error": 0}
        for record in records.values():
            if isinstance(record, dict) and record.get("status") in statuses:
                statuses[record["status"]] += 1
        mode = "预览" if dry_run else "已更新"
        typer.echo(
            f"扫描 {len(photos)} 张照片，候选 {len(candidates)} 张；"
            f"缓存命中 {cached} 张，新算 {len(ranked) - cached} 张，失败 {failed} 张。"
        )
        typer.echo(
            f"{mode} filter: {result_file}（pending {statuses['pending']}，"
            f"complete {statuses['complete']}，error {statuses['error']}）。"
        )
        if dry_run:
            typer.echo("预览模式未写入 Bridge/XMP 标签。")
    except (OSError, RuntimeError, ValueError) as exc:
        typer.echo(str(exc), err=True)
        raise typer.Exit(1) from None
