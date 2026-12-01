"""PicMan's per-user configuration for OpenAI-compatible vision scoring."""

import os
import sys
import tomllib
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import urlsplit


_TEMPLATE = """[llm]
endpoint = "https://api.openai.com/v1"
api_key = ""
model = ""
"""


@dataclass(frozen=True)
class LLMConfig:
    endpoint: str
    api_key: str = field(repr=False)
    model: str


def config_path() -> Path:
    if sys.platform == "win32":
        base = Path(os.getenv("APPDATA") or Path.home() / "AppData" / "Roaming")
        return base / "PicMan" / "config.toml"
    if sys.platform == "darwin":
        return (
            Path.home() / "Library" / "Application Support" / "PicMan" / "config.toml"
        )
    base = Path(os.getenv("XDG_CONFIG_HOME") or Path.home() / ".config")
    return base / "picman" / "config.toml"


def load_llm_config() -> LLMConfig:
    path = config_path()
    try:
        with path.open("rb") as stream:
            settings = tomllib.load(stream).get("llm", {})
    except FileNotFoundError:
        path.parent.mkdir(parents=True, exist_ok=True)
        try:
            with os.fdopen(
                os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w"
            ) as stream:
                stream.write(_TEMPLATE)
        except FileExistsError:
            pass
        raise ValueError(
            f"请在 {path} 的 [llm] 中填写 endpoint、api_key 和视觉模型 model，再重试。"
        ) from None
    except tomllib.TOMLDecodeError:
        raise ValueError(f"配置 {path} 的 TOML 格式无效，请修正后重试。") from None

    keys = ("endpoint", "api_key", "model")
    if not isinstance(settings, dict) or any(
        not isinstance(settings.get(key), str) or not settings[key].strip()
        for key in keys
    ):
        raise ValueError(
            f"请在 {path} 的 [llm] 中填写 endpoint、api_key 和视觉模型 model。"
        )

    endpoint, api_key, model = (settings[key].strip() for key in keys)
    try:
        url = urlsplit(endpoint)
        valid_endpoint = (
            url.scheme in ("http", "https") and url.hostname and not url.username
        )
    except ValueError:
        valid_endpoint = False
    if not valid_endpoint:
        raise ValueError(f"请在 {path} 中填写有效的 OpenAI 兼容 HTTP(S) endpoint。")
    return LLMConfig(endpoint, api_key, model)
