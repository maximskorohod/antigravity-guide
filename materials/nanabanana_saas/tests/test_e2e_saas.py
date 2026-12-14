from __future__ import annotations

import base64
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import io
import json
import os
from pathlib import Path
import random
import subprocess
import sys
import threading
import time
from typing import Any

from fastapi.testclient import TestClient
import httpx
from PIL import Image
import pytest

from tests.conftest import (
    find_free_port,
    make_image_bytes,
    make_isolated_settings,
)


PROJECT_ROOT = Path(__file__).resolve().parent.parent


class _MockNanoBananaServer:
    """Real TCP HTTP server mimicking Gemini / Nano Banana 3 generateContent."""

    def __init__(self, output_png: bytes) -> None:
        self.output_png = output_png
        self.output_b64 = base64.b64encode(output_png).decode("ascii")
        self.requests: list[dict[str, Any]] = []
        self.lock = threading.Lock()
        self.gate_event: threading.Event | None = None
        self.fail_first_with_503 = False
        self._seen_503 = False

        parent = self

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self) -> None:  # noqa: N802
                length = int(self.headers.get("Content-Length", "0"))
                raw_body = self.rfile.read(length)
                parsed = json.loads(raw_body.decode("utf-8"))

                with parent.lock:
                    parent.requests.append(
                        {
                            "path": self.path,
                            "api_key": self.headers.get("x-goog-api-key"),
                            "body": parsed,
                        }
                    )
                    should_503 = parent.fail_first_with_503 and not parent._seen_503
                    if should_503:
                        parent._seen_503 = True

                if parent.gate_event is not None:
                    parent.gate_event.wait(timeout=5.0)

                if should_503:
                    self._send_json(503, {"error": {"message": "temporary overload"}})
                    return

                prompt_text = ""
                try:
                    prompt_text = parsed["contents"][0]["parts"][0]["text"]
                except (KeyError, IndexError, TypeError):
                    pass

                if "TRIGGER_500" in prompt_text:
                    self._send_json(500, {"error": {"message": "simulated upstream 500"}})
                    return

                self._send_json(
                    200,
                    {
                        "candidates": [
                            {
                                "content": {
                                    "parts": [
                                        {"text": "Processed cleanly"},
                                        {
                                            "inlineData": {
                                                "mimeType": "image/png",
                                                "data": parent.output_b64,
                                            }
                                        },
                                    ]
                                }
                            }
                        ]
                    },
                )

            def _send_json(self, status: int, payload: dict[str, Any]) -> None:
                body = json.dumps(payload).encode("utf-8")
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, format: str, *args: object) -> None:
                return

        self._server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.port = int(self._server.server_address[1])
        self.base_url = f"http://127.0.0.1:{self.port}/v1beta"
        self._thread = threading.Thread(target=self._server.serve_forever, daemon=True)

    def __enter__(self) -> _MockNanoBananaServer:
        self._thread.start()
        return self

    def __exit__(self, *_args: object) -> None:
        self._server.shutdown()
        self._server.server_close()
        self._thread.join(timeout=3.0)


def _poll_job_until_terminal(
    client: TestClient | httpx.Client,
    job_id: str,
    timeout_s: float = 10.0,
) -> dict[str, Any]:
    deadline = time.monotonic() + timeout_s
    while time.monotonic() < deadline:
        resp = client.get(f"/api/v1/jobs/{job_id}")
        assert resp.status_code == 200
        job = resp.json()["job"]
        if job["status"] in ("succeeded", "failed"):
            return job
        time.sleep(0.05)
    raise AssertionError(f"Job {job_id} did not finish within {timeout_s}s")


# ---------------------------------------------------------------------------
# Import purity check
# ---------------------------------------------------------------------------


