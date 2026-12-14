from __future__ import annotations

import logging
from pathlib import PurePosixPath
import time
import unicodedata
import uuid

import anyio

from nanabanana_saas.config import Settings
from nanabanana_saas.db import JobStore
from nanabanana_saas.models import (
    PRESETS,
    AppError,
    LayerRecord,
    PhotoJobRecord,
    ValidationError,
)
from nanabanana_saas.nanabanana_client import NanoBananaClient, NanoBananaClientError
from nanabanana_saas.storage import LocalStorage


logger = logging.getLogger(__name__)

_MAX_PROMPT_LENGTH = 1000
_MAX_FILENAME_LENGTH = 255


def sanitize_filename(filename: str | None) -> str:
    """Normalize an uploaded filename to a safe basename without path or control chars."""
    if not filename:
        return "upload"
    normalized = filename.replace("\\", "/")
    basename = PurePosixPath(normalized).name
    cleaned = "".join(
        ch
        for ch in basename
        if ord(ch) >= 32 and ord(ch) != 127 and not unicodedata.category(ch).startswith("C")
    ).strip()
    if not cleaned or cleaned in (".", ".."):
        return "upload"
    return cleaned[:_MAX_FILENAME_LENGTH]


class PhotoProcessingService:
    """Coordinates upload validation, job persistence, and Nano Banana 3 execution."""

    def __init__(
        self,
        store: JobStore,
        storage: LocalStorage,
        client: NanoBananaClient,
        settings: Settings,
    ) -> None:
        self.store = store
        self.storage = storage
        self.client = client
        self.settings = settings

    def _resolve_preset_and_prompt(self, preset: str, prompt: str | None) -> tuple[str, str]:
        if preset not in PRESETS:
            raise ValidationError(
                "INVALID_PRESET",
                f"Unknown preset '{preset}'. Allowed presets: {', '.join(PRESETS)}.",
            )

        cleaned_prompt = (prompt or "").strip()
        if len(cleaned_prompt) > _MAX_PROMPT_LENGTH:
            raise ValidationError(
                "PROMPT_TOO_LONG",
                f"Prompt length must not exceed {_MAX_PROMPT_LENGTH} characters.",
            )

        if preset == "custom":
            if not cleaned_prompt:
                raise ValidationError(
                    "EMPTY_CUSTOM_PROMPT",
                    "A non-empty prompt is required when preset is 'custom'.",
                )
            return preset, cleaned_prompt

        effective_prompt = cleaned_prompt or PRESETS[preset].default_prompt
        return preset, effective_prompt

    async def submit_job(
        self,
        filename: str | None,
        raw_bytes: bytes,
        preset: str,
        prompt: str | None = "",
    ) -> PhotoJobRecord:
        safe_filename = sanitize_filename(filename)
        validated_preset, effective_prompt = self._resolve_preset_and_prompt(preset, prompt)
        job_id = uuid.uuid4().hex

        input_mime, input_path = await anyio.to_thread.run_sync(
            self.storage.validate_and_save_input,
            job_id,
            raw_bytes,
        )

        provider_mode = self.settings.effective_provider()
        model = self.settings.NANABANANA_MODEL

        return await anyio.to_thread.run_sync(
            self.store.create_job,
            job_id,
            validated_preset,
            effective_prompt,
            provider_mode,
            model,
            safe_filename,
            input_mime,
            input_path,
        )

    async def run_job(self, job_id: str) -> PhotoJobRecord:
        started = time.monotonic()
        job = await anyio.to_thread.run_sync(self.store.mark_processing, job_id)

        try:
            raw_input = await anyio.to_thread.run_sync(self.storage.read_bytes, job.input_path)
            result = await self.client.process_image(
                image_bytes=raw_input,
                input_mime=job.input_mime,
                preset=job.preset,
                prompt=job.prompt,
            )
            output_path = await anyio.to_thread.run_sync(
                self.storage.save_output,
                job_id,
                result.output_bytes,
                result.output_mime,
            )
            saved_layers: list[LayerRecord] = []
            for idx, layer in enumerate(result.layers):
                layer_path = await anyio.to_thread.run_sync(
                    self.storage.save_layer,
                    job_id,
                    idx,
                    layer.output_bytes,
                    layer.output_mime,
                )
                saved_layers.append(
                    LayerRecord(
                        index=idx,
                        name=layer.name,
                        mime=layer.output_mime,
                        path=layer_path,
                    )
                )
            elapsed_ms = max(0, int((time.monotonic() - started) * 1000))
            return await anyio.to_thread.run_sync(
                self.store.mark_succeeded,
                job_id,
                result.output_mime,
                output_path,
                elapsed_ms,
                saved_layers,
            )
        except NanoBananaClientError as exc:
            elapsed_ms = max(0, int((time.monotonic() - started) * 1000))
            return await anyio.to_thread.run_sync(
                self.store.mark_failed,
                job_id,
                exc.code,
                exc.message,
                elapsed_ms,
            )
        except AppError as exc:
            elapsed_ms = max(0, int((time.monotonic() - started) * 1000))
            return await anyio.to_thread.run_sync(
                self.store.mark_failed,
                job_id,
                exc.code,
                exc.message,
                elapsed_ms,
            )
        except Exception as exc:
            logger.exception("Unexpected error while processing job %s", job_id)
            elapsed_ms = max(0, int((time.monotonic() - started) * 1000))
            message = str(exc).strip() or "Unexpected processing error."
            return await anyio.to_thread.run_sync(
                self.store.mark_failed,
                job_id,
                "INTERNAL_PROCESSING_ERROR",
                message,
                elapsed_ms,
            )
