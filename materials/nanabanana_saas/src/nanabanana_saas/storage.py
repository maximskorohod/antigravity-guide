from __future__ import annotations

import io
from pathlib import Path
import re

from PIL import Image, UnidentifiedImageError

from nanabanana_saas.models import NotFoundError, ValidationError


_FORMAT_TO_MIME_EXT: dict[str, tuple[str, str]] = {
    "JPEG": ("image/jpeg", "jpg"),
    "PNG": ("image/png", "png"),
    "WEBP": ("image/webp", "webp"),
}

_MIME_TO_EXT: dict[str, str] = {
    "image/jpeg": "jpg",
    "image/png": "png",
    "image/webp": "webp",
}

_SAFE_JOB_ID_RE = re.compile(r"^[A-Za-z0-9_-]{1,128}$")


class LocalStorage:
    """Safe disk storage with Pillow image verification and path containment."""

    def __init__(self, root_dir: Path, max_upload_bytes: int) -> None:
        self.root_dir = Path(root_dir)
        self.max_upload_bytes = max_upload_bytes

    def ensure_root(self) -> None:
        self.root_dir.mkdir(parents=True, exist_ok=True)

    def _validate_job_id(self, job_id: str) -> str:
        if not _SAFE_JOB_ID_RE.fullmatch(job_id):
            raise ValidationError("INVALID_JOB_ID", "Invalid job identifier.")
        return job_id

    def _resolve_safe(self, relative_path: str) -> Path:
        if not relative_path or "\x00" in relative_path:
            raise ValidationError("INVALID_PATH", "Invalid storage path.")
        rel = Path(relative_path)
        if rel.is_absolute() or rel.drive:
            raise ValidationError("INVALID_PATH", "Absolute storage paths are not allowed.")
        root_resolved = self.root_dir.resolve()
        candidate = (root_resolved / rel).resolve()
        if not candidate.is_relative_to(root_resolved) or candidate == root_resolved:
            raise ValidationError(
                "INVALID_PATH", "Storage path escapes configured root directory."
            )
        return candidate

    def validate_and_save_input(
        self, job_id: str, raw_bytes: bytes
    ) -> tuple[str, str]:
        safe_job_id = self._validate_job_id(job_id)

        if len(raw_bytes) == 0:
            raise ValidationError("EMPTY_FILE", "Uploaded image file is empty.")
        if len(raw_bytes) > self.max_upload_bytes:
            raise ValidationError(
                "FILE_TOO_LARGE",
                f"Uploaded file exceeds maximum allowed size of {self.max_upload_bytes} bytes.",
            )

        try:
            with Image.open(io.BytesIO(raw_bytes)) as img:
                img_format = (img.format or "").upper()
                if img_format not in _FORMAT_TO_MIME_EXT:
                    raise ValidationError(
                        "UNSUPPORTED_FORMAT",
                        f"Unsupported image format '{img.format or 'unknown'}'. "
                        "Accepted formats: JPEG, PNG, WEBP.",
                    )
                img.load()
                if img.width <= 0 or img.height <= 0:
                    raise ValidationError(
                        "INVALID_IMAGE", "Uploaded image has invalid dimensions."
                    )
        except ValidationError:
            raise
        except (
            UnidentifiedImageError,
            Image.DecompressionBombError,
            OSError,
            ValueError,
        ) as exc:
            raise ValidationError(
                "INVALID_IMAGE",
                "Uploaded file is not a valid supported image (JPEG, PNG, or WEBP).",
            ) from exc

        mime_type, ext = _FORMAT_TO_MIME_EXT[img_format]
        rel_path = f"{safe_job_id}/input.{ext}"
        target = self._resolve_safe(rel_path)
        self.ensure_root()
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(raw_bytes)
        return mime_type, rel_path

    def save_output(
        self, job_id: str, output_bytes: bytes, output_mime: str
    ) -> str:
        safe_job_id = self._validate_job_id(job_id)
        if not output_bytes:
            raise ValidationError("EMPTY_OUTPUT", "Processed output image is empty.")
        ext = _MIME_TO_EXT.get(output_mime.lower())
        if ext is None:
            raise ValidationError(
                "UNSUPPORTED_OUTPUT_MIME",
                f"Unsupported output MIME type '{output_mime}'.",
            )
        rel_path = f"{safe_job_id}/output.{ext}"
        target = self._resolve_safe(rel_path)
        self.ensure_root()
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(output_bytes)
        return rel_path

    def save_layer(
        self, job_id: str, layer_index: int, output_bytes: bytes, output_mime: str
    ) -> str:
        safe_job_id = self._validate_job_id(job_id)
        if layer_index < 0 or layer_index > 32:
            raise ValidationError("INVALID_LAYER_INDEX", "Layer index out of bounds.")
        if not output_bytes:
            raise ValidationError("EMPTY_OUTPUT", "Processed layer image is empty.")
        ext = _MIME_TO_EXT.get(output_mime.lower())
        if ext is None:
            raise ValidationError(
                "UNSUPPORTED_OUTPUT_MIME",
                f"Unsupported output MIME type '{output_mime}'.",
            )
        rel_path = f"{safe_job_id}/layer_{layer_index}.{ext}"
        target = self._resolve_safe(rel_path)
        self.ensure_root()
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(output_bytes)
        return rel_path

    def read_bytes(self, relative_path: str) -> bytes:
        target = self._resolve_safe(relative_path)
        if not target.is_file():
            raise NotFoundError(
                "FILE_NOT_FOUND",
                f"Stored image '{relative_path}' was not found.",
            )
        return target.read_bytes()
