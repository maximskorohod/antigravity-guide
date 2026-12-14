from __future__ import annotations

import asyncio
import base64
from concurrent.futures import ThreadPoolExecutor
import io
import json
from pathlib import Path
import time

import httpx
from PIL import Image
import pytest

from nanabanana_saas.db import JobStore
from nanabanana_saas.models import NotFoundError, ValidationError
from nanabanana_saas.nanabanana_client import NanoBananaClient, NanoBananaClientError
from nanabanana_saas.storage import LocalStorage
from tests.conftest import make_image_bytes, make_isolated_settings


# ---------------------------------------------------------------------------
# Settings: effective_provider() & validate_runtime()
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("provider", "api_key", "expected"),
    [
        ("auto", "", "demo"),
        ("auto", "   ", "demo"),
        ("auto", "secret-key", "live"),
        ("demo", "", "demo"),
        ("demo", "secret-key", "demo"),
        ("live", "secret-key", "live"),
    ],
)
def test_settings_effective_provider(
    tmp_path: Path, provider: str, api_key: str, expected: str
) -> None:
    settings = make_isolated_settings(
        tmp_path, NANABANANA_PROVIDER=provider, NANABANANA_API_KEY=api_key
    )
    assert settings.effective_provider() == expected


def test_settings_validate_runtime_valid_modes(tmp_path: Path) -> None:
    make_isolated_settings(tmp_path, NANABANANA_PROVIDER="auto", NANABANANA_API_KEY="").validate_runtime()
    make_isolated_settings(tmp_path, NANABANANA_PROVIDER="demo", NANABANANA_API_KEY="").validate_runtime()
    make_isolated_settings(
        tmp_path,
        NANABANANA_PROVIDER="live",
        NANABANANA_API_KEY="valid-key",
        NANABANANA_MAX_RETRIES=0,
    ).validate_runtime()


@pytest.mark.parametrize(
    "overrides",
    [
        {"NANABANANA_PROVIDER": "live", "NANABANANA_API_KEY": ""},
        {"NANABANANA_PROVIDER": "live", "NANABANANA_API_KEY": "   "},
        {"NANABANANA_MODEL": "   "},
        {"NANABANANA_BASE_URL": ""},
        {"NANABANANA_TIMEOUT_SECONDS": 0},
        {"NANABANANA_TIMEOUT_SECONDS": -5.0},
        {"NANABANANA_MAX_RETRIES": -1},
        {"MAX_UPLOAD_BYTES": 0},
        {"MAX_UPLOAD_BYTES": -100},
    ],
)
def test_settings_validate_runtime_rejects_invalid_config(
    tmp_path: Path, overrides: dict[str, object]
) -> None:
    settings = make_isolated_settings(tmp_path, **overrides)
    with pytest.raises(ValueError):
        settings.validate_runtime()


# ---------------------------------------------------------------------------
# JobStore: lazy init, ping, CRUD transitions, ordering, concurrency
# ---------------------------------------------------------------------------


def test_job_store_lazy_init_and_ping(tmp_path: Path) -> None:
    db_path = tmp_path / "nested" / "jobs.db"
    store = JobStore(db_path)

    # Instantiation must not create directory or file
    assert not db_path.parent.exists()
    assert not db_path.exists()
    assert store.ping() is False

    store.init_schema()
    try:
        assert db_path.exists()
        assert store.ping() is True
    finally:
        store.close()
    assert store.ping() is False


def test_job_store_crud_transitions_and_missing_errors(job_store: JobStore) -> None:
    created = job_store.create_job(
        job_id="job_1",
        preset="enhance",
        prompt="Studio clarity",
        provider_mode="demo",
        model="gemini-nano-banana-3",
        input_filename="photo.jpg",
        input_mime="image/jpeg",
        input_path="job_1/input.jpg",
    )
    assert created.status == "queued"
    assert created.output_mime is None
    assert created.output_path is None
    assert created.error_code is None
    assert created.processing_ms is None

    processing = job_store.mark_processing("job_1")
    assert processing.status == "processing"
    assert processing.updated_at >= created.created_at

    succeeded = job_store.mark_succeeded(
        job_id="job_1",
        output_mime="image/jpeg",
        output_path="job_1/output.jpg",
        processing_ms=42,
    )
    assert succeeded.status == "succeeded"
    assert succeeded.output_mime == "image/jpeg"
    assert succeeded.output_path == "job_1/output.jpg"
    assert succeeded.processing_ms == 42
    assert succeeded.error_code is None
    assert succeeded.error_message is None

    job_store.create_job(
        job_id="job_2",
        preset="custom",
        prompt="Make it dramatic",
        provider_mode="live",
        model="gemini-nano-banana-3",
        input_filename="portrait.png",
        input_mime="image/png",
        input_path="job_2/input.png",
    )
    failed = job_store.mark_failed(
        job_id="job_2",
        error_code="UPSTREAM_HTTP_ERROR",
        error_message="Service unavailable",
        processing_ms=120,
    )
    assert failed.status == "failed"
    assert failed.error_code == "UPSTREAM_HTTP_ERROR"
    assert failed.error_message == "Service unavailable"
    assert failed.processing_ms == 120

    assert job_store.get_job("nonexistent") is None
    with pytest.raises(NotFoundError):
        job_store.mark_processing("nonexistent")
    with pytest.raises(NotFoundError):
        job_store.mark_succeeded("nonexistent", "image/png", "x/output.png", 10)
    with pytest.raises(NotFoundError):
        job_store.mark_failed("nonexistent", "ERR", "msg", 10)


