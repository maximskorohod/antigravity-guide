from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager
from typing import Any

import anyio
from fastapi import FastAPI, File, Form, Query, Request, Response, UploadFile
from fastapi.responses import HTMLResponse, JSONResponse

from nanabanana_saas.config import Settings
from nanabanana_saas.db import JobStore
from nanabanana_saas.models import (
    PRESETS,
    AppError,
    ConflictError,
    ErrorDetail,
    ErrorResponse,
    HealthResponse,
    JobResponse,
    JobsListResponse,
    NotFoundError,
    PresetsResponse,
    ValidationError,
)
from nanabanana_saas.nanabanana_client import NanoBananaClient
from nanabanana_saas.service import PhotoProcessingService
from nanabanana_saas.storage import LocalStorage
from nanabanana_saas.web import render_index_html


_UPLOAD_CHUNK_SIZE = 64 * 1024


async def _read_bounded_upload(file: UploadFile, max_bytes: int) -> bytes:
    """Read an UploadFile in fixed chunks, failing immediately if max_bytes is exceeded."""
    chunks: list[bytes] = []
    total = 0
    try:
        while True:
            chunk = await file.read(_UPLOAD_CHUNK_SIZE)
            if not chunk:
                break
            total += len(chunk)
            if total > max_bytes:
                raise ValidationError(
                    "FILE_TOO_LARGE",
                    f"Uploaded file exceeds maximum allowed size of {max_bytes} bytes.",
                )
            chunks.append(chunk)
    finally:
        await file.close()
    return b"".join(chunks)


