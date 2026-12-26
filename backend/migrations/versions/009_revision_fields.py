"""Remember only explicitly mapped source field names for authorized offline imports."""
from alembic import op
import sqlalchemy as sa

revision = "009"
down_revision = "008"


def upgrade():
    op.add_column("raw_revisions", sa.Column("field_map", sa.JSON(), nullable=True))


def downgrade():
    op.drop_column("raw_revisions", "field_map")
