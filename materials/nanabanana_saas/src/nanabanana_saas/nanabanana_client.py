from __future__ import annotations

import asyncio
import base64
import binascii
import hashlib
import io
from typing import Any, Literal

import httpx
from PIL import (
    Image,
    ImageChops,
    ImageDraw,
    ImageEnhance,
    ImageFilter,
    ImageOps,
    UnidentifiedImageError,
)
from pydantic import BaseModel, Field

from nanabanana_saas.config import Settings
from nanabanana_saas.models import PRESETS


_SUPPORTED_OUTPUT_MIMES = frozenset({"image/png", "image/jpeg", "image/webp"})
_MIME_TO_PILLOW_FORMAT: dict[str, str] = {
    "image/png": "PNG",
    "image/jpeg": "JPEG",
    "image/webp": "WEBP",
}
_RETRYABLE_STATUS_CODES = frozenset({429, 500, 502, 503, 504})


class LayerOutput(BaseModel):
    name: str
    output_bytes: bytes
    output_mime: str


class NanoBananaResult(BaseModel):
    output_bytes: bytes
    output_mime: str
    provider_mode: Literal["demo", "live"]
    model: str
    layers: list[LayerOutput] = Field(default_factory=list)
    metadata: dict[str, Any] = Field(default_factory=dict)


class NanoBananaClientError(Exception):
    def __init__(
        self,
        code: str,
        message: str,
        retryable: bool = False,
        status_code: int | None = None,
    ) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.retryable = retryable
        self.status_code = status_code


def _normalize_for_adjust(img: Image.Image) -> tuple[Image.Image, Image.Image | None]:
    """Normalize any Pillow image mode to RGB plus optional separated alpha channel."""
    has_alpha = img.mode in ("RGBA", "LA", "PA") or (
        img.mode == "P" and "transparency" in img.info
    )
    if has_alpha:
        rgba = img.convert("RGBA")
        r, g, b, a = rgba.split()
        return Image.merge("RGB", (r, g, b)), a
    return img.convert("RGB"), None


def _encode_image(
    img: Image.Image, target_mime: str, has_alpha: bool
) -> tuple[bytes, str]:
    buf = io.BytesIO()
    if has_alpha or target_mime == "image/png":
        out = img if img.mode == "RGBA" else img.convert("RGBA" if has_alpha else "RGB")
        out.save(buf, format="PNG")
        return buf.getvalue(), "image/png"
    if target_mime == "image/webp":
        img.convert("RGB").save(buf, format="WEBP", quality=92)
        return buf.getvalue(), "image/webp"
    img.convert("RGB").save(buf, format="JPEG", quality=92)
    return buf.getvalue(), "image/jpeg"


def _sample_border_bg_color(rgb: Image.Image) -> tuple[int, int, int]:
    """Estimate background color from the four corners of an RGB image."""
    w, h = rgb.size
    coords = [
        (0, 0),
        (max(0, w - 1), 0),
        (0, max(0, h - 1)),
        (max(0, w - 1), max(0, h - 1)),
    ]
    samples = [rgb.getpixel(xy) for xy in coords]
    r = sum(px[0] for px in samples) // len(samples)
    g = sum(px[1] for px in samples) // len(samples)
    b = sum(px[2] for px in samples) // len(samples)
    return (r, g, b)