def create_app(
    settings: Settings | None = None,
    *,
    client: NanoBananaClient | None = None,
) -> FastAPI:
    """Create a configured FastAPI application without side effects at import time."""
    resolved_settings = settings or Settings()
    resolved_client = client or NanoBananaClient(resolved_settings)
    store = JobStore(resolved_settings.DATABASE_PATH)
    storage = LocalStorage(
        root_dir=resolved_settings.STORAGE_DIR,
        max_upload_bytes=resolved_settings.MAX_UPLOAD_BYTES,
    )
    service = PhotoProcessingService(
        store=store,
        storage=storage,
        client=resolved_client,
        settings=resolved_settings,
    )

    @asynccontextmanager
    async def lifespan(fastapi_app: FastAPI):
        resolved_settings.validate_runtime()
        await anyio.to_thread.run_sync(store.init_schema)
        await anyio.to_thread.run_sync(storage.ensure_root)
        tasks: set[asyncio.Task[Any]] = set()
        fastapi_app.state.tasks = tasks
        try:
            yield
        finally:
            pending = list(tasks)
            for task in pending:
                task.cancel()
            if pending:
                await asyncio.gather(*pending, return_exceptions=True)
            await resolved_client.aclose()
            await anyio.to_thread.run_sync(store.close)

    fastapi_app = FastAPI(
        title="Nano Banana 3 Photo Processing SaaS MVP",
        version="0.1.0",
        lifespan=lifespan,
    )
    fastapi_app.state.settings = resolved_settings
    fastapi_app.state.store = store
    fastapi_app.state.storage = storage
    fastapi_app.state.client = resolved_client
    fastapi_app.state.service = service
    fastapi_app.state.tasks = set()

    @fastapi_app.exception_handler(AppError)
    async def handle_app_error(_request: Request, exc: AppError) -> JSONResponse:
        body = ErrorResponse(error=ErrorDetail(code=exc.code, message=exc.message))
        return JSONResponse(status_code=exc.status_code, content=body.model_dump())

    @fastapi_app.get("/", response_class=HTMLResponse)
    async def index() -> HTMLResponse:
        html_content = render_index_html(
            provider_mode=resolved_settings.effective_provider(),
            model=resolved_settings.NANABANANA_MODEL,
            presets=list(PRESETS.values()),
        )
        return HTMLResponse(content=html_content, status_code=200)

    @fastapi_app.get("/api/v1/health", response_model=HealthResponse)
    async def health() -> HealthResponse:
        db_ok = await anyio.to_thread.run_sync(store.ping)
        return HealthResponse(
            status="ok",
            provider_mode=resolved_settings.effective_provider(),
            model=resolved_settings.NANABANANA_MODEL,
            db_ok=db_ok,
        )

    @fastapi_app.get("/api/v1/presets", response_model=PresetsResponse)
    async def list_presets() -> PresetsResponse:
        return PresetsResponse(presets=list(PRESETS.values()))

    @fastapi_app.post("/api/v1/jobs", response_model=JobResponse)
    async def create_job(
        file: UploadFile = File(...),
        preset: str = Form("enhance"),
        prompt: str = Form(""),
        wait: bool = Query(False),
    ) -> JSONResponse:
        raw_bytes = await _read_bounded_upload(file, resolved_settings.MAX_UPLOAD_BYTES)
        job = await service.submit_job(
            filename=file.filename,
            raw_bytes=raw_bytes,
            preset=preset,
            prompt=prompt,
        )

        if not wait:
            task = asyncio.create_task(service.run_job(job.id))
            fastapi_app.state.tasks.add(task)
            task.add_done_callback(fastapi_app.state.tasks.discard)
            return JSONResponse(
                status_code=202,
                content=JobResponse(job=job).model_dump(),
            )

        completed = await service.run_job(job.id)
        if completed.status == "succeeded":
            return JSONResponse(
                status_code=201,
                content=JobResponse(job=completed).model_dump(),
            )

        return JSONResponse(
            status_code=502,
            content={
                "error": {
                    "code": completed.error_code or "PROCESSING_FAILED",
                    "message": completed.error_message or "Photo processing failed.",
                },
                "job_id": completed.id,
            },
        )

    @fastapi_app.get("/api/v1/jobs", response_model=JobsListResponse)
    async def list_jobs(
        limit: int = Query(50, ge=1, le=200),
        offset: int = Query(0, ge=0),
    ) -> JobsListResponse:
        jobs = await anyio.to_thread.run_sync(store.list_jobs, limit, offset)
        return JobsListResponse(jobs=jobs)

    @fastapi_app.get("/api/v1/jobs/{job_id}", response_model=JobResponse)
    async def get_job(job_id: str) -> JobResponse:
        job = await anyio.to_thread.run_sync(store.get_job, job_id)
        if job is None:
            raise NotFoundError("JOB_NOT_FOUND", f"Job '{job_id}' not found.")
        return JobResponse(job=job)

    @fastapi_app.get("/api/v1/jobs/{job_id}/input")
    async def get_job_input(job_id: str) -> Response:
        job = await anyio.to_thread.run_sync(store.get_job, job_id)
        if job is None:
            raise NotFoundError("JOB_NOT_FOUND", f"Job '{job_id}' not found.")
        data = await anyio.to_thread.run_sync(storage.read_bytes, job.input_path)
        return Response(content=data, media_type=job.input_mime)

    @fastapi_app.get("/api/v1/jobs/{job_id}/result")
    async def get_job_result(job_id: str) -> Response:
        job = await anyio.to_thread.run_sync(store.get_job, job_id)
        if job is None:
            raise NotFoundError("JOB_NOT_FOUND", f"Job '{job_id}' not found.")
        if job.status != "succeeded" or not job.output_path or not job.output_mime:
            raise ConflictError(
                "RESULT_NOT_READY",
                f"Job '{job_id}' result is not ready (status: '{job.status}').",
            )
        data = await anyio.to_thread.run_sync(storage.read_bytes, job.output_path)
        return Response(content=data, media_type=job.output_mime)

    @fastapi_app.get("/api/v1/jobs/{job_id}/layers/{layer_index}")
    async def get_job_layer(job_id: str, layer_index: int) -> Response:
        job = await anyio.to_thread.run_sync(store.get_job, job_id)
        if job is None:
            raise NotFoundError("JOB_NOT_FOUND", f"Job '{job_id}' not found.")
        if job.status != "succeeded" or not job.layers:
            raise ConflictError(
                "LAYERS_NOT_READY",
                f"Job '{job_id}' layers are not ready (status: '{job.status}').",
            )
        matching = [layer for layer in job.layers if layer.index == layer_index]
        if not matching:
            raise NotFoundError(
                "LAYER_NOT_FOUND",
                f"Layer {layer_index} not found for job '{job_id}'.",
            )
        layer = matching[0]
        data = await anyio.to_thread.run_sync(storage.read_bytes, layer.path)
        return Response(content=data, media_type=layer.mime)

    return fastapi_app


app = create_app()
