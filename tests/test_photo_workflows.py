from datetime import datetime, timedelta
import base64
import io
import json
import shutil
import subprocess
from pathlib import Path

import piexif
from PIL import Image, ImageDraw, ImageFilter
import pytest
from typer.testing import CliRunner

from picman.llm_config import LLMConfig
from picman.main import app
from picman.photo_metadata import run_exiftool
from picman.photo_scoring import score_photo


def _write_jpeg(path, seconds=0, *, different=False):
    image = Image.new("RGB", (256, 256), "#24344f")
    draw = ImageDraw.Draw(image)
    if different:
        draw.rectangle((0, 146, 256, 251), fill="#f6e4bc")
    else:
        draw.ellipse((10, 12, 150, 160), fill="#f6e4bc")
    date = datetime(2025, 9, 1) + timedelta(seconds=seconds)
    exif = piexif.dump(
        {
            "Exif": {
                piexif.ExifIFD.DateTimeOriginal: date.strftime(
                    "%Y:%m:%d %H:%M:%S"
                ).encode()
            }
        }
    )
    image.save(path, exif=exif)


def test_group_requires_both_similarity_and_time_and_keeps_raw_with_jpeg(tmp_path):
    _write_jpeg(tmp_path / "近景 1.jpg")
    (tmp_path / "近景 1.CR3").touch()
    _write_jpeg(tmp_path / "near2.jpg", 6)
    _write_jpeg(tmp_path / "too-late.jpg", 12)
    _write_jpeg(tmp_path / "different.jpg", 1, different=True)

    runner = CliRunner()
    result = runner.invoke(
        app, ["group", str(tmp_path), "--seconds", "8", "--select", "--dry-run"]
    )
    assert result.exit_code == 0, result.output
    assert "near2.jpg" in result.output
    assert "近景 1.CR3" in result.output
    assert "too-late.jpg" not in result.output
    assert "different.jpg" not in result.output
    manifest = tmp_path / ".picman-stacks.txt"
    assert not manifest.exists()

    result = runner.invoke(
        app, ["group", "--source-dir", str(tmp_path), "--seconds", "8", "--yes"]
    )
    assert result.exit_code == 0, result.output
    assert manifest.read_text().splitlines() == [
        "PICMAN_STACKS_V1",
        "%E8%BF%91%E6%99%AF%201.jpg\t%E8%BF%91%E6%99%AF%201.CR3\tnear2.jpg",
    ]


def test_select_caches_one_capture_result_for_both_raw_and_jpeg_assets(
    tmp_path, monkeypatch
):
    jpg = tmp_path / "同一张.jpg"
    raw = tmp_path / "同一张.NEF"
    _write_jpeg(jpg)
    raw.write_bytes(b"original raw data")
    calls = []

    def fake_score(preview, method, config):
        calls.append(method)
        return 77.5

    monkeypatch.setattr("picman.select_photos.score_photo", fake_score)
    command = [
        "select",
        "--source-dir",
        str(tmp_path),
        "--method",
        "sharpness",
        "--yes",
    ]
    runner = CliRunner()
    for _ in range(2):
        result = runner.invoke(app, command)
        assert result.exit_code == 0, result.output

    document = json.loads(
        (tmp_path / ".picman-filters" / "sharpness.json").read_text(encoding="utf-8")
    )
    assert calls == ["sharpness"]
    assert document["photos"]["同一张.jpg"]["status"] == "complete"
    assert document["photos"]["同一张.NEF"]["status"] == "complete"
    assert document["photos"]["同一张.jpg"]["result"]["score"] == 77.5
    assert document["photos"]["同一张.NEF"]["result"]["score"] == 77.5
    assert document["filter"]["apply_defaults"]["threshold"]["value"] == 50
    assert raw.read_bytes() == b"original raw data"


def test_missing_llm_config_creates_template(tmp_path, monkeypatch):
    from picman import llm_config

    config = tmp_path / "appdata" / "config.toml"
    monkeypatch.setattr(llm_config, "config_path", lambda: config)
    result = CliRunner().invoke(
        app, ["select", str(tmp_path), "--method", "llm", "--dry-run"]
    )
    assert result.exit_code == 1
    assert str(config) in result.output
    assert 'api_key = ""' in config.read_text()


def test_llm_sends_resized_image_to_configured_chat_endpoint(monkeypatch):
    def fake_open(request, timeout):
        assert request.full_url == "https://example.test/v1/chat/completions"
        assert request.headers["Authorization"] == "Bearer test-key"
        payload = json.loads(request.data)
        assert payload["model"] == "test-vision"
        img_url = payload["messages"][0]["content"][1]["image_url"]["url"]
        assert img_url.startswith("data:image/jpeg;base64,")
        with Image.open(
            io.BytesIO(base64.b64decode(img_url.split(",", 1)[1]))
        ) as image:
            assert image.size == (1024, 512)
        return io.BytesIO(
            json.dumps(
                {"choices": [{"message": {"content": '{"score": 81.5}'}}]}
            ).encode()
        )

    monkeypatch.setattr("picman.photo_scoring.urlopen", fake_open)
    preview = Image.new("RGB", (1600, 800))
    assert (
        score_photo(
            preview,
            "llm",
            LLMConfig("https://example.test/v1/", "test-key", "test-vision"),
        )
        == 81.5
    )