def _apply_background_remove(img: Image.Image) -> tuple[bytes, str]:
    """Deterministic clean-room subject isolation producing an RGBA PNG."""
    rgba = img.convert("RGBA")
    w, h = rgba.size
    rgb = rgba.convert("RGB")
    orig_alpha = rgba.getchannel("A")

    bg_color = _sample_border_bg_color(rgb)
    bg_plate = Image.new("RGB", (w, h), bg_color)
    diff = ImageChops.difference(rgb, bg_plate).convert("L")
    bg_foreground = diff.point(lambda p: 0 if p < 20 else min(255, (p - 20) * 5))

    # Build a soft outer-edge transparency mask so borders/corners become alpha=0
    # while keeping a central subject region opaque even on low-contrast inputs.
    margin_x = max(1, int(w * 0.08))
    margin_y = max(1, int(h * 0.08))
    edge_mask = Image.new("L", (w, h), 0)
    if w > 2 * margin_x and h > 2 * margin_y:
        ImageDraw.Draw(edge_mask).ellipse(
            (margin_x, margin_y, w - margin_x - 1, h - margin_y - 1),
            fill=255,
        )
    else:
        ImageDraw.Draw(edge_mask).ellipse((0, 0, max(0, w - 1), max(0, h - 1)), fill=255)
    blur_radius = max(1.0, min(w, h) * 0.03)
    edge_mask = edge_mask.filter(ImageFilter.GaussianBlur(radius=blur_radius))

    core_x = max(1, int(w * 0.22))
    core_y = max(1, int(h * 0.22))
    core_mask = Image.new("L", (w, h), 0)
    if w > 2 * core_x and h > 2 * core_y:
        ImageDraw.Draw(core_mask).ellipse(
            (core_x, core_y, w - core_x - 1, h - core_y - 1),
            fill=220,
        )
    core_mask = core_mask.filter(ImageFilter.GaussianBlur(radius=blur_radius))

    combined_fg = ImageChops.lighter(bg_foreground, core_mask)
    new_alpha = ImageChops.multiply(edge_mask, combined_fg)
    new_alpha = ImageChops.darker(new_alpha, orig_alpha)

    # Force exact 0 alpha on the extreme 1-pixel border for clean RGBA isolation.
    border_clear = Image.new("L", (w, h), 0)
    if w > 2 and h > 2:
        ImageDraw.Draw(border_clear).rectangle((1, 1, w - 2, h - 2), fill=255)
        new_alpha = ImageChops.darker(new_alpha, border_clear)
    else:
        new_alpha = Image.new("L", (w, h), 0)

    out = rgba.copy()
    out.putalpha(new_alpha)
    buf = io.BytesIO()
    out.save(buf, format="PNG")
    return buf.getvalue(), "image/png"


def _apply_layer_decomposition_demo(img: Image.Image) -> tuple[bytes, str, list[LayerOutput]]:
    """Deterministic clean-room layer decomposition into Background, Subject, and Accent RGBA PNGs."""
    rgba = img.convert("RGBA")
    w, h = rgba.size
    rgb = rgba.convert("RGB")

    # Layer 0: soft inpainted-style background plate
    bg_plate = rgb.filter(ImageFilter.GaussianBlur(radius=max(2.0, min(w, h) * 0.035)))
    bg_buf = io.BytesIO()
    bg_plate.convert("RGBA").save(bg_buf, format="PNG")
    bg_bytes = bg_buf.getvalue()

    # Layer 1: isolated foreground subject (RGBA PNG)
    fg_bytes, fg_mime = _apply_background_remove(rgba)

    # Layer 2: top highlight/detail layer (brightest details isolated on transparent canvas)
    gray = rgb.convert("L")
    hi_mask = gray.point(lambda p: 0 if p < 200 else min(220, (p - 200) * 4))
    hi_layer = rgba.copy()
    hi_layer.putalpha(hi_mask)
    hi_buf = io.BytesIO()
    hi_layer.save(hi_buf, format="PNG")
    hi_bytes = hi_buf.getvalue()

    layers = [
        LayerOutput(name="Background", output_bytes=bg_bytes, output_mime="image/png"),
        LayerOutput(name="Subject (Layer 1)", output_bytes=fg_bytes, output_mime=fg_mime),
        LayerOutput(name="Highlights (Layer 2)", output_bytes=hi_bytes, output_mime="image/png"),
    ]
    return fg_bytes, fg_mime, layers


def _apply_enhance(img: Image.Image, input_mime: str) -> tuple[bytes, str]:
    rgb, alpha = _normalize_for_adjust(img)
    enhanced = ImageOps.autocontrast(rgb, cutoff=1)
    enhanced = ImageEnhance.Contrast(enhanced).enhance(1.12)
    enhanced = ImageEnhance.Color(enhanced).enhance(1.15)
    enhanced = ImageEnhance.Sharpness(enhanced).enhance(1.25)

    if alpha is not None:
        out = enhanced.convert("RGBA")
        out.putalpha(alpha)
        return _encode_image(out, "image/png", has_alpha=True)
    return _encode_image(enhanced, input_mime, has_alpha=False)


