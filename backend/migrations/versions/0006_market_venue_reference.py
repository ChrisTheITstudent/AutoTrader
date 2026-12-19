"""Separate venue-specific redundant price observations."""

import sqlalchemy as sa
from alembic import op

revision = "0006_market_venue_reference"
down_revision = "0005_market_aud_reference"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "market_venue_references",
        sa.Column("source", sa.String(32), primary_key=True),
        sa.Column("symbol", sa.String(20), primary_key=True),
        sa.Column("trade_id", sa.BigInteger(), primary_key=True),
        sa.Column("venue_symbol", sa.String(20), nullable=False),
        sa.Column("base_asset", sa.String(12), nullable=False),
        sa.Column("quote_asset", sa.String(12), nullable=False),
        sa.Column("kind", sa.String(20), nullable=False),
        sa.Column("trade_ms", sa.BigInteger(), nullable=False),
        sa.Column("received_ms", sa.BigInteger(), nullable=False),
        sa.Column("price", sa.String(43), nullable=False),
    )
    op.create_index(
        "ix_market_venue_reference_time",
        "market_venue_references",
        ["source", "symbol", "trade_ms"],
    )


def downgrade() -> None:
    op.drop_index("ix_market_venue_reference_time", table_name="market_venue_references")
    op.drop_table("market_venue_references")
