from datetime import datetime, timedelta
import base64
import io
import json
import shutil

import piexif
from PIL import Image, ImageDraw
import pytest
from typer.testing import CliRunner

from picman.llm_config import LLMConfig
from picman.main import app
from picman.photo_metadata import run_exiftool
from picman.photo_scoring import score_photo
from picman.photos import discover_photos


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

    result = runner.invoke(app, ["group", str(tmp_path), "--seconds", "8"])
    assert result.exit_code == 0, result.output
    assert manifest.read_text().splitlines() == [
        "PICMAN_STACKS_V1",
        "%E8%BF%91%E6%99%AF%201.jpg\t%E8%BF%91%E6%99%AF%201.CR3\tnear2.jpg",
    ]


@pytest.mark.skipif(
    not shutil.which("exiftool"), reason="ExifTool is required for XMP writes"
)
def test_select_writes_embedded_jpeg_and_raw_sidecar_without_discarding_rating(
    tmp_path,
):
    jpg = tmp_path / "同一张.jpg"
    raw = tmp_path / "同一张.NEF"
    xmp = tmp_path / "同一张.XMP"
    _write_jpeg(jpg)
    raw.write_bytes(b"original raw data")
    result = run_exiftool(["-XMP-xmp:Rating=4"], [xmp])
    assert result.returncode == 0
    photos = discover_photos(tmp_path)
    assert len(photos) == 1
    command = ["select", str(tmp_path), "--method", "sharpness"]
    runner = CliRunner()
    for _ in range(2):
        result = runner.invoke(app, command)
        assert result.exit_code == 0, result.output

    result = run_exiftool(["-j", "-XMP-xmp:Label", "-XMP-xmp:Rating"], [jpg, xmp])
    embedded, sidecar = json.loads(result.stdout)
    assert embedded["Label"] == sidecar["Label"] == "Select"
    assert sidecar["Rating"] == 4
    assert raw.read_bytes() == b"original raw data"
    assert not list(tmp_path.glob("*_original"))
    assert discover_photos(tmp_path)[0].captured_at == datetime(2025, 9, 1)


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
