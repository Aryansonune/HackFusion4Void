"""Secure citizen grievance image upload service (server-validated, atomic, deduplicated)."""

import hashlib
import os
from pathlib import Path
import re
import tempfile
import uuid

from fastapi import HTTPException, UploadFile, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.ai.image_analysis import (
    MAX_IMAGE_BYTES,
    MAX_INTAKE_IMAGES,
    analyze_evidence_image,
    sanitize_evidence_image,
)
from app.config import ROOT_DIR
from app.db.session import sqlite_write_ctx
from app.models.grievance import Grievance
from app.models.officer_workspace import GrievanceEvidence
from app.models.user import User
from app.schemas.intake import CitizenEvidenceUploadItem, CitizenEvidenceUploadResponse

MIME_TO_EXTENSION: dict[str, str] = {
    "image/jpeg": ".jpg",
    "image/png": ".png",
    "image/webp": ".webp",
}


def sanitize_original_filename(raw_name: str | None) -> str:
    base = Path(raw_name or "evidence.jpg").name
    cleaned = re.sub(r"[^A-Za-z0-9._-]", "_", base).strip("._")
    return (cleaned or "evidence")[:120]


async def persist_citizen_evidence_uploads(
    db: Session,
    *,
    citizen: User,
    grievance_id: str,
    files: list[UploadFile],
    evidence_root: Path | None = None,
) -> CitizenEvidenceUploadResponse:
    """Validate, deduplicate, and atomically persist citizen-uploaded evidence images."""
    grievance = db.get(Grievance, grievance_id)
    if grievance is None or grievance.citizen_user_id != citizen.user_id:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Grievance not found.")
    if not files or len(files) > MAX_INTAKE_IMAGES:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=f"Please upload between 1 and {MAX_INTAKE_IMAGES} images.",
        )

    staged: list[dict] = []
    for upload in files:
        raw = await upload.read(MAX_IMAGE_BYTES + 1)
        safe_name = sanitize_original_filename(upload.filename)
        sanitized_mime, sanitized_bytes = sanitize_evidence_image(
            filename=safe_name,
            claimed_content_type=upload.content_type,
            data=raw,
        )
        analyzed = analyze_evidence_image(
            filename=safe_name,
            claimed_content_type=upload.content_type,
            data=raw,
            description=grievance.title,
            sanitized_payload=(sanitized_mime, sanitized_bytes),
        )
        ext = MIME_TO_EXTENSION.get(sanitized_mime)
        if ext is None:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail=f"Unsupported image type for '{safe_name}'.",
            )
        digest = hashlib.sha256(sanitized_bytes).hexdigest()
        staged.append(
            {
                "raw": sanitized_bytes,
                "safe_name": safe_name,
                "content_type": sanitized_mime,
                "analyzed": analyzed,
                "ext": ext,
                "sha256": digest,
            }
        )

    evidence_dir = (evidence_root or (ROOT_DIR / "data" / "evidence")).resolve()
    evidence_dir.mkdir(parents=True, exist_ok=True)
    written_paths: list[Path] = []
    uploaded_items: list[CitizenEvidenceUploadItem] = []

    try:
        with sqlite_write_ctx(db):
            existing_rows = list(
                db.scalars(
                    select(GrievanceEvidence).where(
                        GrievanceEvidence.grievance_id == grievance.grievance_id
                    )
                ).all()
            )
            by_hash: dict[str, GrievanceEvidence] = {r.sha256: r for r in existing_rows}

            for item in staged:
                digest = item["sha256"]
                analyzed = item["analyzed"]
                existing = by_hash.get(digest)
                if existing is not None:
                    uploaded_items.append(
                        CitizenEvidenceUploadItem(
                            evidence_id=existing.evidence_id,
                            file_name=existing.original_filename,
                            content_type=existing.content_type,
                            file_size_bytes=existing.size_bytes,
                            sha256=existing.sha256,
                            created_at=existing.created_at,
                            authenticity_status=analyzed.authenticity_status,
                            provenance_risk=analyzed.provenance_risk,
                            classification=analyzed.classification,
                            ai_confidence=analyzed.ai_confidence,
                            human_review_required=analyzed.human_review_required,
                            reason_codes=analyzed.reason_codes or [],
                        )
                    )
                    continue

                evidence_id = str(uuid.uuid4())
                storage_key = f"{evidence_id}{item['ext']}"
                target_path = (evidence_dir / storage_key).resolve()
                if not target_path.is_relative_to(evidence_dir):
                    raise HTTPException(
                        status_code=status.HTTP_400_BAD_REQUEST,
                        detail="Invalid storage target.",
                    )
                fd, tmp_name = tempfile.mkstemp(
                    prefix=".tmp_ev_",
                    suffix=item["ext"],
                    dir=str(evidence_dir),
                )
                tmp_path = Path(tmp_name)
                try:
                    with os.fdopen(fd, "wb") as handle:
                        handle.write(item["raw"])
                        handle.flush()
                        os.fsync(handle.fileno())
                    os.replace(tmp_path, target_path)
                except Exception:
                    tmp_path.unlink(missing_ok=True)
                    raise
                written_paths.append(target_path)

                row = GrievanceEvidence(
                    evidence_id=evidence_id,
                    grievance_id=grievance.grievance_id,
                    uploaded_by_user_id=citizen.user_id,
                    original_filename=item["safe_name"],
                    content_type=item["content_type"],
                    size_bytes=len(item["raw"]),
                    storage_key=storage_key,
                    sha256=digest,
                    description=(
                        f"Citizen evidence ({analyzed.authenticity_status}, risk={analyzed.provenance_risk})"
                    ),
                )
                db.add(row)
                db.flush()
                by_hash[digest] = row
                uploaded_items.append(
                    CitizenEvidenceUploadItem(
                        evidence_id=row.evidence_id,
                        file_name=row.original_filename,
                        content_type=row.content_type,
                        file_size_bytes=row.size_bytes,
                        sha256=row.sha256,
                        created_at=row.created_at,
                        authenticity_status=analyzed.authenticity_status,
                        provenance_risk=analyzed.provenance_risk,
                        classification=analyzed.classification,
                        ai_confidence=analyzed.ai_confidence,
                        human_review_required=analyzed.human_review_required,
                        reason_codes=analyzed.reason_codes or [],
                    )
                )

            db.commit()
    except Exception:
        for path in written_paths:
            try:
                path.unlink(missing_ok=True)
            except OSError:
                pass
        raise

    return CitizenEvidenceUploadResponse(
        grievance_id=grievance.grievance_id,
        uploaded_count=len(uploaded_items),
        items=uploaded_items,
    )
