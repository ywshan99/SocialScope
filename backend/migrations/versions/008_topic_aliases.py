"""Subject-scoped, evidence-backed topic mappings."""
import sqlalchemy as sa
from alembic import op

revision = "008"
down_revision = "007"


def upgrade():
    op.create_table("topic_aliases",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("created_at", sa.String, nullable=False),
        sa.Column("subject_id", sa.Integer, sa.ForeignKey("subjects.id", ondelete="CASCADE"), nullable=False),
        sa.Column("source_job", sa.Integer, sa.ForeignKey("semantic_index.job_id", ondelete="CASCADE"), nullable=False, unique=True),
        sa.Column("target_job", sa.Integer, sa.ForeignKey("semantic_index.job_id", ondelete="CASCADE"), nullable=False),
        sqlite_autoincrement=True)
    for key in ("subject_id","target_job"):
        op.create_index("ix_topic_aliases_"+key, "topic_aliases", [key])
    op.execute("""CREATE TRIGGER alias_review AFTER UPDATE OF review, claims ON semantic_index
WHEN NEW.review != 'approved' OR NEW.claims IS NOT OLD.claims
BEGIN DELETE FROM topic_aliases WHERE source_job=OLD.job_id OR target_job=OLD.job_id; END""")


def downgrade():
    op.execute("DROP TRIGGER alias_review")
    op.drop_table("topic_aliases")