def test_job_store_deterministic_ordering_and_pagination(job_store: JobStore) -> None:
    for idx in range(5):
        job_store.create_job(
            job_id=f"job_{idx}",
            preset="enhance",
            prompt="p",
            provider_mode="demo",
            model="gemini-nano-banana-3",
            input_filename=f"{idx}.png",
            input_mime="image/png",
            input_path=f"job_{idx}/input.png",
        )
        # Ensure deterministic ordering even if timestamps collide or advance
        if idx == 1:
            time.sleep(0.002)

    all_jobs = job_store.list_jobs(limit=10, offset=0)
    assert [j.id for j in all_jobs] == ["job_4", "job_3", "job_2", "job_1", "job_0"]

    page = job_store.list_jobs(limit=2, offset=1)
    assert [j.id for j in page] == ["job_3", "job_2"]


def test_job_store_concurrent_reads_and_writes(job_store: JobStore) -> None:
    total_jobs = 24

    def worker(idx: int) -> str:
        jid = f"concurrent_{idx}"
        job_store.create_job(
            job_id=jid,
            preset="enhance",
            prompt="concurrent test",
            provider_mode="demo",
            model="gemini-nano-banana-3",
            input_filename=f"img_{idx}.png",
            input_mime="image/png",
            input_path=f"{jid}/input.png",
        )
        job_store.mark_processing(jid)
        _ = job_store.get_job(jid)
        _ = job_store.list_jobs(limit=5)
        if idx % 4 == 0:
            job_store.mark_failed(jid, "DEMO_FAIL", "planned failure", 5)
        else:
            job_store.mark_succeeded(jid, "image/png", f"{jid}/output.png", 11)
        assert job_store.ping() is True
        return jid

    with ThreadPoolExecutor(max_workers=8) as pool:
        results = list(pool.map(worker, range(total_jobs)))

    assert len(results) == total_jobs
    listed = job_store.list_jobs(limit=50)
    assert len(listed) == total_jobs
    statuses = {j.id: j.status for j in listed}
    for idx in range(total_jobs):
        expected = "failed" if idx % 4 == 0 else "succeeded"
        assert statuses[f"concurrent_{idx}"] == expected


# ---------------------------------------------------------------------------
# LocalStorage: validation, disk safety, traversal protection
# ---------------------------------------------------------------------------


def test_local_storage_lazy_root_and_valid_formats(tmp_path: Path) -> None:
    root = tmp_path / "storage_root"
    storage = LocalStorage(root, max_upload_bytes=512 * 1024)
    assert not root.exists()

    cases = [
        ("job_jpg", make_image_bytes("RGB", "JPEG"), "image/jpeg", "job_jpg/input.jpg"),
        ("job_png", make_image_bytes("RGBA", "PNG"), "image/png", "job_png/input.png"),
        ("job_webp", make_image_bytes("RGB", "WEBP"), "image/webp", "job_webp/input.webp"),
    ]
    for job_id, raw, expected_mime, expected_rel in cases:
        mime, rel = storage.validate_and_save_input(job_id, raw)
        assert mime == expected_mime
        assert rel == expected_rel
        assert storage.read_bytes(rel) == raw

    out_rel = storage.save_output("job_png", b"PNG_BYTES_SIM", "image/png")
    assert out_rel == "job_png/output.png"
    assert storage.read_bytes(out_rel) == b"PNG_BYTES_SIM"


