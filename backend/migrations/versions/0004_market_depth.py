"""Sample sequence-validated known-region order book depth."""
import sqlalchemy as sa
from alembic import op

revision = "0004_market_depth"
down_revision = "0003_market_microstructure"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "market_depth_samples",
        sa.Column("source", sa.String(32), primary_key=True),
        sa.Column("symbol", sa.String(20), primary_key=True),
        sa.Column("update_id", sa.BigInteger(), primary_key=True),
        sa.Column("event_ms", sa.BigInteger(), nullable=False),
        sa.Column("received_ms", sa.BigInteger(), nullable=False),
        sa.Column("sampled_ms", sa.BigInteger(), nullable=False),
        sa.Column("bids", sa.JSON(), nullable=False),
        sa.Column("asks", sa.JSON(), nullable=False),
        sa.Column("known_bid_levels", sa.Integer(), nullable=False),
        sa.Column("known_ask_levels", sa.Integer(), nullable=False),
        sa.Column("snapshot_limit_per_side", sa.Integer(), nullable=False),
        sa.Column("display_levels_per_side", sa.Integer(), nullable=False),
    )
    op.create_index("ix_market_depth_source_time", "market_depth_samples", ["source", "event_ms"])


def downgrade() -> None:
    op.drop_index("ix_market_depth_source_time", table_name="market_depth_samples")
    op.drop_table("market_depth_samples")
