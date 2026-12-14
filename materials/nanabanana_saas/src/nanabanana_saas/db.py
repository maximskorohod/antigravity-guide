from __future__ import annotations

from datetime import datetime, timezone
import json
from pathlib import Path
import sqlite3
import threading
from typing import Literal

from nanabanana_saas.models import LayerRecord, NotFoundError, PhotoJobRecord


_CREATE_TABLE_SQL = """
CREATE TABLE IF NOT EXISTS photo_jobs (
    id TEXT PRIMARY KEY,
    preset TEXT NOT NULL,
    prompt TEXT NOT NULL,
    provider_mode TEXT NOT NULL CHECK (provider_mode IN ('demo', 'live')),
    model TEXT NOT NULL,
    status TEXT NOT NULL CHECK (status IN ('queued', 'processing', 'succeeded', 'failed')),
    input_filename TEXT NOT NULL,
    input_mime TEXT NOT NULL,
    input_path TEXT NOT NULL,
    output_mime TEXT NULL,
    output_path TEXT NULL,
    layers_json TEXT NULL,
    error_code TEXT NULL,
    error_message TEXT NULL,
    processing_ms INTEGER NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
"""

_SELECT_COLUMNS = (
    "id, preset, prompt, provider_mode, model, status, "
    "input_filename, input_mime, input_path, output_mime, output_path, "
    "layers_json, error_code, error_message, processing_ms, created_at, updated_at"
)


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _row_to_record(row: sqlite3.Row) -> PhotoJobRecord:
    raw_layers = row["layers_json"] if "layers_json" in row.keys() else None
    layers: list[LayerRecord] = []
    if raw_layers:
        try:
            parsed = json.loads(raw_layers)
            if isinstance(parsed, list):
                layers = [LayerRecord.model_validate(item) for item in parsed]
        except (ValueError, TypeError):
            layers = []
    return PhotoJobRecord(
        id=row["id"],
        preset=row["preset"],
        prompt=row["prompt"],
        provider_mode=row["provider_mode"],
        model=row["model"],
        status=row["status"],
        input_filename=row["input_filename"],
        input_mime=row["input_mime"],
        input_path=row["input_path"],
        output_mime=row["output_mime"],
        output_path=row["output_path"],
        layers=layers,
        error_code=row["error_code"],
        error_message=row["error_message"],
        processing_ms=row["processing_ms"],
        created_at=row["created_at"],
        updated_at=row["updated_at"],
    )