def test_local_storage_rejects_empty_oversized_corrupt_and_unsupported(
    tmp_path: Path,
) -> None:
    storage = LocalStorage(tmp_path / "storage", max_upload_bytes=128)

    with pytest.raises(ValidationError) as exc_empty:
        storage.validate_and_save_input("job_empty", b"")
    assert exc_empty.value.status_code == 422

    large_png = make_image_bytes("RGB", "PNG", size=(256, 256))
    assert len(large_png) > 128
    with pytest.raises(ValidationError) as exc_big:
        storage.validate_and_save_input("job_big", large_png)
    assert exc_big.value.status_code == 422

    # Unsupported format (GIF) must be rejected even with small size
    storage_large = LocalStorage(tmp_path / "storage2", max_upload_bytes=1024 * 1024)
    gif_bytes = make_image_bytes("RGB", "GIF", size=(8, 8))
    with pytest.raises(ValidationError) as exc_gif:
        storage_large.validate_and_save_input("job_gif", gif_bytes)
    assert exc_gif.value.status_code == 422

    for bad_payload in (b"not an image", b"\x89PNG\r\n\x1a\ncorrupt"):
        with pytest.raises(ValidationError) as exc_bad:
            storage_large.validate_and_save_input("job_corrupt", bad_payload)
        assert exc_bad.value.status_code == 422


@pytest.mark.parametrize(
    "bad_job_id",
    ["", "../escape", "a/b", "a\\b", "..", "job\x00id", "C:drive"],
)
def test_local_storage_rejects_bad_job_ids(
    local_storage: LocalStorage, bad_job_id: str
) -> None:
    png = make_image_bytes("RGB", "PNG", size=(8, 8))
    with pytest.raises(ValidationError):
        local_storage.validate_and_save_input(bad_job_id, png)


@pytest.mark.parametrize(
    "bad_rel_path",
    [
        "",
        "../outside.txt",
        "job1/../../outside.txt",
        "/etc/passwd",
        "C:\\Windows\\win.ini",
        "job1\x00/input.png",
        ".",
    ],
)
def test_local_storage_rejects_path_traversal_on_read(
    local_storage: LocalStorage, bad_rel_path: str
) -> None:
    with pytest.raises(ValidationError):
        local_storage.read_bytes(bad_rel_path)


def test_local_storage_read_missing_returns_not_found(
    local_storage: LocalStorage,
) -> None:
    with pytest.raises(NotFoundError):
        local_storage.read_bytes("missing_job/output.png")


# ---------------------------------------------------------------------------
# NanoBananaClient: demo mode across modes/formats & presets
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("mode", "fmt", "with_transparency", "input_mime"),
    [
        ("RGB", "JPEG", False, "image/jpeg"),
        ("RGB", "PNG", False, "image/png"),
        ("RGBA", "PNG", False, "image/png"),
        ("P", "PNG", True, "image/png"),
        ("P", "PNG", False, "image/png"),
        ("CMYK", "JPEG", False, "image/jpeg"),
        ("L", "PNG", False, "image/png"),
        ("RGB", "WEBP", False, "image/webp"),
    ],
)
def test_nanabanana_client_demo_mode_formats_and_presets(
    tmp_path: Path,
    mode: str,
    fmt: str,
    with_transparency: bool,
    input_mime: str,
) -> None:
    settings = make_isolated_settings(tmp_path, NANABANANA_PROVIDER="demo")
    client = NanoBananaClient(settings)
    raw = make_image_bytes(
        mode=mode,
        fmt=fmt,
        size=(32, 32),
        with_transparency=with_transparency,
    )

    async def _run() -> None:
        try:
            # 1) enhance
            res_enh = await client.process_image(raw, input_mime, "enhance", "")
            assert res_enh.provider_mode == "demo"
            assert res_enh.output_mime in ("image/png", "image/jpeg", "image/webp")
            with Image.open(io.BytesIO(res_enh.output_bytes)) as img_enh:
                img_enh.load()
                assert img_enh.size == (32, 32)
                if mode == "RGBA" or with_transparency:
                    assert res_enh.output_mime == "image/png"
                    assert img_enh.mode == "RGBA"

            # 2) background_remove -> always RGBA PNG with transparent corners
            res_bg = await client.process_image(raw, input_mime, "background_remove", "")
            assert res_bg.output_mime == "image/png"
            assert res_bg.output_bytes != raw
            with Image.open(io.BytesIO(res_bg.output_bytes)) as img_bg:
                img_bg.load()
                assert img_bg.mode == "RGBA"
                assert img_bg.size == (32, 32)
                assert img_bg.getpixel((0, 0))[3] == 0
                assert img_bg.getpixel((31, 31))[3] == 0

            # 3) custom -> deterministic for same prompt, distinct for different prompt
            res_c1a = await client.process_image(raw, input_mime, "custom", "warm sunset glow")
            res_c1b = await client.process_image(raw, input_mime, "custom", "warm sunset glow")
            res_c2 = await client.process_image(raw, input_mime, "custom", "cool cyberpunk neon")
            assert res_c1a.output_bytes == res_c1b.output_bytes
            assert res_c1a.output_bytes != res_c2.output_bytes
        finally:
            await client.aclose()

    asyncio.run(_run())


