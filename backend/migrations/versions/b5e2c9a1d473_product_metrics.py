"""product metrics: activity days, app events, search tallies

Revision ID: b5e2c9a1d473
Revises: a91c4e7d2f58
"""
from alembic import op
import sqlalchemy as sa

revision = "b5e2c9a1d473"
down_revision = "a91c4e7d2f58"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("users", sa.Column("first_report_on", sa.Date(), nullable=True))
    op.add_column("availability_reports", sa.Column("entry_method", sa.String(8), nullable=True))
    op.create_table(
        "user_activity_days",
        sa.Column("user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("day", sa.Date(), primary_key=True),
        sa.Column("reported", sa.Boolean(), nullable=False, server_default="0"),
    )
    op.create_index("ix_user_activity_days_day", "user_activity_days", ["day"])
    op.create_table(
        "app_events",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("day", sa.Date(), nullable=False),
        sa.Column("install_id", sa.String(36), nullable=False),
        sa.Column("name", sa.String(32), nullable=False),
        sa.Column("value", sa.String(32), nullable=False, server_default=""),
        sa.Column("platform", sa.String(8), nullable=False, server_default=""),
        sa.Column("app_version", sa.String(16), nullable=False, server_default=""),
    )
    op.create_index("ix_app_events_day", "app_events", ["day"])
    op.create_table(
        "search_stats_daily",
        sa.Column("day", sa.Date(), primary_key=True),
        sa.Column("area_code", sa.String(8), primary_key=True, server_default=""),
        sa.Column("medication_name", sa.String(120), primary_key=True, server_default=""),
        sa.Column("searches", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("zero_results", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("fresh_results", sa.Integer(), nullable=False, server_default="0"),
    )


def downgrade() -> None:
    op.drop_table("search_stats_daily")
    op.drop_table("app_events")
    op.drop_table("user_activity_days")
    op.drop_column("availability_reports", "entry_method")
    op.drop_column("users", "first_report_on")
