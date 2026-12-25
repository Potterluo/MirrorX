"""drop image bundles table (bundle catalog is file-backed)

Revision ID: 3e5f7a9c1b2d
Revises: f2a8c4d6e9b1
Create Date: 2026-12-25 15:00:00.000000
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "3e5f7a9c1b2d"
down_revision: Union[str, None] = "f2a8c4d6e9b1"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Exported bundles are now catalogued by IMAGE_STORE_PATH/.mirrorx-image-bundles.json.
    op.drop_table("image_bundles")


def downgrade() -> None:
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