def test_app_import_purity_creates_no_cwd_data_dir(tmp_path: Path) -> None:
    env = os.environ.copy()
    env["PYTHONPATH"] = str(PROJECT_ROOT / "src")
    proc = subprocess.run(
        [
            sys.executable,
            "-c",
            (
                "import nanabanana_saas.app as m; "
                "app = m.create_app(); "
                "assert app is not None"
            ),
        ],
        cwd=str(tmp_path),
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, f"stderr: {proc.stderr}"
    assert not (tmp_path / "data").exists()
    assert list(tmp_path.iterdir()) == []


# ---------------------------------------------------------------------------
# Health, Presets & HTML UI (including XSS safety)
# ---------------------------------------------------------------------------


def test_health_presets_and_html_ui_xss_safety(demo_client: TestClient) -> None:
    health = demo_client.get("/api/v1/health")
    assert health.status_code == 200
    assert health.json() == {
        "status": "ok",
        "provider_mode": "demo",
        "model": "gemini-nano-banana-3",
        "db_ok": True,
    }

    presets_resp = demo_client.get("/api/v1/presets")
    assert presets_resp.status_code == 200
    preset_ids = {p["id"] for p in presets_resp.json()["presets"]}
    assert {"enhance", "background_remove", "custom"}.issubset(preset_ids)

    # Submit job with XSS payloads in filename and prompt
    png = make_image_bytes("RGB", "PNG", size=(24, 24))
    xss_filename = "<script>alert(1)</script>.png"
    xss_prompt = "<img src=x onerror=alert(2)>"
    created = demo_client.post(
        "/api/v1/jobs?wait=true",
        files={"file": (xss_filename, png, "image/png")},
        data={"preset": "custom", "prompt": xss_prompt},
    )
    assert created.status_code == 201
    job = created.json()["job"]
    assert job["status"] == "succeeded"

    index_resp = demo_client.get("/")
    assert index_resp.status_code == 200
    assert "text/html" in index_resp.headers["content-type"]
    html = index_resp.text
    assert "<form" in html.lower()
    assert "enhance" in html
    assert "background_remove" in html
    assert "custom" in html
    assert "gemini-nano-banana-3" in html
    assert "demo" in html
    assert "<script>alert(1)</script>" not in html
    assert "<img src=x onerror=alert(2)>" not in html


# ---------------------------------------------------------------------------
# Full E2E async & sync flows in demo mode
# ---------------------------------------------------------------------------


def test_e2e_async_enhance_background_remove_and_custom(demo_client: TestClient) -> None:
    jpg_bytes = make_image_bytes("RGB", "JPEG", size=(32, 32))
    resp_enh = demo_client.post(
        "/api/v1/jobs",
        files={"file": ("subdir/portrait.jpg", jpg_bytes, "image/jpeg")},
        data={"preset": "enhance", "prompt": ""},
    )
    assert resp_enh.status_code == 202
    job_enh = resp_enh.json()["job"]
    assert job_enh["input_filename"] == "portrait.jpg"

    done_enh = _poll_job_until_terminal(demo_client, job_enh["id"])
    assert done_enh["status"] == "succeeded"

    in_resp = demo_client.get(f"/api/v1/jobs/{job_enh['id']}/input")
    assert in_resp.status_code == 200
    assert in_resp.content == jpg_bytes

    out_enh = demo_client.get(f"/api/v1/jobs/{job_enh['id']}/result")
    assert out_enh.status_code == 200
    with Image.open(io.BytesIO(out_enh.content)) as img:
        img.load()
        assert img.size == (32, 32)

    # background_remove -> must produce valid RGBA PNG with transparent outer border
    png_bytes = make_image_bytes("RGB", "PNG", size=(32, 32))
    resp_bg = demo_client.post(
        "/api/v1/jobs",
        files={"file": ("subject.png", png_bytes, "image/png")},
        data={"preset": "background_remove", "prompt": ""},
    )
    assert resp_bg.status_code == 202
    job_bg = _poll_job_until_terminal(demo_client, resp_bg.json()["job"]["id"])
    assert job_bg["status"] == "succeeded"

    out_bg = demo_client.get(f"/api/v1/jobs/{job_bg['id']}/result")
    assert out_bg.status_code == 200
    assert out_bg.headers["content-type"].startswith("image/png")
    with Image.open(io.BytesIO(out_bg.content)) as bg_img:
        bg_img.load()
        assert bg_img.mode == "RGBA"
        assert bg_img.getpixel((0, 0))[3] == 0

    # List endpoint returns both jobs newest-first
    listed = demo_client.get("/api/v1/jobs")
    assert listed.status_code == 200
    listed_ids = [j["id"] for j in listed.json()["jobs"]]
    assert job_bg["id"] in listed_ids
    assert job_enh["id"] in listed_ids
    assert listed_ids.index(job_bg["id"]) < listed_ids.index(job_enh["id"])


def test_sync_wait_true_success_and_upstream_failure(tmp_path: Path) -> None:
    from nanabanana_saas.app import create_app

    mock_out = make_image_bytes("RGBA", "PNG", size=(20, 20), fg_color=(10, 200, 120, 255))
    with _MockNanoBananaServer(mock_out) as mock_srv:
        settings = make_isolated_settings(
            tmp_path,
            NANABANANA_PROVIDER="live",
            NANABANANA_API_KEY="sync-test-key",
            NANABANANA_BASE_URL=mock_srv.base_url,
            NANABANANA_MODEL="gemini-nano-banana-3",
            NANABANANA_MAX_RETRIES=0,
        )
        app = create_app(settings=settings)
        with TestClient(app) as client:
            png = make_image_bytes("RGB", "PNG", size=(20, 20))

            ok_resp = client.post(
                "/api/v1/jobs?wait=true",
                files={"file": ("ok.png", png, "image/png")},
                data={"preset": "enhance", "prompt": ""},
            )
            assert ok_resp.status_code == 201
            ok_job = ok_resp.json()["job"]
            assert ok_job["status"] == "succeeded"
            res = client.get(f"/api/v1/jobs/{ok_job['id']}/result")
            assert res.status_code == 200
            assert res.content == mock_out

            fail_resp = client.post(
                "/api/v1/jobs?wait=true",
                files={"file": ("fail.png", png, "image/png")},
                data={"preset": "custom", "prompt": "TRIGGER_500"},
            )
            assert fail_resp.status_code == 502
            body = fail_resp.json()
            assert body["error"]["code"]
            assert body["error"]["message"]
            failed_job_id = body["job_id"]

            persisted = client.get(f"/api/v1/jobs/{failed_job_id}")
            assert persisted.status_code == 200
            assert persisted.json()["job"]["status"] == "failed"
            assert persisted.json()["job"]["error_code"]
            assert client.get(f"/api/v1/jobs/{failed_job_id}/result").status_code == 409


# ---------------------------------------------------------------------------
# Validation, 404, and 409 error paths
# ---------------------------------------------------------------------------


def test_validation_404_and_409_error_paths(tmp_path: Path, demo_client: TestClient) -> None:
    valid_png = make_image_bytes("RGB", "PNG", size=(16, 16))
    gif_bytes = make_image_bytes("RGB", "GIF", size=(16, 16))
    noisy_img = Image.frombytes(
        "RGB", (200, 200), random.Random(42).randbytes(200 * 200 * 3)
    )
    noisy_buf = io.BytesIO()
    noisy_img.save(noisy_buf, format="PNG")
    oversized_png = noisy_buf.getvalue()
    assert len(oversized_png) > 65536

    invalid_cases = [
        ("empty.png", b"", "image/png", "enhance", ""),
        ("big.png", oversized_png, "image/png", "enhance", ""),
        ("fake.png", b"plain text masquerading as png", "image/png", "enhance", ""),
        ("anim.gif", gif_bytes, "image/gif", "enhance", ""),
        ("bad_preset.png", valid_png, "image/png", "nonexistent_preset", ""),
        ("empty_custom.png", valid_png, "image/png", "custom", "   "),
        ("long_custom.png", valid_png, "image/png", "custom", "x" * 1001),
        ("long_enhance.png", valid_png, "image/png", "enhance", "y" * 1001),
    ]
    for fname, payload, ctype, preset, prompt in invalid_cases:
        resp = demo_client.post(
            "/api/v1/jobs",
            files={"file": (fname, payload, ctype)},
            data={"preset": preset, "prompt": prompt},
        )
        assert resp.status_code == 422, f"Expected 422 for {fname}/{preset}, got {resp.status_code}: {resp.text}"
        err = resp.json()["error"]
        assert err["code"]
        assert err["message"]

    # 404 on unknown job
    assert demo_client.get("/api/v1/jobs/does_not_exist").status_code == 404
    assert demo_client.get("/api/v1/jobs/does_not_exist/input").status_code == 404
    assert demo_client.get("/api/v1/jobs/does_not_exist/result").status_code == 404

    # 409 on /result while job is still processing (deterministic gate via live mock server)
    from nanabanana_saas.app import create_app

    mock_out = make_image_bytes("RGB", "PNG", size=(16, 16))
    with _MockNanoBananaServer(mock_out) as mock_srv:
        mock_srv.gate_event = threading.Event()
        settings = make_isolated_settings(
            tmp_path / "gate",
            NANABANANA_PROVIDER="live",
            NANABANANA_API_KEY="gate-key",
            NANABANANA_BASE_URL=mock_srv.base_url,
            NANABANANA_MAX_RETRIES=0,
        )
        app = create_app(settings=settings)
        with TestClient(app) as client:
            try:
                submitted = client.post(
                    "/api/v1/jobs",
                    files={"file": ("wait.png", valid_png, "image/png")},
                    data={"preset": "enhance", "prompt": ""},
                )
                assert submitted.status_code == 202
                jid = submitted.json()["job"]["id"]
                conflict = client.get(f"/api/v1/jobs/{jid}/result")
                assert conflict.status_code == 409
            finally:
                mock_srv.gate_event.set()
            done = _poll_job_until_terminal(client, jid)
            assert done["status"] == "succeeded"


# ---------------------------------------------------------------------------
# Real TCP live server E2E test (uvicorn subprocess + real TCP mock upstream)
# ---------------------------------------------------------------------------


def test_real_tcp_uvicorn_and_mock_nanabanana_server_e2e(tmp_path: Path) -> None:
    input_png = make_image_bytes("RGB", "PNG", size=(24, 24), fg_color=(220, 40, 40))
    mock_out_png = make_image_bytes("RGBA", "PNG", size=(24, 24), fg_color=(30, 190, 80, 255))

    with _MockNanoBananaServer(mock_out_png) as mock_srv:
        mock_srv.fail_first_with_503 = True
        app_port = find_free_port()

        env = os.environ.copy()
        env["NANABANANA_PROVIDER"] = "live"
        env["NANABANANA_API_KEY"] = "real-tcp-api-key"
        env["NANABANANA_BASE_URL"] = mock_srv.base_url
        env["NANABANANA_MODEL"] = "gemini-nano-banana-3"
        env["NANABANANA_MAX_RETRIES"] = "2"
        env["NANABANANA_TIMEOUT_SECONDS"] = "10"
        env["DATABASE_PATH"] = str(tmp_path / "live_data" / "nanabanana.db")
        env["STORAGE_DIR"] = str(tmp_path / "live_data" / "storage")

        cmd = [
            sys.executable,
            "-m",
            "uvicorn",
            "nanabanana_saas.app:app",
            "--app-dir",
            "src",
            "--host",
            "127.0.0.1",
            "--port",
            str(app_port),
        ]
        proc = subprocess.Popen(
            cmd,
            cwd=str(PROJECT_ROOT),
            env=env,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        )

        base_app_url = f"http://127.0.0.1:{app_port}"
        try:
            with httpx.Client(base_url=base_app_url, timeout=10.0) as http:
                # Wait for uvicorn to bind and respond ready
                deadline = time.monotonic() + 15.0
                healthy = False
                while time.monotonic() < deadline:
                    if proc.poll() is not None:
                        stdout, stderr = proc.communicate(timeout=2)
                        raise AssertionError(
                            f"uvicorn exited prematurely ({proc.returncode}).\n"
                            f"stdout:\n{stdout}\nstderr:\n{stderr}"
                        )
                    try:
                        h = http.get("/api/v1/health")
                        if h.status_code == 200:
                            assert h.json()["provider_mode"] == "live"
                            assert h.json()["db_ok"] is True
                            healthy = True
                            break
                    except httpx.TransportError:
                        pass
                    time.sleep(0.1)

                assert healthy, "uvicorn server did not become healthy in time"
                assert http.get("/").status_code == 200

                # 1) Async upload -> retry past 503 -> poll -> download result
                submit = http.post(
                    "/api/v1/jobs",
                    files={"file": ("live_photo.png", input_png, "image/png")},
                    data={"preset": "enhance", "prompt": ""},
                )
                assert submit.status_code == 202
                job_id = submit.json()["job"]["id"]

                done = _poll_job_until_terminal(http, job_id, timeout_s=15.0)
                assert done["status"] == "succeeded"
                assert done["provider_mode"] == "live"

                res_bytes = http.get(f"/api/v1/jobs/{job_id}/result")
                assert res_bytes.status_code == 200
                assert res_bytes.content == mock_out_png

                with mock_srv.lock:
                    assert len(mock_srv.requests) == 2
                    for req in mock_srv.requests:
                        assert req["path"] == "/v1beta/models/gemini-nano-banana-3:generateContent"
                        assert req["api_key"] == "real-tcp-api-key"
                        parts = req["body"]["contents"][0]["parts"]
                        assert parts[1]["inlineData"]["mimeType"] == "image/png"
                        assert base64.b64decode(parts[1]["inlineData"]["data"]) == input_png

                # 2) Sync wait=true failure -> 502 + failed job persisted
                fail_sync = http.post(
                    "/api/v1/jobs?wait=true",
                    files={"file": ("fail_live.png", input_png, "image/png")},
                    data={"preset": "custom", "prompt": "TRIGGER_500"},
                )
                assert fail_sync.status_code == 502
                failed_id = fail_sync.json()["job_id"]
                failed_job = http.get(f"/api/v1/jobs/{failed_id}")
                assert failed_job.status_code == 200
                assert failed_job.json()["job"]["status"] == "failed"
        finally:
            proc.terminate()
            try:
                proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait(timeout=5)
