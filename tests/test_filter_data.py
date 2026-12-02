from __future__ import annotations

import json
import re
from pathlib import Path

import pytest
from PIL import Image
from typer.testing import CliRunner

from picman.filter_commands import filter_app
from picman.main import app
from picman.filter_data import (
    FILTER_SCHEMA,
    ensure_filter,
    filter_paths,
    new_filter,
    read_filter,
    update_photo_result,
    write_filter,
)


AGENT_FILTER_NAME = "task-20261202-120000"


NONCANONICAL_PHOTO_KEYS = [
    "../outside.jpg",
    "/etc/passwd",
    "a\\b.jpg",
    "a//b.jpg",
    "a/",
    "./a.jpg",
    "a/./b.jpg",
    "a/../b.jpg",
    "C:/photos/image.jpg",
    "C:photos/image.jpg",
    "a\nb.jpg",
]


def _photo(path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", (8, 8), "white").save(path)


def test_new_filter_has_flexible_per_image_pending_records(tmp_path):
    _photo(tmp_path / "景色 one.jpg")
    _photo(tmp_path / "sub" / "portrait.png")

    document = new_filter(
        tmp_path,
        "landscape",
        description="Find landscape photos",
        prompt="Mark landscape scenes and explain why.",
        recursive=True,
        method="agent",
    )

    assert document["schema"] == FILTER_SCHEMA
    metadata = document["filter"]
    assert metadata["name"] == "landscape"
    assert metadata["description"] == "Find landscape photos"
    assert metadata["prompt"] == "Mark landscape scenes and explain why."
    assert metadata["method"] == "agent"
    assert metadata["recursive"] is True
    assert metadata["created_at"]
    assert metadata["updated_at"] == metadata["created_at"]
    assert metadata["apply_defaults"] == {}
    assert set(document["photos"]) == {"景色 one.jpg", "sub/portrait.png"}
    assert all(
        row["status"] == "pending" and row["result"] == {} and row["updated_at"] is None
        for row in document["photos"].values()
    )
    result_path, prompt_path = filter_paths(tmp_path, "landscape")
    assert read_filter(result_path) == document
    assert not prompt_path.exists()
    assert json.loads(result_path.read_text(encoding="utf-8"))["filter"]["prompt"] == (
        "Mark landscape scenes and explain why."
    )
    with pytest.raises(FileExistsError):
        new_filter(tmp_path, "landscape")


def test_ensure_filter_adds_new_paths_and_preserves_completed_results(tmp_path):
    _photo(tmp_path / "first.jpg")
    document = ensure_filter(tmp_path, "review", method="sharpness")
    original = document["photos"]["first.jpg"]["updated_at"]
    update_photo_result(
        document,
        "first.jpg",
        status="complete",
        result={"score": 93.2, "tag": ["favorite"], "comment": "clear and well framed"},
    )
    result_path, _ = filter_paths(tmp_path, "review")
    write_filter(result_path, document)

    _photo(tmp_path / "second.jpg")
    _photo(tmp_path / "nested" / "third.jpg")
    reopened = ensure_filter(tmp_path, "review", recursive=True)

    assert reopened["filter"]["method"] == "sharpness"
    assert reopened["filter"]["recursive"] is True
    assert reopened["photos"]["first.jpg"]["status"] == "complete"
    assert reopened["photos"]["first.jpg"]["result"]["tag"] == ["favorite"]
    assert reopened["photos"]["first.jpg"]["updated_at"] != original
    assert reopened["photos"]["second.jpg"]["status"] == "pending"
    assert reopened["photos"]["nested/third.jpg"]["status"] == "pending"


@pytest.mark.parametrize(
    "bad_path",
    NONCANONICAL_PHOTO_KEYS,
)
def test_read_filter_rejects_noncanonical_photo_keys(tmp_path, bad_path):
    document = {
        "schema": FILTER_SCHEMA,
        "filter": {"name": "safe"},
        "photos": {
            bad_path: {"status": "pending", "result": {}},
        },
    }
    path = tmp_path / "bad.json"
    path.write_text(json.dumps(document), encoding="utf-8")

    with pytest.raises(ValueError):
        read_filter(path)


@pytest.mark.parametrize("status", ["pending", "complete", "error"])
def test_update_photo_result_supports_all_statuses(tmp_path, status):
    _photo(tmp_path / "photo.jpg")
    document = ensure_filter(tmp_path, "status")
    update_photo_result(
        document,
        "photo.jpg",
        status=status,
        result={"labels": ["outdoor", "portrait"], "score": 0.75, "extra": {"foo": 1}},
        error="decoder warning" if status == "error" else None,
    )
    row = document["photos"]["photo.jpg"]
    assert row["status"] == status
    assert row["result"]["extra"] == {"foo": 1}
    if status == "error":
        assert row["error"] == "decoder warning"


def test_update_photo_result_round_trips_arbitrary_result_and_clears_stale_error(
    tmp_path,
):
    _photo(tmp_path / "photo.jpg")
    document = ensure_filter(tmp_path, "agent-result")
    update_photo_result(
        document,
        "photo.jpg",
        status="error",
        result={"reason": "temporary failure"},
        error="temporary failure",
    )
    update_photo_result(
        document,
        "photo.jpg",
        status="complete",
        result={
            "tags": ["landscape", "sunset"],
            "quality": {"composition": 0.9, "sharpness": 0.8},
            "agent_note": None,
        },
    )

    result_path, _ = filter_paths(tmp_path, "agent-result")
    write_filter(result_path, document)
    row = read_filter(result_path)["photos"]["photo.jpg"]

    assert row["status"] == "complete"
    assert row["result"] == {
        "tags": ["landscape", "sunset"],
        "quality": {"composition": 0.9, "sharpness": 0.8},
        "agent_note": None,
    }
    assert row["updated_at"]
    assert "error" not in row


def test_invalid_filter_names_and_symlinked_filter_directory_are_rejected(tmp_path):
    for name in ("../escape", "", "bad/name", "x" * 65):
        with pytest.raises(ValueError):
            filter_paths(tmp_path, name)

    outside = tmp_path / "outside"
    outside.mkdir()
    link = tmp_path / ".picman-filters"
    try:
        link.symlink_to(outside, target_is_directory=True)
    except OSError:
        pytest.skip("Symlinks are unavailable in this environment")
    with pytest.raises(ValueError):
        filter_paths(tmp_path, "safe")


def test_write_filter_rejects_non_json_and_does_not_damage_existing_file(tmp_path):
    _photo(tmp_path / "photo.jpg")
    document = ensure_filter(tmp_path, "safe")
    path, _ = filter_paths(tmp_path, "safe")
    before = path.read_bytes()

    document["photos"]["photo.jpg"]["result"] = {"not-a-number": float("nan")}
    with pytest.raises(ValueError):
        write_filter(path, document)
    assert path.read_bytes() == before


def test_update_requires_an_existing_photo_record(tmp_path):
    document = {"schema": FILTER_SCHEMA, "filter": {"name": "safe"}, "photos": {}}
    with pytest.raises(KeyError):
        update_photo_result(document, "missing.jpg", status="complete", result={})


def test_filter_cli_lists_and_inspects_agent_work_without_creation(tmp_path):
    _photo(tmp_path / "first.jpg")
    document = new_filter(
        tmp_path,
        AGENT_FILTER_NAME,
        description="Find portraits",
        prompt="Mark clear portraits and add keywords.",
        method="agent",
    )
    result_path, prompt_path = filter_paths(tmp_path, AGENT_FILTER_NAME)
    assert result_path.exists()
    assert not prompt_path.exists()
    assert read_filter(result_path) == document

    runner = CliRunner()
    listed = runner.invoke(app, ["filter", "list", "--source-dir", str(tmp_path)])
    assert listed.exit_code == 0, listed.output
    assert f"{AGENT_FILTER_NAME}: 1 files" in listed.output

    status = runner.invoke(
        app,
        [
            "filter",
            "status",
            "--name",
            AGENT_FILTER_NAME,
            "--source-dir",
            str(tmp_path),
        ],
    )
    assert status.exit_code == 0, status.output
    assert "pending: 1" in status.output
    assert "Instructions: filter.prompt in the JSON file" in status.output


def test_cli_hides_standalone_selection_and_filter_creation():
    assert "select" not in {command.name for command in app.registered_commands}
    assert "init" not in {command.name for command in filter_app.registered_commands}

    runner = CliRunner()
    select_help = runner.invoke(app, ["select", "--help"])
    assert select_help.exit_code == 2
    assert "No such command 'select'" in select_help.output

    filter_init = runner.invoke(
        app,
        ["filter", "init", "--name", "landscapes"],
    )
    assert filter_init.exit_code == 2
    assert "No such command 'init'" in filter_init.output


def test_repository_schema_and_template_match_filter_contract():
    root = Path(__file__).resolve().parents[1]
    schema_path = root / "skills/picman-filter/references/picman-filter-v1.schema.json"
    template_path = root / "skills/picman-filter/assets/picman-filter-v1.json"

    schema = json.loads(schema_path.read_text(encoding="utf-8"))
    template = read_filter(template_path)

    assert schema["$schema"] == "https://json-schema.org/draft/2020-12/schema"
    assert schema["properties"]["schema"]["const"] == FILTER_SCHEMA
    assert set(schema["required"]) <= set(template)
    assert template["schema"] == FILTER_SCHEMA
    assert template["filter"]["prompt"]
    assert re.fullmatch(r"task-\d{8}-\d{6}", template["filter"]["name"])
    assert "tag" not in template["photos"]["IMG_1001.JPG"]["result"]
    assert template["photos"]["IMG_1001.JPG"]["result"]["suggested_label"] == "Select"


@pytest.mark.parametrize("bad_path", NONCANONICAL_PHOTO_KEYS)
def test_repository_schema_rejects_noncanonical_photo_keys(bad_path):
    root = Path(__file__).resolve().parents[1]
    schema_path = root / "skills/picman-filter/references/picman-filter-v1.schema.json"
    schema = json.loads(schema_path.read_text(encoding="utf-8"))

    pattern = schema["properties"]["photos"]["propertyNames"]["pattern"]
    assert re.search(pattern, bad_path) is None
    assert re.search(pattern, "photos/day-1/IMG_1001.JPG") is not None
