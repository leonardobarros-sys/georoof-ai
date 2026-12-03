"""Initial schema with PostGIS and D1 image metadata

Revision ID: 0001_initial_schema
Revises:
Create Date: 2026-11-26 19:15:00

"""
from typing import Sequence, Union
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql
import geoalchemy2

revision: str = "0001_initial_schema"
down_revision: Union[str, None] = None
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.execute("CREATE EXTENSION IF NOT EXISTS postgis")
    op.execute("CREATE EXTENSION IF NOT EXISTS pgcrypto")

    bind = op.get_bind()
    inspector = sa.inspect(bind)
    existing_tables = set(inspector.get_table_names())

    if "projects" not in existing_tables:
        op.create_table(
            "projects",
            sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, nullable=False),
            sa.Column("name", sa.String(length=160), nullable=False),
            sa.Column("description", sa.Text(), nullable=True),
            sa.Column("municipality", sa.String(length=120), nullable=True),
            sa.Column("state", sa.String(length=2), nullable=True),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        )

    if "images" not in existing_tables:
        op.create_table(
            "images",
            sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, nullable=False),
            sa.Column(
                "project_id",
                postgresql.UUID(as_uuid=True),
                sa.ForeignKey("projects.id", ondelete="CASCADE"),
                nullable=False,
            ),
            sa.Column("original_filename", sa.String(length=255), nullable=False),
            sa.Column("stored_filename", sa.String(length=255), nullable=False, unique=True),
            sa.Column("file_path", sa.Text(), nullable=False),
            sa.Column("file_size_bytes", sa.BigInteger(), nullable=False),
            sa.Column("width", sa.Integer(), nullable=False),
            sa.Column("height", sa.Integer(), nullable=False),
            sa.Column("band_count", sa.Integer(), nullable=False),
            sa.Column("crs", sa.String(length=120), nullable=False),
            sa.Column("bounds_native", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
            sa.Column("resolution_x", sa.Float(), nullable=True),
            sa.Column("resolution_y", sa.Float(), nullable=True),
            sa.Column("resolution_unit", sa.String(length=24), nullable=False),
            sa.Column("dtype", sa.String(length=32), nullable=True),
            sa.Column("nodata_value", sa.Float(), nullable=True),
            sa.Column("is_cog", sa.Boolean(), nullable=False, server_default=sa.text("false")),
            sa.Column("resolution_meters_approx", sa.Float(), nullable=True),
            sa.Column("acquisition_date", sa.DateTime(timezone=True), nullable=True),
            sa.Column(
                "footprint",
                geoalchemy2.types.Geometry(
                    geometry_type="POLYGON",
                    srid=4326,
                    from_text="ST_GeomFromEWKT",
                    name="geometry",
                    spatial_index=False,
                ),
                nullable=True,
            ),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        )
        op.create_index("idx_images_footprint", "images", ["footprint"], unique=False, postgresql_using="gist")
    else:
        existing_cols = {col["name"] for col in inspector.get_columns("images")}
        op.alter_column(
            "images",
            "file_size_bytes",
            existing_type=sa.Integer(),
            type_=sa.BigInteger(),
            existing_nullable=False,
        )
        if "dtype" not in existing_cols:
            op.add_column("images", sa.Column("dtype", sa.String(length=32), nullable=True))
        if "nodata_value" not in existing_cols:
            op.add_column("images", sa.Column("nodata_value", sa.Float(), nullable=True))
        if "is_cog" not in existing_cols:
            op.add_column(
                "images",
                sa.Column("is_cog", sa.Boolean(), nullable=False, server_default=sa.text("false")),
            )
        if "resolution_meters_approx" not in existing_cols:
            op.add_column("images", sa.Column("resolution_meters_approx", sa.Float(), nullable=True))


def downgrade() -> None:
    op.drop_index("idx_images_footprint", table_name="images", if_exists=True)
    op.drop_table("images")
    op.drop_table("projects")