def _apply_custom(img: Image.Image, input_mime: str, prompt: str) -> tuple[bytes, str]:
    digest = hashlib.sha256(prompt.encode("utf-8")).digest()
    contrast_factor = 0.88 + (digest[0] / 255.0) * 0.48
    color_factor = 0.75 + (digest[1] / 255.0) * 0.65
    sharpness_factor = 0.90 + (digest[2] / 255.0) * 0.70
    brightness_factor = 0.92 + (digest[3] / 255.0) * 0.20

    rgb, alpha = _normalize_for_adjust(img)
    out_rgb = ImageOps.autocontrast(rgb, cutoff=1)
    out_rgb = ImageEnhance.Brightness(out_rgb).enhance(brightness_factor)
    out_rgb = ImageEnhance.Contrast(out_rgb).enhance(contrast_factor)
    out_rgb = ImageEnhance.Color(out_rgb).enhance(color_factor)
    out_rgb = ImageEnhance.Sharpness(out_rgb).enhance(sharpness_factor)

    # Apply subtle deterministic warm/cool channel balance from prompt hash
    r_ch, g_ch, b_ch = out_rgb.split()
    warmth = (digest[4] - 128) / 128.0  # [-1.0, 1.0]
    r_scale = 1.0 + warmth * 0.08
    b_scale = 1.0 - warmth * 0.08
    r_ch = r_ch.point(lambda p: max(0, min(255, int(p * r_scale))))
    b_ch = b_ch.point(lambda p: max(0, min(255, int(p * b_scale))))
    out_rgb = Image.merge("RGB", (r_ch, g_ch, b_ch))

    if alpha is not None:
        out = out_rgb.convert("RGBA")
        out.putalpha(alpha)
        return _encode_image(out, "image/png", has_alpha=True)
    return _encode_image(out_rgb, input_mime, has_alpha=False)