def test_nanabanana_client_demo_rejects_corrupt_bytes(tmp_path: Path) -> None:
    settings = make_isolated_settings(tmp_path, NANABANANA_PROVIDER="demo")
    client = NanoBananaClient(settings)

    async def _run() -> None:
        try:
            with pytest.raises(NanoBananaClientError) as exc:
                await client.process_image(b"not-valid-image", "image/png", "enhance", "")
            assert exc.value.code == "INVALID_INPUT_IMAGE"
            assert exc.value.retryable is False
        finally:
            await client.aclose()

    asyncio.run(_run())


# ---------------------------------------------------------------------------
# NanoBananaClient: live mode via httpx.MockTransport
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("use_snake_case", [False, True])
def test_nanabanana_client_live_request_contract_and_response_variants(
    tmp_path: Path, use_snake_case: bool
) -> None:
    input_png = make_image_bytes("RGB", "PNG", size=(16, 16))
    output_png = make_image_bytes("RGBA", "PNG", size=(16, 16), fg_color=(20, 180, 90, 255))
    output_b64 = base64.b64encode(output_png).decode("ascii")

    captured: dict[str, object] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["method"] = request.method
        captured["url"] = str(request.url)
        captured["api_key"] = request.headers.get("x-goog-api-key")
        captured["content_type"] = request.headers.get("content-type")
        captured["json"] = json.loads(request.content.decode("utf-8"))

        if use_snake_case:
            part = {"inline_data": {"mime_type": "image/png", "data": output_b64}}
        else:
            part = {"inlineData": {"mimeType": "image/png", "data": output_b64}}

        return httpx.Response(
            200,
            json={"candidates": [{"content": {"parts": [{"text": "Done"}, part]}}]},
        )

    settings = make_isolated_settings(
        tmp_path,
        NANABANANA_PROVIDER="live",
        NANABANANA_API_KEY="live-test-key",
        NANABANANA_BASE_URL="https://example.test/v1beta",
        NANABANANA_MODEL="gemini-nano-banana-3",
    )
    client = NanoBananaClient(settings, transport=httpx.MockTransport(handler))

    async def _run() -> None:
        try:
            res = await client.process_image(
                input_png, "image/png", "custom", "Add studio rim light"
            )
            assert res.provider_mode == "live"
            assert res.model == "gemini-nano-banana-3"
            assert res.output_mime == "image/png"
            assert res.output_bytes == output_png
        finally:
            await client.aclose()

    asyncio.run(_run())

    assert captured["method"] == "POST"
    assert (
        captured["url"]
        == "https://example.test/v1beta/models/gemini-nano-banana-3:generateContent"
    )
    assert captured["api_key"] == "live-test-key"
    assert str(captured["content_type"]).startswith("application/json")
    body = captured["json"]
    assert isinstance(body, dict)
    assert body["generationConfig"] == {"responseModalities": ["IMAGE", "TEXT"]}
    parts = body["contents"][0]["parts"]
    assert parts[0] == {"text": "Add studio rim light"}
    assert parts[1]["inlineData"]["mimeType"] == "image/png"
    assert base64.b64decode(parts[1]["inlineData"]["data"]) == input_png