class JobStore:
    """Thread-safe SQLite repository for photo processing jobs."""

    def __init__(self, db_path: Path) -> None:
        self.db_path = Path(db_path)
        self._lock = threading.RLock()
        self._conn: sqlite3.Connection | None = None

    def _require_conn(self) -> sqlite3.Connection:
        if self._conn is None:
            raise RuntimeError(
                "JobStore is not initialized. Call init_schema() before using it."
            )
        return self._conn

    def init_schema(self) -> None:
        with self._lock:
            self.db_path.parent.mkdir(parents=True, exist_ok=True)
            if self._conn is None:
                conn = sqlite3.connect(
                    self.db_path,
                    timeout=10.0,
                    check_same_thread=False,
                )
                conn.row_factory = sqlite3.Row
                self._conn = conn
            self._conn.execute("PRAGMA journal_mode=WAL;")
            self._conn.execute("PRAGMA busy_timeout=10000;")
            self._conn.execute(_CREATE_TABLE_SQL)
            existing_cols = {
                row["name"]
                for row in self._conn.execute("PRAGMA table_info(photo_jobs);").fetchall()
            }
            if "layers_json" not in existing_cols:
                self._conn.execute("ALTER TABLE photo_jobs ADD COLUMN layers_json TEXT NULL;")
            self._conn.commit()

    def close(self) -> None:
        with self._lock:
            if self._conn is not None:
                self._conn.close()
                self._conn = None

    def ping(self) -> bool:
        with self._lock:
            if self._conn is None:
                return False
            try:
                cur = self._conn.execute("SELECT 1;")
                row = cur.fetchone()
                return row is not None and row[0] == 1
            except sqlite3.Error:
                return False

    def create_job(
        self,
        job_id: str,
        preset: str,
        prompt: str,
        provider_mode: Literal["demo", "live"],
        model: str,
        input_filename: str,
        input_mime: str,
        input_path: str,
    ) -> PhotoJobRecord:
        now = _utc_now_iso()
        with self._lock:
            conn = self._require_conn()
            conn.execute(
                """
                INSERT INTO photo_jobs (
                    id, preset, prompt, provider_mode, model, status,
                    input_filename, input_mime, input_path,
                    output_mime, output_path, error_code, error_message,
                    processing_ms, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, 'queued', ?, ?, ?, NULL, NULL, NULL, NULL, NULL, ?, ?);
                """,
                (
                    job_id,
                    preset,
                    prompt,
                    provider_mode,
                    model,
                    input_filename,
                    input_mime,
                    input_path,
                    now,
                    now,
                ),
            )
            conn.commit()
            record = self.get_job(job_id)
            assert record is not None
            return record

    def mark_processing(self, job_id: str) -> PhotoJobRecord:
        now = _utc_now_iso()
        with self._lock:
            conn = self._require_conn()
            cur = conn.execute(
                """
                UPDATE photo_jobs
                SET status = 'processing',
                    updated_at = ?
                WHERE id = ?;
                """,
                (now, job_id),
            )
            conn.commit()
            if cur.rowcount == 0:
                raise NotFoundError("JOB_NOT_FOUND", f"Job '{job_id}' not found.")
            record = self.get_job(job_id)
            assert record is not None
            return record

    def mark_succeeded(
        self,
        job_id: str,
        output_mime: str,
        output_path: str,
        processing_ms: int,
        layers: list[LayerRecord] | None = None,
    ) -> PhotoJobRecord:
        now = _utc_now_iso()
        layers_json = (
            json.dumps([layer.model_dump() for layer in layers], ensure_ascii=False)
            if layers
            else None
        )
        with self._lock:
            conn = self._require_conn()
            cur = conn.execute(
                """
                UPDATE photo_jobs
                SET status = 'succeeded',
                    output_mime = ?,
                    output_path = ?,
                    layers_json = ?,
                    error_code = NULL,
                    error_message = NULL,
                    processing_ms = ?,
                    updated_at = ?
                WHERE id = ?;
                """,
                (output_mime, output_path, layers_json, processing_ms, now, job_id),
            )
            conn.commit()
            if cur.rowcount == 0:
                raise NotFoundError("JOB_NOT_FOUND", f"Job '{job_id}' not found.")
            record = self.get_job(job_id)
            assert record is not None
            return record

    def mark_failed(
        self,
        job_id: str,
        error_code: str,
        error_message: str,
        processing_ms: int,
    ) -> PhotoJobRecord:
        now = _utc_now_iso()
        with self._lock:
            conn = self._require_conn()
            cur = conn.execute(
                """
                UPDATE photo_jobs
                SET status = 'failed',
                    error_code = ?,
                    error_message = ?,
                    processing_ms = ?,
                    updated_at = ?
                WHERE id = ?;
                """,
                (error_code, error_message, processing_ms, now, job_id),
            )
            conn.commit()
            if cur.rowcount == 0:
                raise NotFoundError("JOB_NOT_FOUND", f"Job '{job_id}' not found.")
            record = self.get_job(job_id)
            assert record is not None
            return record

    def get_job(self, job_id: str) -> PhotoJobRecord | None:
        with self._lock:
            conn = self._require_conn()
            cur = conn.execute(
                f"SELECT {_SELECT_COLUMNS} FROM photo_jobs WHERE id = ?;",
                (job_id,),
            )
            row = cur.fetchone()
            return _row_to_record(row) if row is not None else None

    def list_jobs(self, limit: int = 50, offset: int = 0) -> list[PhotoJobRecord]:
        safe_limit = max(0, int(limit))
        safe_offset = max(0, int(offset))
        with self._lock:
            conn = self._require_conn()
            cur = conn.execute(
                f"""
                SELECT {_SELECT_COLUMNS}
                FROM photo_jobs
                ORDER BY created_at DESC, rowid DESC
                LIMIT ? OFFSET ?;
                """,
                (safe_limit, safe_offset),
            )
            return [_row_to_record(row) for row in cur.fetchall()]