@pytest.mark.parametrize("command", ["group", "select"])
def test_photo_commands_confirm_resolved_current_directory(
    tmp_path, monkeypatch, command
):
    monkeypatch.chdir(tmp_path)
    _write_jpeg(tmp_path / "first.jpg")
    _write_jpeg(tmp_path / "second.jpg", 1)
    runner = CliRunner()
    declined = runner.invoke(app, [command], input="n\n")
    assert declined.exit_code == 0
    assert f"Source: {tmp_path}" in declined.output
    assert "Process?" in declined.output and "Abort" in declined.output
    assert "PICMAN_STACKS_V1" not in declined.output
    assert not (tmp_path / ".picman-stacks.txt").exists()

    preview = runner.invoke(app, [command, "--debug"])
    assert preview.exit_code == 0, preview.output
    assert "Process?" not in preview.output
    assert not (tmp_path / ".picman-stacks.txt").exists()


def test_date_moves_stack_and_sidecars_using_earliest_capture_day(tmp_path):
    source = tmp_path / "source"
    source.mkdir()
    target = tmp_path / "target"
    day = target / "2025-08-31"
    day.mkdir(parents=True)
    _write_jpeg(source / "first.jpg", -1)
    _write_jpeg(source / "after midnight.jpg", 1)
    (source / "first.CR3").write_bytes(b"raw")
    (source / "first.jpg.XMP").write_bytes(b"xmp")
    (source / ".picman-stacks.txt").write_text(
        "PICMAN_STACKS_V1\nafter%20midnight.jpg\tfirst.jpg\tfirst.CR3\n"
    )
    for filename in ("existing.jpg", "existing2.jpg"):
        _write_jpeg(day / filename)
    dest_manifest = day / ".picman-stacks.txt"
    dest_manifest.write_text("PICMAN_STACKS_V1\nexisting.jpg\texisting2.jpg\n")

    runner = CliRunner()
    args = ["date", "--source-dir", str(source), "--target-dir", str(target)]
    debug = runner.invoke(app, [*args, "--debug"])
    assert debug.exit_code == 0, debug.output
    assert (source / "first.jpg").exists()

    # A collision with any member keeps the complete stack at its source.
    (day / "first.CR3").write_bytes(b"existing RAW")
    skipped = runner.invoke(app, args, input="y\n\n")
    assert skipped.exit_code == 0, skipped.output
    assert "Skipping" in skipped.output
    assert (source / "after midnight.jpg").exists()
    assert "after%20midnight.jpg" not in dest_manifest.read_text()
    (day / "first.CR3").unlink()

    moved = runner.invoke(app, args, input="y\n\n")
    assert moved.exit_code == 0, moved.output
    assert {file.name for file in source.iterdir()} == {".picman-stacks.txt"}
    assert (source / ".picman-stacks.txt").read_text() == "PICMAN_STACKS_V1\n"
    assert (day / "first.jpg.XMP").read_bytes() == b"xmp"
    assert (day / "first.CR3").read_bytes() == b"raw"
    assert dest_manifest.read_text().splitlines() == [
        "PICMAN_STACKS_V1",
        "existing.jpg\texisting2.jpg",
        "after%20midnight.jpg\tfirst.jpg\tfirst.CR3",
    ]


@pytest.mark.skipif(
    not shutil.which("exiftool"), reason="ExifTool is required to set an embedded label"
)
def test_rate_keeps_select_pair_and_redistributes_mixed_stack(tmp_path):
    for name in ("picked.jpg", "unrated.jpg", "unrated2.jpg"):
        _write_jpeg(tmp_path / name)
    (tmp_path / "picked.NEF").write_bytes(b"raw")
    result = run_exiftool(
        ["-XMP-xmp:Label=Select", "-overwrite_original"], [tmp_path / "picked.jpg"]
    )
    assert result.returncode == 0
    manifest = tmp_path / ".picman-stacks.txt"
    manifest.write_text(
        "PICMAN_STACKS_V1\npicked.jpg\tpicked.NEF\tunrated.jpg\tunrated2.jpg\n"
    )
    result = CliRunner().invoke(app, ["rate", "--source-dir", str(tmp_path)])
    assert result.exit_code == 0, result.output
    assert (tmp_path / "picked.NEF").read_bytes() == b"raw"
    assert manifest.read_text().splitlines() == [
        "PICMAN_STACKS_V1",
        "picked.jpg\tpicked.NEF",
    ]
    assert (tmp_path / "pending" / ".picman-stacks.txt").read_text().splitlines() == [
        "PICMAN_STACKS_V1",
        "unrated.jpg\tunrated2.jpg",
    ]


