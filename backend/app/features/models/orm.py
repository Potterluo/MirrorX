"""SQLAlchemy models for the model artifact domain."""
from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy import BigInteger, Column, DateTime, Integer, String, Text, UniqueConstraint

from app.database import Base


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


class ModelAsset(Base):
    """Rebuildable index of a model directory on the model root."""

    __tablename__ = "model_assets"
    __table_args__ = (UniqueConstraint("root_id", "dir_name", name="uq_model_assets_root_dir"),)

    id = Column(Integer, primary_key=True, index=True, autoincrement=True)
    root_id = Column(String(32), nullable=False, default="public")
    dir_name = Column(String(500), nullable=False)
    path = Column(Text, nullable=False)
    name = Column(String(500), nullable=False)
    kind = Column(String(32), nullable=False, default="model")
    kind_label = Column(String(64), nullable=True)
    family = Column(String(100), nullable=True)
    formats_json = Column(Text, nullable=True, default="[]")
    capabilities_json = Column(Text, nullable=True, default="[]")
    size_bytes = Column(BigInteger, nullable=False, default=0)
    file_count = Column(Integer, nullable=False, default=0)
    modified_at = Column(String(64), nullable=True)
    metadata_json = Column(Text, nullable=True, default="{}")
    files_json = Column(Text, nullable=True, default="[]")
    top_dirs_json = Column(Text, nullable=True, default="[]")
    files_truncated = Column(Integer, nullable=False, default=0)
    # Mirrors the summary of .mirrorx-integrity.json; the file stays the
    # source of truth and the index can always be rebuilt from it.
    manifest_provider = Column(String(32), nullable=True)
    manifest_repo = Column(String(500), nullable=True)
    manifest_revision = Column(String(200), nullable=True)
    manifest_commit = Column(String(100), nullable=True)
    manifest_generated_at = Column(String(64), nullable=True)
    manifest_file_count = Column(Integer, nullable=True)
    manifest_total_bytes = Column(BigInteger, nullable=True)
    manifest_source = Column(String(32), nullable=True)
    integrity_status = Column(String(32), nullable=True)
    last_checked_at = Column(String(64), nullable=True)
    integrity_counts_json = Column(Text, nullable=True)
    last_check_json = Column(Text, nullable=True)
    indexed_at = Column(DateTime, nullable=False, default=_utcnow)
    updated_at = Column(DateTime, nullable=False, default=_utcnow, onupdate=_utcnow)


class ImageBundle(Base):
    """A locally exported offline image bundle (OCI layout + tar + sidecar)."""

    __tablename__ = "image_bundles"

    id = Column(Integer, primary_key=True, index=True, autoincrement=True)
    bundle_name = Column(String(500), nullable=False, unique=True, index=True)
    source_ref = Column(String(1000), nullable=False)
    manifest_digest = Column(String(200), nullable=True)
    platforms_json = Column(Text, nullable=True, default="[]")
    size_bytes = Column(BigInteger, nullable=False, default=0)
    state = Column(String(20), nullable=False, default="exporting", index=True)
    oci_path = Column(Text, nullable=True)
    export_path = Column(Text, nullable=True)
    sidecar_path = Column(Text, nullable=True)
    tar_sha256 = Column(String(100), nullable=True)
    blobs = Column(Integer, nullable=True, default=0)
    task_id = Column(Integer, nullable=True, index=True)
    error = Column(Text, nullable=True)
    created_at = Column(DateTime, nullable=False, default=_utcnow)
    finished_at = Column(DateTime, nullable=True)


class RegistryImage(Base):
    """Read-only cache of images discovered in known registries."""

    __tablename__ = "registry_images"

    id = Column(Integer, primary_key=True, index=True, autoincrement=True)
    registry = Column(String(200), nullable=False, index=True)
    repository = Column(String(500), nullable=False)
    tag = Column(String(300), nullable=False, default="latest")
    digest = Column(String(200), nullable=True)
    platforms_json = Column(Text, nullable=True, default="[]")
    size_bytes = Column(BigInteger, nullable=False, default=0)
    updated_at = Column(String(64), nullable=True)
    last_seen_at = Column(DateTime, nullable=False, default=_utcnow)
    source = Column(String(32), nullable=True, default="known")
