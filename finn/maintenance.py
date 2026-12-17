"""Retention for reproducible PDF files and operational database rows."""
from __future__ import annotations

import argparse
import json
import os
import re
import time
from datetime import datetime, timedelta, timezone

from sqlalchemy import delete, func, select

from .database import session
from .models import IngestRun, LLMCache, LLMCall, LLMQuota, ResearchJob
from .sources.pdfstore import PDF_DIR

PDF_NAME = re.compile(r"[a-f0-9]{64}\.pdf")
PDF_MAX_AGE_DAYS = 30
PDF_MAX_BYTES = 256 * 1024 * 1024


def prune_pdfs(apply: bool = False, directory=PDF_DIR, *, now=None, max_bytes=PDF_MAX_BYTES) -> dict:
    """Evict old files first, then oldest files above the byte cap."""
    now = time.time() if now is None else now
    entries = []
    for path in directory.iterdir() if directory.exists() else ():
        temporary = path.name.startswith("finn-pdf-") and path.suffix == ".tmp"
        if (not PDF_NAME.fullmatch(path.name) and not temporary) or path.is_symlink():
            continue
        try:
            stat = path.stat()
        except FileNotFoundError:
            continue
        if path.is_file() and (not temporary or stat.st_mtime < now - 86400):
            entries.append((stat.st_mtime, stat.st_size, path))
    before = remaining = sum(size for _, size, _ in entries)
    removed = 0
    errors = []
    for modified, size, path in sorted(entries):
        # Allow concurrent parsing and atomic writes to finish.
        if modified > now - 3600:
            continue
        if path.suffix == ".pdf" and modified >= now - PDF_MAX_AGE_DAYS * 86400 and remaining <= max_bytes:
            continue
        if apply:
            try:
                path.unlink(missing_ok=True)
            except OSError as exc:
                errors.append(f"{path.name}: {exc.strerror}")
                continue
        remaining -= size
        removed += 1
    return {"files": len(entries), "removed": removed, "bytes_before": before,
            "bytes_after": remaining, "bytes_reclaimed": before - remaining, "errors": errors}


def prune_database(apply: bool = False, now: datetime | None = None) -> dict[str, int]:
    now = now or datetime.now(timezone.utc)
    policies = (
        (IngestRun, IngestRun.at < now - timedelta(days=90)),
        (LLMCall, LLMCall.at < now - timedelta(days=180)),
        (LLMCache, LLMCache.created_at < now - timedelta(days=180)),
        (LLMQuota, LLMQuota.day < now.date() - timedelta(days=7)),
        (ResearchJob, (ResearchJob.updated_at < now - timedelta(days=45))
         & ResearchJob.status.in_(("done", "failed"))),
    )
    with session() as s:
        return {
            model.__tablename__: (
                s.execute(delete(model).where(condition)).rowcount if apply
                else s.scalar(select(func.count()).select_from(model).where(condition))
            )
            for model, condition in policies
        }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--apply", action="store_true", help="Delete eligible entries. Default is a dry run.")
    scope = parser.add_mutually_exclusive_group()
    scope.add_argument("--files-only", action="store_true")
    scope.add_argument("--db-only", action="store_true")
    args = parser.parse_args()
    if args.apply and not args.files_only and not os.getenv("DATABASE_URL"):
        parser.error("DATABASE_URL is required for database cleanup. Use --files-only for local PDF cleanup.")
    result = {"apply": args.apply}
    if not args.db_only:
        result["pdf_cache"] = prune_pdfs(args.apply)
    if not args.files_only:
        result["database"] = prune_database(args.apply)
    print(json.dumps(result, indent=2))
    return int(bool(result.get("pdf_cache", {}).get("errors")))


if __name__ == "__main__":
    raise SystemExit(main())
