"""add artifact task metadata, models and image bundles

Revision ID: f2a8c4d6e9b1
Revises: c9f4a2b1d7e8
Create Date: 2026-12-24 00:00:00.000000
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "f2a8c4d6e9b1"
down_revision: Union[str, None] = "c9f4a2b1d7e8"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("sync_tasks") as batch:
        batch.add_column(sa.Column("kind", sa.String(length=32), nullable=False, server_default="image_sync"))
        batch.add_column(sa.Column("spec_json", sa.Text(), nullable=True))
        batch.add_column(sa.Column("phase", sa.String(length=32), nullable=True))
        batch.add_column(sa.Column("progress_current", sa.Integer(), nullable=False, server_default="0"))
        batch.add_column(sa.Column("progress_total", sa.Integer(), nullable=False, server_default="0"))
        batch.add_column(sa.Column("progress_unit", sa.String(length=16), nullable=True))
        batch.add_column(sa.Column("speed_bps", sa.Float(), nullable=True))
        batch.add_column(sa.Column("eta_seconds", sa.Integer(), nullable=True))
        batch.add_column(sa.Column("result_json", sa.Text(), nullable=True))
    op.create_index(op.f("ix_sync_tasks_kind"), "sync_tasks", ["kind"], unique=False)
    op.execute("UPDATE sync_tasks SET kind = 'image_repo_sync' WHERE task_type = 'repo'")

    op.create_table(
        "model_assets",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("root_id", sa.String(length=32), nullable=False, server_default="public"),
        sa.Column("dir_name", sa.String(length=500), nullable=False),
        sa.Column("path", sa.Text(), nullable=False),
        sa.Column("name", sa.String(length=500), nullable=False),
        sa.Column("kind", sa.String(length=32), nullable=False, server_default="model"),
        sa.Column("kind_label", sa.String(length=64), nullable=True),
        sa.Column("family", sa.String(length=100), nullable=True),
        sa.Column("formats_json", sa.Text(), nullable=True),
        sa.Column("capabilities_json", sa.Text(), nullable=True),
        sa.Column("size_bytes", sa.BigInteger(), nullable=False, server_default="0"),
        sa.Column("file_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("modified_at", sa.String(length=64), nullable=True),
        sa.Column("metadata_json", sa.Text(), nullable=True),
        sa.Column("files_json", sa.Text(), nullable=True),
        sa.Column("top_dirs_json", sa.Text(), nullable=True),
        sa.Column("files_truncated", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("manifest_provider", sa.String(length=32), nullable=True),
        sa.Column("manifest_repo", sa.String(length=500), nullable=True),
        sa.Column("manifest_revision", sa.String(length=200), nullable=True),
        sa.Column("manifest_commit", sa.String(length=100), nullable=True),
        sa.Column("manifest_generated_at", sa.String(length=64), nullable=True),
        sa.Column("manifest_file_count", sa.Integer(), nullable=True),
        sa.Column("manifest_total_bytes", sa.BigInteger(), nullable=True),
        sa.Column("manifest_source", sa.String(length=32), nullable=True),
        sa.Column("integrity_status", sa.String(length=32), nullable=True),
        sa.Column("last_checked_at", sa.String(length=64), nullable=True),
        sa.Column("integrity_counts_json", sa.Text(), nullable=True),
        sa.Column("last_check_json", sa.Text(), nullable=True),
        sa.Column("indexed_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("root_id", "dir_name", name="uq_model_assets_root_dir"),
    )
    op.create_index(op.f("ix_model_assets_id"), "model_assets", ["id"], unique=False)

    op.create_table(
        "image_bundles",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("bundle_name", sa.String(length=500), nullable=False),
        sa.Column("source_ref", sa.String(length=1000), nullable=False),
        sa.Column("manifest_digest", sa.String(length=200), nullable=True),
        sa.Column("platforms_json", sa.Text(), nullable=True),
        sa.Column("size_bytes", sa.BigInteger(), nullable=False, server_default="0"),
        sa.Column("state", sa.String(length=20), nullable=False, server_default="exporting"),
        sa.Column("oci_path", sa.Text(), nullable=True),
        sa.Column("export_path", sa.Text(), nullable=True),
        sa.Column("sidecar_path", sa.Text(), nullable=True),
        sa.Column("tar_sha256", sa.String(length=100), nullable=True),
        sa.Column("blobs", sa.Integer(), nullable=True),
        sa.Column("task_id", sa.Integer(), nullable=True),
        sa.Column("error", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("bundle_name"),
    )
    op.create_index(op.f("ix_image_bundles_id"), "image_bundles", ["id"], unique=False)
    op.create_index(op.f("ix_image_bundles_bundle_name"), "image_bundles", ["bundle_name"], unique=False)
    op.create_index(op.f("ix_image_bundles_state"), "image_bundles", ["state"], unique=False)
    op.create_index(op.f("ix_image_bundles_task_id"), "image_bundles", ["task_id"], unique=False)

    op.create_table(
        "registry_images",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("registry", sa.String(length=200), nullable=False),
        sa.Column("repository", sa.String(length=500), nullable=False),
        sa.Column("tag", sa.String(length=300), nullable=False),
        sa.Column("digest", sa.String(length=200), nullable=True),
        sa.Column("platforms_json", sa.Text(), nullable=True),
        sa.Column("size_bytes", sa.BigInteger(), nullable=False, server_default="0"),
        sa.Column("updated_at", sa.String(length=64), nullable=True),
        sa.Column("last_seen_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("source", sa.String(length=32), nullable=True),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(op.f("ix_registry_images_registry"), "registry_images", ["registry"], unique=False)
    op.create_index(op.f("ix_registry_images_id"), "registry_images", ["id"], unique=False)


def downgrade() -> None:
    op.drop_index(op.f("ix_registry_images_id"), table_name="registry_images")
    op.drop_index(op.f("ix_registry_images_registry"), table_name="registry_images")
    op.drop_table("registry_images")
    op.drop_index(op.f("ix_image_bundles_task_id"), table_name="image_bundles")
    op.drop_index(op.f("ix_image_bundles_state"), table_name="image_bundles")
    op.drop_index(op.f("ix_image_bundles_bundle_name"), table_name="image_bundles")
    op.drop_index(op.f("ix_image_bundles_id"), table_name="image_bundles")
    op.drop_table("image_bundles")
    op.drop_index(op.f("ix_model_assets_id"), table_name="model_assets")
    op.drop_table("model_assets")
    op.drop_index(op.f("ix_sync_tasks_kind"), table_name="sync_tasks")
    with op.batch_alter_table("sync_tasks") as batch:
        batch.drop_column("result_json")
        batch.drop_column("eta_seconds")
        batch.drop_column("speed_bps")
        batch.drop_column("progress_unit")
        batch.drop_column("progress_total")
        batch.drop_column("progress_current")
        batch.drop_column("phase")
        batch.drop_column("spec_json")
        batch.drop_column("kind")