@pytest.mark.parametrize("transient_kind", ["429", "503", "timeout"])
def test_nanabanana_client_live_retries_transient_then_succeeds(
    tmp_path: Path, transient_kind: str
) -> None:
    input_png = make_image_bytes("RGB", "PNG", size=(12, 12))
    output_png = make_image_bytes("RGB", "PNG", size=(12, 12), fg_color=(10, 90, 220))
    output_b64 = base64.b64encode(output_png).decode("ascii")
    attempts = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal attempts
        attempts += 1
        if attempts == 1:
            if transient_kind == "429":
                return httpx.Response(429, json={"error": "rate limit"})
            if transient_kind == "503":
                return httpx.Response(503, json={"error": "unavailable"})
            raise httpx.ReadTimeout("simulated timeout", request=request)
        return httpx.Response(
            200,
            json={
                "candidates": [
                    {
                        "content": {
                            "parts": [
                                {"inlineData": {"mimeType": "image/png", "data": output_b64}}
                            ]
                        }
                    }
                ]
            },
        )

    settings = make_isolated_settings(
        tmp_path,
        NANABANANA_PROVIDER="live",
        NANABANANA_API_KEY="k",
        NANABANANA_MAX_RETRIES=2,
    )
    client = NanoBananaClient(settings, transport=httpx.MockTransport(handler))

    async def _run() -> None:
        try:
            res = await client.process_image(input_png, "image/png", "enhance", "")
            assert res.output_bytes == output_png
            assert res.metadata["attempts"] == 2
        finally:
            await client.aclose()

    asyncio.run(_run())
    assert attempts == 2


@pytest.mark.parametrize("status_code", [400, 401])
def test_nanabanana_client_live_fail_fast_on_4xx(
    tmp_path: Path, status_code: int
) -> None:
    input_png = make_image_bytes("RGB", "PNG", size=(12, 12))
    attempts = 0

    def handler(_request: httpx.Request) -> httpx.Response:
        nonlocal attempts
        attempts += 1
        return httpx.Response(status_code, json={"error": "bad request or auth"})

    settings = make_isolated_settings(
        tmp_path,
        NANABANANA_PROVIDER="live",
        NANABANANA_API_KEY="k",
        NANABANANA_MAX_RETRIES=2,
    )
    client = NanoBananaClient(settings, transport=httpx.MockTransport(handler))

    async def _run() -> None:
        try:
            with pytest.raises(NanoBananaClientError) as exc:
                await client.process_image(input_png, "image/png", "enhance", "")
            assert exc.value.code == "UPSTREAM_CLIENT_ERROR"
            assert exc.value.retryable is False
            assert exc.value.status_code == status_code
        finally:
            await client.aclose()

    asyncio.run(_run())
    assert attempts == 1


@pytest.mark.parametrize(
    "response_factory",
    [
        lambda: httpx.Response(200, content=b"not-json"),
        lambda: httpx.Response(200, json={"candidates": []}),
        lambda: httpx.Response(
            200, json={"candidates": [{"content": {"parts": [{"text": "only text"}]}}]}
        ),
        lambda: httpx.Response(
            200,
            json={
                "candidates": [
                    {
                        "content": {
                            "parts": [
                                {"inlineData": {"mimeType": "image/png", "data": "%%%bad-b64%%%"}}
                            ]
                        }
                    }
                ]
            },
        ),
        lambda: httpx.Response(
            200,
            json={
                "candidates": [
                    {
                        "content": {
                            "parts": [
                                {
                                    "inlineData": {
                                        "mimeType": "image/gif",
                                        "data": base64.b64encode(
                                            make_image_bytes("RGB", "PNG", size=(8, 8))
                                        ).decode("ascii"),
                                    }
                                }
                            ]
                        }
                    }
                ]
            },
        ),
        lambda: httpx.Response(
            200,
            json={
                "candidates": [
                    {
                        "content": {
                            "parts": [
                                {
                                    "inlineData": {
                                        "mimeType": "image/png",
                                        "data": base64.b64encode(b"corrupt-img-bytes").decode("ascii"),
                                    }
                                }
                            ]
                        }
                    }
                ]
            },
        ),
    ],
)
def test_nanabanana_client_live_invalid_upstream_responses(
    tmp_path: Path, response_factory: object
) -> None:
    input_png = make_image_bytes("RGB", "PNG", size=(12, 12))

    def handler(_request: httpx.Request) -> httpx.Response:
        return response_factory()  # type: ignore[operator]

    settings = make_isolated_settings(
        tmp_path,
        NANABANANA_PROVIDER="live",
        NANABANANA_API_KEY="k",
        NANABANANA_MAX_RETRIES=2,
    )
    client = NanoBananaClient(settings, transport=httpx.MockTransport(handler))

    async def _run() -> None:
        try:
            with pytest.raises(NanoBananaClientError) as exc:
                await client.process_image(input_png, "image/png", "enhance", "")
            assert exc.value.code == "INVALID_UPSTREAM_RESPONSE"
            assert exc.value.retryable is False
        finally:
            await client.aclose()

    asyncio.run(_run())
