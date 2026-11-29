"""Consistency checks for manifest, translations and repository metadata."""

from __future__ import annotations

import json
from pathlib import Path
import re
from typing import Any

from custom_components.zendogs.const import DOMAIN, REPOSITORY_URL

ROOT = Path(__file__).parent.parent
COMPONENT = ROOT / "custom_components" / DOMAIN


def _load(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def _keys(data: Any, prefix: str = "") -> set[str]:
    if not isinstance(data, dict):
        return {prefix}
    keys: set[str] = set()
    for key, value in data.items():
        keys |= _keys(value, f"{prefix}.{key}" if prefix else key)
    return keys


def _strings(data: Any) -> list[str]:
    if isinstance(data, dict):
        return [s for value in data.values() for s in _strings(value)]
    return [data] if isinstance(data, str) else []


def test_manifest() -> None:
    """Manifest has what hassfest and HACS expect for a custom integration."""
    manifest = _load(COMPONENT / "manifest.json")
    assert manifest["domain"] == DOMAIN
    assert list(manifest)[:2] == ["domain", "name"]
    assert list(manifest)[2:] == sorted(list(manifest)[2:])
    assert manifest["documentation"] == REPOSITORY_URL
    assert manifest["issue_tracker"] == f"{REPOSITORY_URL}/issues"
    assert manifest["requirements"] == []
    assert manifest["config_flow"] is True
    assert manifest["iot_class"] == "cloud_polling"
    assert re.fullmatch(r"\d+\.\d+\.\d+", manifest["version"])
    hacs = _load(ROOT / "hacs.json")
    assert hacs["name"] == manifest["name"]


def test_english_translation_matches_strings() -> None:
    """translations/en.json is a copy of strings.json."""
    assert _load(COMPONENT / "translations" / "en.json") == _load(
        COMPONENT / "strings.json"
    )


def test_hungarian_translation_complete() -> None:
    """Hungarian has the same keys and never says 'Hub' (it is 'Központ')."""
    english = _load(COMPONENT / "strings.json")
    hungarian = _load(COMPONENT / "translations" / "hu.json")
    assert _keys(hungarian) == _keys(english)
    for text in _strings(hungarian):
        assert not re.search(r"\bhub\b", text, re.IGNORECASE), text
    # Placeholders must survive translation.
    for key in _keys(english):
        en_text = english
        hu_text = hungarian
        for part in key.split("."):
            en_text, hu_text = en_text[part], hu_text[part]
        assert set(re.findall(r"{\w+}", en_text)) == set(
            re.findall(r"{\w+}", hu_text)
        ), key


PNG_CHUNKS = {b"IHDR", b"PLTE", b"tRNS", b"IDAT", b"IEND"}


def _png_info(path: Path) -> tuple[int, int, set[bytes]]:
    """Return width, height and chunk types of a PNG file."""
    data = path.read_bytes()
    assert data[:8] == b"\x89PNG\r\n\x1a\n", path.name
    width = int.from_bytes(data[16:20], "big")
    height = int.from_bytes(data[20:24], "big")
    types, pos = set(), 8
    while pos < len(data):
        length = int.from_bytes(data[pos : pos + 4], "big")
        types.add(data[pos + 4 : pos + 8])
        pos += 12 + length
    return width, height, types


def test_brand_images() -> None:
    """Brand images ship with the integration, sized right, without metadata."""
    brand = COMPONENT / "brand"
    for name, size in (
        ("icon.png", 256),
        ("icon@2x.png", 512),
        ("dark_icon.png", 256),
        ("dark_icon@2x.png", 512),
    ):
        width, height, types = _png_info(brand / name)
        assert (width, height) == (size, size), name
        assert types <= PNG_CHUNKS, name
    # Home Assistant serves dark_logo -> dark_icon before logo, so dark_logo
    # must exist to keep the wordmark on the dark theme.
    for name, height in (
        ("logo.png", 128),
        ("logo@2x.png", 256),
        ("dark_logo.png", 128),
        ("dark_logo@2x.png", 256),
    ):
        _width, actual, types = _png_info(brand / name)
        assert actual == height, name
        assert types <= PNG_CHUNKS, name
