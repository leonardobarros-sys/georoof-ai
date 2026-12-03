"""Create aois (Areas of Interest) table with PostGIS GIST index

Revision ID: 0004_create_aois_table
Revises: 0003_create_detection_tables
Create Date: 2026-11-27 18:40:00

"""
from typing import Sequence, Union
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql
import geoalchemy2

revision: str = "0004_create_aois_table"
down_revision: Union[str, None] = "0003_create_detection_tables"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    existing_tables = set(inspector.get_table_names())

    if "aois" not in existing_tables:
        op.create_table(
            "aois",
            sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, nullable=False),
            sa.Column(
                "project_id",
                postgresql.UUID(as_uuid=True),
                sa.ForeignKey("projects.id", ondelete="CASCADE"),
                nullable=False,
            ),
            sa.Column("name", sa.String(length=160), nullable=False),
            sa.Column("description", sa.Text(), nullable=True),
            sa.Column("category", sa.String(length=48), nullable=False, server_default="custom"),
            sa.Column(
                "geometry",
                geoalchemy2.Geometry(geometry_type="MULTIPOLYGON", srid=4326, spatial_index=False),
                nullable=False,
            ),
            sa.Column("area_m2", sa.Float(), nullable=False),
            sa.Column("perimeter_m", sa.Float(), nullable=False),
            sa.Column("source", sa.String(length=24), nullable=False, server_default="draw"),
            sa.Column(
                "properties",
                postgresql.JSONB(astext_type=sa.Text()),
                nullable=False,
                server_default=sa.text("'{}'::jsonb"),
            ),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        )
        op.create_index("ix_aois_project_id", "aois", ["project_id"])
        op.create_index("ix_aois_created_at", "aois", ["created_at"])
        op.create_index("ix_aois_geometry_gist", "aois", ["geometry"], postgresql_using="gist")


def downgrade() -> None:
    op.drop_index("ix_aois_geometry_gist", table_name="aois", if_exists=True)
    op.drop_index("ix_aois_created_at", table_name="aois", if_exists=True)
    op.drop_index("ix_aois_project_id", table_name="aois", if_exists=True)
    op.drop_table("aois")
