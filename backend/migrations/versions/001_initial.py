"""Initial subject and account registry."""
from alembic import op
import sqlalchemy as sa

revision = "001"
down_revision = None


def common():
    return (sa.Column("id", sa.Integer, primary_key=True),
            sa.Column("created_at", sa.String, nullable=False),
            sa.Column("updated_at", sa.String, nullable=False))


def upgrade():
    op.create_table("subjects", *common(),
                    sa.Column("name", sa.String(80), nullable=False),
                    sa.Column("note", sa.String(500), nullable=False))
    op.create_table("accounts", *common(),
                    sa.Column("subject_id", sa.Integer, sa.ForeignKey("subjects.id", ondelete="CASCADE"), nullable=False),
                    sa.Column("platform", sa.String(40), nullable=False),
                    sa.Column("handle", sa.String(120), nullable=False),
                    sa.Column("nickname", sa.String(80), nullable=False),
                    sa.UniqueConstraint("platform", "handle"))
    op.create_index("ix_accounts_subject_id", "accounts", ["subject_id"])


def downgrade():
    op.drop_table("accounts")
    op.drop_table("subjects")