def test_type_carries_photo_stack_for_video_pairs(tmp_path):
    for name in ("clip1", "clip2"):
        _write_jpeg(tmp_path / f"{name}.jpg")
        (tmp_path / f"{name}.mp4").write_bytes(b"video")
    manifest = tmp_path / ".picman-stacks.txt"
    manifest.write_text("PICMAN_STACKS_V1\nclip2.jpg\tclip1.jpg\n")
    result = CliRunner().invoke(
        app, ["type", "--source-dir", str(tmp_path)], input="y\n"
    )
    assert result.exit_code == 0, result.output
    assert manifest.read_text() == "PICMAN_STACKS_V1\n"
    assert (tmp_path / "Videos" / "clip1.mp4").exists()
    assert (tmp_path / "Videos" / ".picman-stacks.txt").read_text().splitlines() == [
        "PICMAN_STACKS_V1",
        "clip2.jpg\tclip1.jpg",
    ]


def test_group_select_scores_only_stack_members_with_sharpness_by_default(
    tmp_path,
    monkeypatch,
):
    _write_jpeg(tmp_path / "first.jpg")
    _write_jpeg(tmp_path / "second.jpg", 1)
    _write_jpeg(tmp_path / "outside.jpg", 60)
    methods = []

    def fake_score(preview, method, config):
        methods.append(method)
        return 80

    monkeypatch.setattr("picman.select_photos.score_photo", fake_score)
    result = CliRunner().invoke(app, ["group", str(tmp_path), "--select", "--debug"])
    assert result.exit_code == 0, result.output
    assert methods == ["sharpness", "sharpness"]
    assert "outside.jpg" not in result.output


@pytest.mark.parametrize(
    ("policy", "expected"),
    [
        ([], {"paired.jpg", "standalone.jpg", "nested/unguarded.jpg"}),
        (
            ["--stack-policy", "selected"],
            {"paired.jpg", "standalone.jpg", "picked.jpg", "nested/unguarded.jpg"},
        ),
        (
            ["--stack-policy", "all"],
            {
                "paired.jpg",
                "standalone.jpg",
                "picked.jpg",
                "other.jpg",
                "nested/unguarded.jpg",
                "nested/group1.jpg",
                "nested/group2.jpg",
            },
        ),
    ],
)
def test_select_applies_each_stack_policy_to_subdirectories(
    tmp_path,
    policy,
    expected,
):
    for name in ("picked.jpg", "other.jpg", "paired.jpg", "standalone.jpg"):
        _write_jpeg(tmp_path / name)
    for name in ("picked.NEF", "paired.CR3"):
        (tmp_path / name).touch()
    (tmp_path / "picked.NEF.XMP").write_text(
        '<rdf:Description xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#" '
        'xmlns:xmp="http://ns.adobe.com/xap/1.0/" xmp:Label="Select"/>'
    )
    (tmp_path / ".picman-stacks.txt").write_text(
        "PICMAN_STACKS_V1\nother.jpg\tpicked.jpg\tpicked.NEF\npaired.jpg\tpaired.CR3\n"
    )
    nested = tmp_path / "nested"
    nested.mkdir()
    for name in ("unguarded.jpg", "group1.jpg", "group2.jpg"):
        _write_jpeg(nested / name)
    (nested / ".picman-stacks.txt").write_text(
        "PICMAN_STACKS_V1\ngroup1.jpg\tgroup2.jpg\n"
    )

    runner = CliRunner()
    command = [
        "select",
        str(tmp_path),
        "--recursive",
        "--debug",
        "--top-percent",
        "100",
    ]
    result = runner.invoke(app, [*command, *policy])
    assert result.exit_code == 0, result.output
    shown = {
        line.split()[1].removesuffix(",").replace("\\", "/")
        for line in result.output.splitlines()
        if line.strip() and line.strip()[0].isdigit()
    }
    assert shown == expected


@pytest.mark.skipif(shutil.which("node") is None, reason="Node.js is not installed")
def test_bridge_startup_script_has_valid_javascript_syntax(tmp_path):
    source = Path(__file__).parents[1] / "src" / "picman" / "picman_bridge.jsx"
    script = tmp_path / "picman_bridge.js"
    shutil.copyfile(source, script)
    result = subprocess.run(
        ["node", "--check", str(script)], capture_output=True, text=True, check=False
    )
    assert result.returncode == 0, result.stderr


def test_sharpness_score_is_discriminating_and_penalizes_blur():
    sharp = Image.new("RGB", (640, 480), "#8899aa")
    draw = ImageDraw.Draw(sharp)
    for index in range(20):
        x = index * 30
        draw.rectangle(
            (x, 20, x + 25, 460), fill=(40 + index * 8, 70 + index * 5, 90 + index * 3)
        )
        draw.line((x, 0, x + 120, 479), fill="white", width=3)
    blurred = sharp.filter(ImageFilter.GaussianBlur(2.5))

    sharp_score = score_photo(sharp, "sharpness")
    blurred_score = score_photo(blurred, "sharpness")

    assert 20 < sharp_score < 95
    assert blurred_score < sharp_score
