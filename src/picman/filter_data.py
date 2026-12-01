"""Portable, resumable photo-filter result files and agent handoff prompts."""

from __future__ import annotations

import json
import re
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath
from tempfile import NamedTemporaryFile
from typing import Any, Iterable

from .photos import discover_photos


FILTER_DIR = ".picman-filters"
FILTER_SCHEMA = "picman.filter/v1"
RECORD_STATUSES = frozenset({"pending", "complete", "error"})


def _timestamp() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _validate_name(name: str) -> str:
    name = name.strip()
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,63}", name):
        raise ValueError(
            "Filter name must use 1-64 letters, numbers, dots, underscores, or hyphens."
        )
    return name


def filter_paths(source: Path, name: str) -> tuple[Path, Path]:
    """Return the JSON result path and the agent prompt path for one filter."""
    name = _validate_name(name)
    directory = source.resolve() / FILTER_DIR
    if directory.is_symlink():
        raise ValueError(f"Refusing to use a symlinked filter directory: {directory}")
    return directory / f"{name}.json", directory / f"{name}.prompt.md"


def _relative_key(source: Path, asset: Path) -> str:
    try:
        relative = asset.resolve().relative_to(source.resolve())
    except ValueError:
        raise ValueError(f"{asset} is outside the filter directory {source}.") from None
    key = relative.as_posix()
    if not key or key == "." or ".." in PurePosixPath(key).parts:
        raise ValueError(f"Invalid photo path for a filter: {asset}")
    return key


def _photo_records(source: Path, *, recursive: bool) -> dict[str, dict[str, Any]]:
    records: dict[str, dict[str, Any]] = {}
    for photo in discover_photos(source, recursive=recursive, read_capture_times=False):
        for asset in photo.paths:
            records[_relative_key(source, asset)] = {
                "status": "pending",
                "result": {},
                "updated_at": None,
            }
    return dict(sorted(records.items(), key=lambda item: item[0].casefold()))


def _prompt_text(
    name: str,
    description: str,
    prompt: str,
    result_file: Path,
    prompt_file: Path,
) -> str:
    task = (
        prompt.strip()
        or description.strip()
        or "(Describe the selection or tagging task here.)"
    )
    return f"""# PicMan photo filter: {name}

{task}

## Files

- Results: `{result_file.name}`
- This brief: `{prompt_file.name}`
- Photo keys are paths relative to the folder containing `{FILTER_DIR}`, using `/` separators.

## Processing contract

1. Read the JSON result file and process records whose `status` is `pending` or `error`.
2. Do not add, rename, or remove photo keys. Treat `schema`, `filter`, and existing completed results as user data.
3. For each processed photo, keep `status` as `complete` and write a JSON object to `result`.
4. On failure, use `status: "error"` and put a short `error` string in `result`.
5. Leave unprocessed photos as `pending` or `error`. The file can be resumed at any time.
6. Write the JSON atomically after each photo or small batch. Keep UTF-8 JSON valid at every save.

The `result` object is intentionally open-ended. Use only the fields needed by the task. Common conventions are
`score` (0-100), `label`/`suggested_label` (for example `Select` or `Reject`), `tags` (a string array), and
`comment` (a short explanation). The field names can be changed as long as the task brief and later application
settings agree.

Do not edit the images, XMP metadata, or Bridge state unless the user explicitly asks for that separate action.
"""


