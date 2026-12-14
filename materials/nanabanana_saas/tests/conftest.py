from __future__ import annotations

import io
from pathlib import Path
import socket
from typing import Iterator

from fastapi.testclient import TestClient
from PIL import Image, ImageDraw
import pytest

from nanabanana_saas.config import Settings
from nanabanana_saas.db import JobStore
from nanabanana_saas.storage import LocalStorage


def make_image_bytes(
    mode: str = "RGB",
    fmt: str = "PNG",
    size: tuple[int, int] = (32, 32),
    bg_color: tuple[int, ...] | int = (240, 240, 240),
    fg_color: tuple[int, ...] | int = (220, 60, 40),
    *,
    with_transparency: bool = False,
) -> bytes:
    """Create valid deterministic test image bytes in the requested Pillow mode & format."""
    if mode == "L":
        bg = bg_color if isinstance(bg_color, int) else 230
        fg = fg_color if isinstance(fg_color, int) else 40
        img = Image.new("L", size, bg)
        draw = ImageDraw.Draw(img)
        draw.rectangle(
            (size[0] // 4, size[1] // 4, size[0] * 3 // 4, size[1] * 3 // 4),
            fill=fg,
        )
    elif mode == "CMYK":
        img = Image.new("CMYK", size, (10, 20, 30, 0))
        draw = ImageDraw.Draw(img)
        draw.rectangle(
            (size[0] // 4, size[1] // 4, size[0] * 3 // 4, size[1] * 3 // 4),
            fill=(0, 180, 200, 10),
        )
    elif mode == "P":
        base = Image.new("RGBA" if with_transparency else "RGB", size, (240, 240, 240, 0) if with_transparency else (240, 240, 240))
        draw = ImageDraw.Draw(base)
        fill = (200, 40, 60, 255) if with_transparency else (200, 40, 60)
        draw.rectangle(
            (size[0] // 4, size[1] // 4, size[0] * 3 // 4, size[1] * 3 // 4),
            fill=fill,
        )
        img = base.convert("P", palette=Image.Palette.ADAPTIVE)
        if with_transparency:
            img.info["transparency"] = 0
    elif mode == "RGBA":
        bg = bg_color if isinstance(bg_color, tuple) and len(bg_color) == 4 else (240, 240, 240, 255)
        fg = fg_color if isinstance(fg_color, tuple) and len(fg_color) == 4 else (200, 50, 40, 255)
        img = Image.new("RGBA", size, bg)
        draw = ImageDraw.Draw(img)
        draw.rectangle(
            (size[0] // 4, size[1] // 4, size[0] * 3 // 4, size[1] * 3 // 4),
            fill=fg,
        )
    else:
        bg = bg_color if isinstance(bg_color, tuple) and len(bg_color) == 3 else (240, 240, 240)
        fg = fg_color if isinstance(fg_color, tuple) and len(fg_color) == 3 else (200, 50, 40)
        img = Image.new("RGB", size, bg)
        draw = ImageDraw.Draw(img)
        draw.rectangle(
            (size[0] // 4, size[1] // 4, size[0] * 3 // 4, size[1] * 3 // 4),
            fill=fg,
        )

    buf = io.BytesIO()
    save_kwargs: dict[str, object] = {"format": fmt}
    if fmt == "PNG" and mode == "P" and with_transparency:
        save_kwargs["transparency"] = img.info.get("transparency", 0)
    img.save(buf, **save_kwargs)
    return buf.getvalue()


def find_free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def make_isolated_settings(tmp_path: Path, **overrides: object) -> Settings:
    params: dict[str, object] = {
        "_env_file": None,
        "NANABANANA_PROVIDER": "demo",
        "NANABANANA_API_KEY": "",
        "DATABASE_PATH": tmp_path / "data" / "nanabanana.db",
        "STORAGE_DIR": tmp_path / "data" / "storage",
        "MAX_UPLOAD_BYTES": 1024 * 1024,
    }
    params.update(overrides)
    return Settings(**params)


@pytest.fixture
def isolated_settings(tmp_path: Path) -> Settings:
    return make_isolated_settings(tmp_path)


@pytest.fixture
def job_store(tmp_path: Path) -> Iterator[JobStore]:
    store = JobStore(tmp_path / "db" / "nanabanana.db")
    store.init_schema()
    try:
        yield store
    finally:
        store.close()


@pytest.fixture
def local_storage(tmp_path: Path) -> LocalStorage:
    return LocalStorage(tmp_path / "storage", max_upload_bytes=1024 * 1024)


@pytest.fixture
def demo_client(tmp_path: Path) -> Iterator[TestClient]:
    from nanabanana_saas.app import create_app

    settings = make_isolated_settings(tmp_path, MAX_UPLOAD_BYTES=4096)
    app = create_app(settings=settings)
    with TestClient(app) as client:
        yield client
