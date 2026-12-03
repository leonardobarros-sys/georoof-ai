"""Create detection_runs and roof_polygons tables with PostGIS GIST index

Revision ID: 0003_create_detection_tables
Revises: 0002_create_processing_jobs
Create Date: 2026-11-27 01:40:00

"""
from typing import Sequence, Union
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql
import geoalchemy2

revision: str = "0003_create_detection_tables"
down_revision: Union[str, None] = "0002_create_processing_jobs"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    existing_tables = set(inspector.get_table_names())

    if "detection_runs" not in existing_tables:
        op.create_table(
            "detection_runs",
            sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, nullable=False),
            sa.Column(
                "project_id",
                postgresql.UUID(as_uuid=True),
                sa.ForeignKey("projects.id", ondelete="CASCADE"),
                nullable=False,
            ),
            sa.Column(
                "image_id",
                postgresql.UUID(as_uuid=True),
                sa.ForeignKey("images.id", ondelete="CASCADE"),
                nullable=False,
            ),
            sa.Column(
                "job_id",
                postgresql.UUID(as_uuid=True),
                sa.ForeignKey("processing_jobs.id", ondelete="SET NULL"),
                nullable=True,
            ),
            sa.Column("model_name", sa.String(length=120), nullable=False),
            sa.Column("model_version", sa.String(length=80), nullable=False),
            sa.Column(
                "params",
                postgresql.JSONB(astext_type=sa.Text()),
                nullable=False,
                server_default=sa.text("'{}'::jsonb"),
            ),
            sa.Column("status", sa.String(length=24), nullable=False, server_default="queued"),
            sa.Column("total_roofs", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        )
        op.create_index("ix_detection_runs_project_id", "detection_runs", ["project_id"])
        op.create_index("ix_detection_runs_image_id", "detection_runs", ["image_id"])
        op.create_index("ix_detection_runs_job_id", "detection_runs", ["job_id"])
        op.create_index("ix_detection_runs_created_at", "detection_runs", ["created_at"])

    if "roof_polygons" not in existing_tables:
        op.create_table(
            "roof_polygons",
            sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, nullable=False),
            sa.Column(
                "run_id",
                postgresql.UUID(as_uuid=True),
                sa.ForeignKey("detection_runs.id", ondelete="CASCADE"),
                nullable=False,
            ),
            sa.Column(
                "project_id",
                postgresql.UUID(as_uuid=True),
                sa.ForeignKey("projects.id", ondelete="CASCADE"),
                nullable=False,
            ),
            sa.Column(
                "image_id",
                postgresql.UUID(as_uuid=True),
                sa.ForeignKey("images.id", ondelete="CASCADE"),
                nullable=False,
            ),
            sa.Column(
                "geometry",
                geoalchemy2.Geometry(geometry_type="POLYGON", srid=4326, spatial_index=False),
                nullable=False,
            ),
            sa.Column("confidence", sa.Float(), nullable=True),
            sa.Column("area_m2", sa.Float(), nullable=False),
            sa.Column("perimeter_m", sa.Float(), nullable=False),
            sa.Column("source", sa.String(length=16), nullable=False, server_default="ai"),
            sa.Column("review_status", sa.String(length=16), nullable=False, server_default="unreviewed"),
            sa.Column(
                "properties",
                postgresql.JSONB(astext_type=sa.Text()),
                nullable=False,
                server_default=sa.text("'{}'::jsonb"),
            ),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        )
        op.create_index("ix_roof_polygons_run_id", "roof_polygons", ["run_id"])
        op.create_index("ix_roof_polygons_project_id", "roof_polygons", ["project_id"])
        op.create_index("ix_roof_polygons_image_id", "roof_polygons", ["image_id"])
        op.create_index("ix_roof_polygons_review_status", "roof_polygons", ["review_status"])
        op.create_index("ix_roof_polygons_geometry_gist", "roof_polygons", ["geometry"], postgresql_using="gist")

    # Backfill resolution_meters_approx for legacy MVP 0.1.0 metric images
    op.execute(
        sa.text(
            "UPDATE images "
            "SET resolution_meters_approx = (ABS(resolution_x) + ABS(COALESCE(resolution_y, resolution_x))) / 2.0 "
            "WHERE resolution_meters_approx IS NULL "
            "AND resolution_x IS NOT NULL "
            "AND LOWER(resolution_unit) IN ('metros', 'metre', 'meter', 'm')"
        )
    )


def downgrade() -> None:
    op.drop_index("ix_roof_polygons_geometry_gist", table_name="roof_polygons", if_exists=True)
    op.drop_index("ix_roof_polygons_review_status", table_name="roof_polygons", if_exists=True)
    op.drop_index("ix_roof_polygons_image_id", table_name="roof_polygons", if_exists=True)
    op.drop_index("ix_roof_polygons_project_id", table_name="roof_polygons", if_exists=True)
    op.drop_index("ix_roof_polygons_run_id", table_name="roof_polygons", if_exists=True)
    op.drop_table("roof_polygons")

    op.drop_index("ix_detection_runs_created_at", table_name="detection_runs", if_exists=True)
    op.drop_index("ix_detection_runs_job_id", table_name="detection_runs", if_exists=True)
    op.drop_index("ix_detection_runs_image_id", table_name="detection_runs", if_exists=True)
    op.drop_index("ix_detection_runs_project_id", table_name="detection_runs", if_exists=True)
    op.drop_table("detection_runs")
