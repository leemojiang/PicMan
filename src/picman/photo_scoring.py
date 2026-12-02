"""Shared photo quality scoring helpers.

Scores are heuristic signals for sorting, not a substitute for a human rating.
"""

from __future__ import annotations

import base64
import io
import json
import math
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit, urlunsplit
from urllib.request import Request, urlopen

from PIL import Image, ImageFilter, ImageStat

from .llm_config import LLMConfig, load_llm_config

SCORING_METHODS = ("local", "sharpness", "llm")
# Persisted local scores need a revision when their numerical scale changes.
SCORING_REVISIONS = {"local": 1, "sharpness": 2}


def _edges(image: Image.Image) -> Image.Image:
    # Pillow preserves the outer pixels unchanged for FIND_EDGES.
    w, h = image.size
    if min(w, h) < 3:
        return Image.new("L", image.size)
    return image.filter(ImageFilter.FIND_EDGES).crop((1, 1, w - 1, h - 1))


def _gray(preview: Image.Image, size: tuple[int, int] = (256, 256)) -> Image.Image:
    image = preview.convert("RGB")
    image.thumbnail(size, Image.Resampling.LANCZOS)
    return image.convert("L")


def _sharpness(image: Image.Image, *, scale: float) -> float:
    """Map edge-detail variance to a gently saturating 0..100 score."""
    edges = _edges(image)
    variance = ImageStat.Stat(edges).var[0]
    return 100.0 * (1.0 - math.exp(-variance / scale))