class NanoBananaClient:
    """Nano Banana 3 photo processing adapter supporting live HTTP and demo Pillow modes."""

    def __init__(
        self,
        settings: Settings,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self.settings = settings
        self._transport = transport
        self._client: httpx.AsyncClient | None = None

    def _get_http_client(self) -> httpx.AsyncClient:
        if self._client is None:
            self._client = httpx.AsyncClient(
                timeout=self.settings.NANABANANA_TIMEOUT_SECONDS,
                transport=self._transport,
            )
        return self._client

    async def aclose(self) -> None:
        if self._client is not None:
            await self._client.aclose()
            self._client = None

    def _effective_prompt(self, preset: str, prompt: str) -> str:
        cleaned = prompt.strip()
        if cleaned:
            return cleaned
        preset_def = PRESETS.get(preset)
        if preset_def is not None and preset_def.default_prompt:
            return preset_def.default_prompt
        return "Process photo cleanly."

    async def process_image(
        self,
        image_bytes: bytes,
        input_mime: str,
        preset: str,
        prompt: str,
    ) -> NanoBananaResult:
        mode = self.settings.effective_provider()
        effective_prompt = self._effective_prompt(preset, prompt)
        if mode == "live":
            return await self._process_live(
                image_bytes=image_bytes,
                input_mime=input_mime,
                preset=preset,
                prompt=effective_prompt,
            )
        return await asyncio.to_thread(
            self._process_demo_sync,
            image_bytes,
            input_mime,
            preset,
            effective_prompt,
        )

    def _process_demo_sync(
        self,
        image_bytes: bytes,
        input_mime: str,
        preset: str,
        prompt: str,
    ) -> NanoBananaResult:
        layers: list[LayerOutput] = []
        try:
            with Image.open(io.BytesIO(image_bytes)) as opened:
                opened.load()
                img = ImageOps.exif_transpose(opened)
                if preset == "background_remove":
                    output_bytes, output_mime = _apply_background_remove(img)
                elif preset == "layer_decomposition":
                    output_bytes, output_mime, layers = _apply_layer_decomposition_demo(img)
                elif preset == "custom":
                    output_bytes, output_mime = _apply_custom(img, input_mime, prompt)
                else:
                    output_bytes, output_mime = _apply_enhance(img, input_mime)
        except (
            UnidentifiedImageError,
            Image.DecompressionBombError,
            OSError,
            ValueError,
        ) as exc:
            raise NanoBananaClientError(
                code="INVALID_INPUT_IMAGE",
                message=f"Failed to decode input image in demo mode: {exc}",
                retryable=False,
            ) from exc

        return NanoBananaResult(
            output_bytes=output_bytes,
            output_mime=output_mime,
            provider_mode="demo",
            model=self.settings.NANABANANA_MODEL,
            layers=layers,
            metadata={"preset": preset, "mode": "pillow_local"},
        )

    async def _process_live(
        self,
        image_bytes: bytes,
        input_mime: str,
        preset: str,
        prompt: str,
    ) -> NanoBananaResult:
        if not self.settings.NANABANANA_API_KEY.strip():
            raise NanoBananaClientError(
                code="MISSING_API_KEY",
                message="NANABANANA_API_KEY is required for live mode.",
                retryable=False,
            )

        base_url = self.settings.NANABANANA_BASE_URL.rstrip("/")
        model = self.settings.NANABANANA_MODEL
        if "wavespeed.ai" in base_url.lower() or self.settings.NANABANANA_API_KEY.strip().startswith(
            "wsk_"
        ):
            return await self._process_live_wavespeed(
                image_bytes=image_bytes,
                input_mime=input_mime,
                preset=preset,
                prompt=prompt,
            )

        url = f"{base_url}/models/{model}:generateContent"
        headers = {
            "x-goog-api-key": self.settings.NANABANANA_API_KEY,
            "Content-Type": "application/json",
        }
        payload = {
            "contents": [
                {
                    "parts": [
                        {"text": prompt},
                        {
                            "inlineData": {
                                "mimeType": input_mime,
                                "data": base64.b64encode(image_bytes).decode("ascii"),
                            }
                        },
                    ]
                }
            ],
            "generationConfig": {
                "responseModalities": ["IMAGE", "TEXT"],
            },
        }

        client = self._get_http_client()
        max_retries = max(0, int(self.settings.NANABANANA_MAX_RETRIES))
        response: httpx.Response | None = None

        for attempt in range(max_retries + 1):
            try:
                response = await client.post(url, headers=headers, json=payload)
            except httpx.TimeoutException as exc:
                if attempt < max_retries:
                    await asyncio.sleep(0.2 * (2**attempt))
                    continue
                raise NanoBananaClientError(
                    code="UPSTREAM_TIMEOUT",
                    message=f"Nano Banana API request timed out: {exc}",
                    retryable=True,
                ) from exc
            except httpx.TransportError as exc:
                if attempt < max_retries:
                    await asyncio.sleep(0.2 * (2**attempt))
                    continue
                raise NanoBananaClientError(
                    code="UPSTREAM_TRANSPORT_ERROR",
                    message=f"Nano Banana API transport error: {exc}",
                    retryable=True,
                ) from exc

            if response.status_code in _RETRYABLE_STATUS_CODES:
                if attempt < max_retries:
                    await asyncio.sleep(0.2 * (2**attempt))
                    continue
                raise NanoBananaClientError(
                    code="UPSTREAM_HTTP_ERROR",
                    message=(
                        f"Nano Banana API returned retryable HTTP "
                        f"{response.status_code}."
                    ),
                    retryable=True,
                    status_code=response.status_code,
                )

            if 400 <= response.status_code < 500:
                raise NanoBananaClientError(
                    code="UPSTREAM_CLIENT_ERROR",
                    message=(
                        f"Nano Banana API rejected request with HTTP "
                        f"{response.status_code}."
                    ),
                    retryable=False,
                    status_code=response.status_code,
                )

            if response.status_code < 200 or response.status_code >= 300:
                raise NanoBananaClientError(
                    code="UPSTREAM_HTTP_ERROR",
                    message=(
                        f"Nano Banana API returned unexpected HTTP "
                        f"{response.status_code}."
                    ),
                    retryable=False,
                    status_code=response.status_code,
                )

            output_bytes, output_mime = self._parse_and_validate_live_response(response)
            return NanoBananaResult(
                output_bytes=output_bytes,
                output_mime=output_mime,
                provider_mode="live",
                model=model,
                metadata={"preset": preset, "attempts": attempt + 1},
            )

        raise NanoBananaClientError(
            code="UPSTREAM_ERROR",
            message="Nano Banana API request failed after retries.",
            retryable=True,
        )

    def _parse_and_validate_live_response(
        self, response: httpx.Response
    ) -> tuple[bytes, str]:
        try:
            data = response.json()
        except (ValueError, TypeError) as exc:
            raise NanoBananaClientError(
                code="INVALID_UPSTREAM_RESPONSE",
                message="Nano Banana API returned invalid JSON.",
                retryable=False,
                status_code=response.status_code,
            ) from exc

        if not isinstance(data, dict):
            raise NanoBananaClientError(
                code="INVALID_UPSTREAM_RESPONSE",
                message="Nano Banana API JSON payload must be an object.",
                retryable=False,
                status_code=response.status_code,
            )

        candidates = data.get("candidates")
        if not isinstance(candidates, list) or not candidates:
            raise NanoBananaClientError(
                code="INVALID_UPSTREAM_RESPONSE",
                message="Nano Banana API response missing candidates.",
                retryable=False,
                status_code=response.status_code,
            )

        first_candidate = candidates[0]
        if not isinstance(first_candidate, dict):
            raise NanoBananaClientError(
                code="INVALID_UPSTREAM_RESPONSE",
                message="Nano Banana API candidate entry is malformed.",
                retryable=False,
                status_code=response.status_code,
            )

        content = first_candidate.get("content")
        if not isinstance(content, dict):
            raise NanoBananaClientError(
                code="INVALID_UPSTREAM_RESPONSE",
                message="Nano Banana API candidate missing content.",
                retryable=False,
                status_code=response.status_code,
            )

        parts = content.get("parts")
        if not isinstance(parts, list):
            raise NanoBananaClientError(
                code="INVALID_UPSTREAM_RESPONSE",
                message="Nano Banana API content missing parts list.",
                retryable=False,
                status_code=response.status_code,
            )

        raw_mime: str | None = None
        raw_b64: str | None = None
        for part in parts:
            if not isinstance(part, dict):
                continue
            inline_camel = part.get("inlineData")
            inline_snake = part.get("inline_data")
            if isinstance(inline_camel, dict):
                mime_val = inline_camel.get("mimeType")
                data_val = inline_camel.get("data")
                if isinstance(mime_val, str) and isinstance(data_val, str):
                    raw_mime = mime_val.strip().lower()
                    raw_b64 = data_val
                    break
            if isinstance(inline_snake, dict):
                mime_val = inline_snake.get("mime_type")
                data_val = inline_snake.get("data")
                if isinstance(mime_val, str) and isinstance(data_val, str):
                    raw_mime = mime_val.strip().lower()
                    raw_b64 = data_val
                    break

        if not raw_mime or raw_b64 is None:
            raise NanoBananaClientError(
                code="INVALID_UPSTREAM_RESPONSE",
                message="Nano Banana API response did not contain an image part.",
                retryable=False,
                status_code=response.status_code,
            )

        if raw_mime not in _SUPPORTED_OUTPUT_MIMES:
            raise NanoBananaClientError(
                code="INVALID_UPSTREAM_RESPONSE",
                message=f"Nano Banana API returned unsupported image MIME '{raw_mime}'.",
                retryable=False,
                status_code=response.status_code,
            )

        compact_b64 = "".join(raw_b64.split())
        if not compact_b64:
            raise NanoBananaClientError(
                code="INVALID_UPSTREAM_RESPONSE",
                message="Nano Banana API returned empty base64 image payload.",
                retryable=False,
                status_code=response.status_code,
            )

        try:
            decoded_bytes = base64.b64decode(compact_b64, validate=True)
        except (binascii.Error, ValueError) as exc:
            raise NanoBananaClientError(
                code="INVALID_UPSTREAM_RESPONSE",
                message="Nano Banana API returned invalid base64 image data.",
                retryable=False,
                status_code=response.status_code,
            ) from exc

        if not decoded_bytes:
            raise NanoBananaClientError(
                code="INVALID_UPSTREAM_RESPONSE",
                message="Nano Banana API returned empty decoded image bytes.",
                retryable=False,
                status_code=response.status_code,
            )

        try:
            with Image.open(io.BytesIO(decoded_bytes)) as img:
                img_format = (img.format or "").upper()
                img.load()
                if img_format not in _MIME_TO_PILLOW_FORMAT.values():
                    raise NanoBananaClientError(
                        code="INVALID_UPSTREAM_RESPONSE",
                        message=(
                            f"Nano Banana API returned unsupported decoded image "
                            f"format '{img_format}'."
                        ),
                        retryable=False,
                        status_code=response.status_code,
                    )
        except NanoBananaClientError:
            raise
        except (
            UnidentifiedImageError,
            Image.DecompressionBombError,
            OSError,
            ValueError,
        ) as exc:
            raise NanoBananaClientError(
                code="INVALID_UPSTREAM_RESPONSE",
                message="Nano Banana API returned unreadable image bytes.",
                retryable=False,
                status_code=response.status_code,
            ) from exc

        return decoded_bytes, raw_mime

    async def _process_live_wavespeed(
        self,
        image_bytes: bytes,
        input_mime: str,
        preset: str,
        prompt: str,
    ) -> NanoBananaResult:
        api_key = self.settings.NANABANANA_API_KEY.strip()
        base_url = self.settings.NANABANANA_BASE_URL.rstrip("/")
        if "wavespeed.ai" not in base_url.lower():
            base_url = "https://api.wavespeed.ai/api/v3"

        model = self.settings.NANABANANA_MODEL.strip().lstrip("/")
        if preset == "layer_decomposition":
            model = "google/nano-banana-3/layer-decomposition"
        elif not model or model == "gemini-nano-banana-3":
            model = "google/nano-banana-3/edit"

        url = f"{base_url}/{model}"
        headers = {
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
        }
        data_uri = (
            f"data:{input_mime};base64,"
            f"{base64.b64encode(image_bytes).decode('ascii')}"
        )
        if preset == "layer_decomposition":
            payload: dict[str, Any] = {
                "image": data_uri,
                "prompt": prompt,
                "num_layers": 4,
                "resolution": "1k",
                "enable_sync_mode": True,
            }
        else:
            payload = {
                "prompt": prompt,
                "images": [data_uri],
                "output_format": "png",
                "enable_sync_mode": True,
            }

        client = self._get_http_client()
        max_retries = max(0, int(self.settings.NANABANANA_MAX_RETRIES))
        response: httpx.Response | None = None

        for attempt in range(max_retries + 1):
            try:
                response = await client.post(url, headers=headers, json=payload)
            except httpx.TimeoutException as exc:
                if attempt < max_retries:
                    await asyncio.sleep(0.5 * (2**attempt))
                    continue
                raise NanoBananaClientError(
                    code="UPSTREAM_TIMEOUT",
                    message=f"WaveSpeed API request timed out: {exc}",
                    retryable=True,
                ) from exc
            except httpx.TransportError as exc:
                if attempt < max_retries:
                    await asyncio.sleep(0.5 * (2**attempt))
                    continue
                raise NanoBananaClientError(
                    code="UPSTREAM_TRANSPORT_ERROR",
                    message=f"WaveSpeed API transport error: {exc}",
                    retryable=True,
                ) from exc

            if response.status_code in _RETRYABLE_STATUS_CODES:
                if attempt < max_retries:
                    await asyncio.sleep(0.5 * (2**attempt))
                    continue
                raise NanoBananaClientError(
                    code="UPSTREAM_HTTP_ERROR",
                    message=f"WaveSpeed API returned HTTP {response.status_code}: {response.text[:300]}",
                    retryable=True,
                    status_code=response.status_code,
                )

            if response.status_code < 200 or response.status_code >= 300:
                raise NanoBananaClientError(
                    code="UPSTREAM_CLIENT_ERROR"
                    if 400 <= response.status_code < 500
                    else "UPSTREAM_HTTP_ERROR",
                    message=f"WaveSpeed API error HTTP {response.status_code}: {response.text[:300]}",
                    retryable=False,
                    status_code=response.status_code,
                )
            break

        assert response is not None
        try:
            body = response.json()
        except (ValueError, TypeError) as exc:
            raise NanoBananaClientError(
                code="INVALID_UPSTREAM_RESPONSE",
                message="WaveSpeed API returned invalid JSON.",
                retryable=False,
                status_code=response.status_code,
            ) from exc

        data = body.get("data", body) if isinstance(body, dict) else {}
        if not isinstance(data, dict):
            raise NanoBananaClientError(
                code="INVALID_UPSTREAM_RESPONSE",
                message="WaveSpeed API payload must be a JSON object.",
                retryable=False,
                status_code=response.status_code,
            )

        pred_id = data.get("id")
        outputs = data.get("outputs") or []
        status = str(data.get("status", "")).lower()
        urls_obj = data.get("urls") if isinstance(data.get("urls"), dict) else {}
        poll_url = urls_obj.get("get") or (
            f"{base_url}/predictions/{pred_id}/result" if pred_id else None
        )

        if not outputs and status not in ("completed", "succeeded") and poll_url:
            deadline = (
                asyncio.get_running_loop().time()
                + float(self.settings.NANABANANA_TIMEOUT_SECONDS)
            )
            while asyncio.get_running_loop().time() < deadline:
                await asyncio.sleep(1.5)
                try:
                    poll_resp = await client.get(
                        str(poll_url),
                        headers={"Authorization": f"Bearer {api_key}"},
                    )
                except httpx.HTTPError as exc:
                    raise NanoBananaClientError(
                        code="UPSTREAM_TRANSPORT_ERROR",
                        message=f"WaveSpeed poll error: {exc}",
                        retryable=True,
                    ) from exc

                if poll_resp.status_code >= 400:
                    raise NanoBananaClientError(
                        code="UPSTREAM_HTTP_ERROR",
                        message=f"WaveSpeed poll HTTP {poll_resp.status_code}: {poll_resp.text[:300]}",
                        retryable=poll_resp.status_code in _RETRYABLE_STATUS_CODES,
                        status_code=poll_resp.status_code,
                    )

                poll_body = poll_resp.json()
                data = poll_body.get("data", poll_body) if isinstance(poll_body, dict) else {}
                status = str(data.get("status", "")).lower()
                outputs = data.get("outputs") or []
                if status in ("failed", "canceled", "error"):
                    err_detail = data.get("error") or status
                    raise NanoBananaClientError(
                        code="UPSTREAM_TASK_FAILED",
                        message=f"WaveSpeed task failed: {err_detail}",
                        retryable=False,
                    )
                if outputs or status in ("completed", "succeeded"):
                    break
            else:
                raise NanoBananaClientError(
                    code="UPSTREAM_TIMEOUT",
                    message="WaveSpeed task did not complete before timeout.",
                    retryable=True,
                )

        if not isinstance(outputs, list) or not outputs or not isinstance(outputs[0], str):
            raise NanoBananaClientError(
                code="INVALID_UPSTREAM_RESPONSE",
                message=f"WaveSpeed API returned no output image (status={status!r}).",
                retryable=False,
            )

        format_to_mime = {v: k for k, v in _MIME_TO_PILLOW_FORMAT.items()}

        async def _fetch_and_validate(item_str: str) -> tuple[bytes, str]:
            val = item_str.strip()
            if val.startswith(("http://", "https://")):
                try:
                    dl_resp = await client.get(val)
                    dl_resp.raise_for_status()
                    raw = dl_resp.content
                except httpx.HTTPError as exc:
                    raise NanoBananaClientError(
                        code="UPSTREAM_DOWNLOAD_ERROR",
                        message=f"Failed to download WaveSpeed output image: {exc}",
                        retryable=True,
                    ) from exc
            elif val.startswith("data:") and "," in val:
                b64_part = val.split(",", 1)[1]
                raw = base64.b64decode("".join(b64_part.split()))
            else:
                raw = base64.b64decode("".join(val.split()))

            try:
                with Image.open(io.BytesIO(raw)) as img:
                    img_format = (img.format or "").upper()
                    img.load()
                    if img_format not in format_to_mime:
                        raise NanoBananaClientError(
                            code="INVALID_UPSTREAM_RESPONSE",
                            message=f"WaveSpeed returned unsupported image format '{img_format}'.",
                            retryable=False,
                        )
                    return raw, format_to_mime[img_format]
            except NanoBananaClientError:
                raise
            except (UnidentifiedImageError, Image.DecompressionBombError, OSError, ValueError) as exc:
                raise NanoBananaClientError(
                    code="INVALID_UPSTREAM_RESPONSE",
                    message=f"WaveSpeed returned unreadable image bytes: {exc}",
                    retryable=False,
                ) from exc

        layers: list[LayerOutput] = []
        if preset == "layer_decomposition":
            valid_items = [item for item in outputs if isinstance(item, str) and item.strip()]
            for idx, item_str in enumerate(valid_items):
                layer_bytes, layer_mime = await _fetch_and_validate(item_str)
                layer_name = "Background" if idx == 0 else f"Layer {idx}"
                layers.append(
                    LayerOutput(
                        name=layer_name,
                        output_bytes=layer_bytes,
                        output_mime=layer_mime,
                    )
                )
            primary_layer = layers[1] if len(layers) > 1 else layers[0]
            output_bytes, output_mime = primary_layer.output_bytes, primary_layer.output_mime
        else:
            output_bytes, output_mime = await _fetch_and_validate(outputs[0])

        return NanoBananaResult(
            output_bytes=output_bytes,
            output_mime=output_mime,
            provider_mode="live",
            model=model,
            layers=layers,
            metadata={
                "preset": preset,
                "provider": "wavespeed",
                "prediction_id": pred_id,
            },
        )