def new_filter(
    source: Path,
    name: str,
    *,
    description: str = "",
    prompt: str = "",
    method: str | None = None,
    recursive: bool = False,
    apply_defaults: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Create a resumable per-evidence JSON filter and a companion prompt."""
    source = source.resolve()
    name = _validate_name(name)
    result_file, prompt_file = filter_paths(source, name)
    if result_file.exists() or prompt_file.exists():
        raise FileExistsError(result_file if result_file.exists() else prompt_file)

    now = _timestamp()
    document: dict[str, Any] = {
        "schema": FILTER_SCHEMA,
        "filter": {
            "name": name,
            "description": description.strip(),
            "prompt": prompt.strip(),
            "method": (method or "custom").strip() or "custom",
            "recursive": recursive,
            "created_at": now,
            "updated_at": now,
            "apply_defaults": apply_defaults or {},
        },
        "photos": _photo_records(source, recursive=recursive),
    }
    write_filter(result_file, document, overwrite=False)
    prompt_file.parent.mkdir(parents=True, exist_ok=True)
    prompt_file.write_text(
        _prompt_text(name, description, prompt, result_file, prompt_file),
        encoding="utf-8",
        newline="\n",
    )
    return document


def ensure_filter(
    source: Path,
    name: str,
    *,
    description: str = "",
    prompt: str = "",
    method: str | None = None,
    recursive: bool = False,
    apply_defaults: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Open an existing filter or create it, adding newly discovered photos as pending."""
    source = source.resolve()
    name = _validate_name(name)
    result_file, prompt_file = filter_paths(source, name)
    if not result_file.exists():
        return new_filter(
            source,
            name,
            description=description,
            prompt=prompt,
            method=method or "custom",
            recursive=recursive,
            apply_defaults=apply_defaults,
        )

    document = read_filter(result_file)
    metadata = document["filter"]
    existing_method = str(metadata.get("method") or "custom")
    if method is not None and existing_method != (method.strip() or "custom"):
        raise ValueError(
            f"Filter {result_file} uses method {existing_method!r}; choose a new filter name "
            f"to store results from {method!r}."
        )
    existing_recursive = bool(metadata.get("recursive", False))
    if recursive and not existing_recursive:
        metadata["recursive"] = True

    records = document["photos"]
    for key, record in _photo_records(
        source, recursive=bool(metadata.get("recursive", recursive))
    ).items():
        records.setdefault(key, record)
    document["photos"] = dict(
        sorted(records.items(), key=lambda item: item[0].casefold())
    )
    if description.strip() and not metadata.get("description"):
        metadata["description"] = description.strip()
    if prompt.strip() and not metadata.get("prompt"):
        metadata["prompt"] = prompt.strip()
    if apply_defaults:
        metadata["apply_defaults"] = apply_defaults
    metadata["updated_at"] = _timestamp()
    write_filter(result_file, document)
    if not prompt_file.exists():
        prompt_file.write_text(
            _prompt_text(name, description, prompt, result_file, prompt_file),
            encoding="utf-8",
            newline="\n",
        )
    return document


def read_filter(path: Path) -> dict[str, Any]:
    """Read and validate the stable parts of a filter document."""
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise ValueError(f"Filter {path} is not valid JSON: {exc}") from None
    if not isinstance(data, dict) or data.get("schema") != FILTER_SCHEMA:
        raise ValueError(f"Unsupported or invalid photo filter: {path}")
    metadata = data.get("filter")
    photos = data.get("photos")
    if not isinstance(metadata, dict) or not isinstance(photos, dict):
        raise ValueError(f"Filter {path} must contain filter and photos objects.")
    if not isinstance(metadata.get("name"), str) or not metadata["name"].strip():
        raise ValueError(f"Filter {path} has no valid filter.name.")
    for relative, record in photos.items():
        normalized = relative.replace("\\", "/") if isinstance(relative, str) else ""
        if (
            not isinstance(relative, str)
            or not relative
            or relative != normalized
            or normalized.startswith("/")
            or any(part in {"", ".", ".."} for part in normalized.split("/"))
        ):
            raise ValueError(f"Invalid photo key in {path}: {relative!r}")
        if not isinstance(record, dict):
            raise ValueError(f"Invalid photo record in {path}: {relative!r}")
        if record.get("status") not in RECORD_STATUSES:
            raise ValueError(
                f"Invalid status for {relative!r}; choose pending, complete, or error."
            )
        if not isinstance(record.get("result", {}), dict):
            raise ValueError(f"Photo result for {relative!r} must be a JSON object.")
    return data


def write_filter(
    path: Path, document: dict[str, Any], *, overwrite: bool = True
) -> None:
    """Atomically save a filter without leaving a truncated JSON file on failure."""
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = None
    try:
        with NamedTemporaryFile(
            "w", encoding="utf-8", newline="\n", dir=path.parent, delete=False
        ) as stream:
            temporary = Path(stream.name)
            json.dump(document, stream, ensure_ascii=False, indent=2, allow_nan=False)
            stream.write("\n")
            stream.flush()
        if not overwrite and path.exists():
            raise FileExistsError(path)
        temporary.replace(path)
    finally:
        if temporary:
            temporary.unlink(missing_ok=True)


def update_records(
    source: Path,
    document: dict[str, Any],
    assets: Iterable[Path],
    *,
    status: str,
    result: dict[str, Any],
) -> list[str]:
    """Update every asset in one capture and persist its result in memory."""
    if status not in RECORD_STATUSES:
        raise ValueError(f"Unsupported record status: {status}")
    keys = []
    now = _timestamp()
    for asset in assets:
        key = _relative_key(source, asset)
        record = document["photos"].setdefault(
            key, {"status": "pending", "result": {}, "updated_at": None}
        )
        record["status"] = status
        record["result"] = dict(result)
        record["updated_at"] = now
        keys.append(key)
    document["filter"]["updated_at"] = now
    return keys


def update_photo_result(
    document: dict[str, Any],
    relative: str,
    *,
    status: str,
    result: dict[str, Any],
    error: str | None = None,
) -> None:
    """Update one asset record addressed by its relative filter key."""
    if status not in RECORD_STATUSES:
        raise ValueError(f"Unsupported record status: {status}")
    photos = document.get("photos")
    if not isinstance(photos, dict):
        raise ValueError("Filter document has no photos object.")
    if relative not in photos:
        raise KeyError(relative)
    record = photos[relative]
    if not isinstance(record, dict):
        raise ValueError(f"Invalid photo record for {relative!r}")
    record["status"] = status
    record["result"] = dict(result)
    record["updated_at"] = _timestamp()
    if error is not None:
        record["error"] = error
    else:
        record.pop("error", None)
