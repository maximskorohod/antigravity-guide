from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field


class PresetDefinition(BaseModel):
    id: str
    name: str
    description: str
    default_prompt: str


class LayerRecord(BaseModel):
    index: int
    name: str
    mime: str
    path: str


PRESETS: dict[str, PresetDefinition] = {
    "enhance": PresetDefinition(
        id="enhance",
        name="Studio Enhance",
        description="Studio lighting, clarity, sharpness, and balanced color enhancement.",
        default_prompt=(
            "Enhance photo quality with balanced studio lighting, crisp details, "
            "natural color vibrancy, and clean contrast without altering the subject."
        ),
    ),
    "background_remove": PresetDefinition(
        id="background_remove",
        name="Background Removal",
        description="Isolate the primary subject on a clean transparent RGBA PNG backdrop.",
        default_prompt=(
            "Remove the background cleanly and isolate the main subject on a "
            "transparent RGBA PNG background with smooth edges."
        ),
    ),
    "layer_decomposition": PresetDefinition(
        id="layer_decomposition",
        name="Layer Decomposition (слои)",
        description="Разложение фото на отдельные RGBA-слои (фон + объекты) с перетаскиванием на холсте.",
        default_prompt=(
            "Decompose the image into clean separate background and foreground object layers."
        ),
    ),
    "custom": PresetDefinition(
        id="custom",
        name="Custom Prompt",
        description="Custom prompt-driven photo edit using Nano Banana 3 (max 1000 chars).",
        default_prompt="",
    ),
}


class PhotoJobRecord(BaseModel):
    id: str
    preset: str
    prompt: str
    provider_mode: Literal["demo", "live"]
    model: str
    status: Literal["queued", "processing", "succeeded", "failed"]
    input_filename: str
    input_mime: str
    input_path: str
    output_mime: str | None = None
    output_path: str | None = None
    layers: list[LayerRecord] = Field(default_factory=list)
    error_code: str | None = None
    error_message: str | None = None
    processing_ms: int | None = None
    created_at: str
    updated_at: str


class HealthResponse(BaseModel):
    status: Literal["ok"]
    provider_mode: Literal["demo", "live"]
    model: str
    db_ok: bool


class PresetsResponse(BaseModel):
    presets: list[PresetDefinition]


class JobResponse(BaseModel):
    job: PhotoJobRecord


class JobsListResponse(BaseModel):
    jobs: list[PhotoJobRecord]


class ErrorDetail(BaseModel):
    code: str
    message: str


class ErrorResponse(BaseModel):
    error: ErrorDetail


class AppError(Exception):
    def __init__(self, code: str, message: str, status_code: int = 400) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.status_code = status_code


class ValidationError(AppError):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(code=code, message=message, status_code=422)


class NotFoundError(AppError):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(code=code, message=message, status_code=404)


class ConflictError(AppError):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(code=code, message=message, status_code=409)