def _composition(image: Image.Image) -> float:
    """Estimate visual balance and useful distribution using rule-of-thirds zones."""
    # A low-resolution edge map gives a rough subject/detail distribution.
    edge = _edges(image)
    w, h = edge.size
    x = (0, w // 3, 2 * w // 3, w)
    y = (0, h // 3, 2 * h // 3, h)
    cols = [ImageStat.Stat(edge.crop((a, 0, b, h))).sum[0] for a, b in zip(x, x[1:])]
    rows = [ImageStat.Stat(edge.crop((0, a, w, b))).sum[0] for a, b in zip(y, y[1:])]
    total = sum(cols) + sum(rows)
    if total == 0:
        return 45.0

    # Reward meaningful detail away from a single central blob, while allowing
    # asymmetric compositions. Entropy is a robust proxy for spatial variety.
    def entropy(values: list[float]) -> float:
        norm = sum(values)
        if not norm:
            return 0.0
        probabilities = [v / norm for v in values if v]
        return -sum(p * math.log(p, 3) for p in probabilities)

    spread = (entropy(cols) + entropy(rows)) / 2
    # Rule-of-thirds lines often contain subject edges; reward some detail there.
    thirds = sum(
        ImageStat.Stat(edge.crop((max(0, a - 1), 0, min(w, a + 2), h))).sum[0]
        for a in x[1:-1]
    )
    thirds += sum(
        ImageStat.Stat(edge.crop((0, max(0, a - 1), w, min(h, a + 2)))).sum[0]
        for a in y[1:-1]
    )
    thirds_ratio = thirds / max(total, 1)
    return max(0.0, min(100.0, 55 * spread + 45 * min(1.0, thirds_ratio * 3)))


def _tonality(image: Image.Image) -> float:
    """Reward tonal range while penalizing flat or heavily clipped images."""
    hist = image.histogram()
    count = max(1, sum(hist))
    low = sum(hist[:5]) / count
    high = sum(hist[-5:]) / count
    clipped = low + high
    stat = ImageStat.Stat(image)
    contrast = stat.stddev[0]
    range_score = min(100.0, contrast * 2.2)
    clipping_penalty = min(55.0, clipped * 180.0)
    return max(0.0, min(100.0, range_score + 20.0 - clipping_penalty))


def _local_score(preview: Image.Image) -> float:
    image = _gray(preview)
    # The composite score was tuned with the original clarity scale.
    clarity = _sharpness(image, scale=520.0)
    composition = _composition(image)
    tone = _tonality(image)
    return round(
        max(0.0, min(100.0, clarity * 0.40 + composition * 0.30 + tone * 0.30)), 2
    )


def _chat_completions_url(endpoint: str) -> str:
    endpoint = endpoint.strip().rstrip("/")
    if not endpoint:
        raise ValueError(
            "LLM endpoint is empty; configure an OpenAI-compatible chat endpoint."
        )
    parsed = urlsplit(endpoint)
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        raise ValueError("LLM endpoint must be an http(s) URL.")
    path = parsed.path.rstrip("/")
    if not path.endswith("/chat/completions"):
        path += "/chat/completions"
    return urlunsplit((parsed.scheme, parsed.netloc, path, parsed.query, ""))


def _llm_score(preview: Image.Image, config: LLMConfig) -> float:
    endpoint = _chat_completions_url(str(config.endpoint))
    model = str(config.model).strip()
    if not model:
        raise ValueError("LLM model is empty; configure a vision-capable model name.")
    api_key = str(config.api_key or "").strip()
    if not api_key:
        raise ValueError(
            "LLM API key is empty; configure credentials for the selected endpoint."
        )

    image = preview.convert("RGB")
    image.thumbnail((1024, 1024), Image.Resampling.LANCZOS)
    stream = io.BytesIO()
    image.save(stream, format="JPEG", quality=82, optimize=True)
    encoded = base64.b64encode(stream.getvalue()).decode("ascii")
    body = {
        "model": model,
        "messages": [
            {
                "role": "user",
                "content": [
                    {
                        "type": "text",
                        "text": "Rate this photograph's overall photographic quality from 0 to 100, considering clarity/focus, composition, and tonal treatment. Return only JSON: {\"score\": number}. Do not judge the subject's worth.",
                    },
                    {
                        "type": "image_url",
                        "image_url": {"url": f"data:image/jpeg;base64,{encoded}"},
                    },
                ],
            }
        ],
    }
    request = Request(
        endpoint,
        data=json.dumps(body).encode("utf-8"),
        headers={
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
            "Accept": "application/json",
        },
        method="POST",
    )
    try:
        with urlopen(request, timeout=60) as response:
            payload = json.loads(response.read().decode("utf-8"))
    except HTTPError as exc:
        raise RuntimeError(
            f"视觉评分请求失败（HTTP {exc.code}），请检查 endpoint、model 和 api_key。"
        ) from None
    except (URLError, TimeoutError, OSError):
        raise RuntimeError(
            "无法连接视觉评分服务，请检查 endpoint 和网络连接。"
        ) from None
    except (UnicodeDecodeError, json.JSONDecodeError):
        raise RuntimeError(
            "Vision scoring endpoint returned invalid JSON; verify it implements OpenAI chat completions."
        ) from None

    try:
        content = payload["choices"][0]["message"]["content"]
        if isinstance(content, list):
            content = " ".join(
                part.get("text", "") for part in content if isinstance(part, dict)
            )
        content = content.strip()
        if content.startswith("```") and content.endswith("```"):
            content = content.partition("\n")[2].removesuffix("```")
        score = json.loads(content)["score"]
        if type(score) not in (int, float) or not 0 <= score <= 100:
            raise ValueError
    except (AttributeError, KeyError, IndexError, TypeError, ValueError):
        raise RuntimeError(
            "视觉模型没有按要求返回 0 到 100 的 JSON 分数，请检查 model。"
        ) from None
    return round(float(score), 2)


def score_photo(
    preview: Image.Image, method: str = "local", config: LLMConfig | None = None
) -> float:
    """Score a PIL preview on a bounded 0..100 scale.

    Methods: ``local`` (clarity, composition, tonality), ``sharpness`` (detail
    proxy), or ``llm`` (OpenAI-compatible vision chat completions).
    """
    if not isinstance(preview, Image.Image):
        raise TypeError("preview must be a PIL.Image.Image")
    method = method.strip().lower()
    if method not in SCORING_METHODS:
        raise ValueError(
            f"Unknown scoring method {method!r}; choose one of: {', '.join(SCORING_METHODS)}."
        )
    if method == "sharpness":
        # The narrower composite scale saturates on ordinary camera previews.
        return round(_sharpness(_gray(preview), scale=5000.0), 2)
    if method == "llm":
        return _llm_score(preview, config or load_llm_config())
    return _local_score(preview)
