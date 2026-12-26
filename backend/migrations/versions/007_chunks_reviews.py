"""Packed document windows and review history."""
import sqlalchemy as sa
from alembic import op

revision = "007"
down_revision = "006"


def job():
    return sa.Column("job_id", sa.Integer, sa.ForeignKey("semantic_index.job_id", ondelete="CASCADE"),
                     nullable=False)


def upgrade():
    op.execute("""CREATE TRIGGER semantic_completion AFTER UPDATE OF state ON work_queue
WHEN NEW.state='done' AND OLD.state!='done' AND NEW.kind IN ('ocr','transcription')
BEGIN DELETE FROM semantic_index WHERE item_id=(SELECT item_id FROM media WHERE id=NEW.media_id); END""")
    op.create_table("semantic_chunks", job(), sa.PrimaryKeyConstraint("job_id"),
                    sa.Column("body_hash", sa.String, nullable=False),
                    sa.Column("vectors", sa.LargeBinary, nullable=False))
    op.create_table("semantic_reviews",
                    sa.Column("id", sa.Integer, primary_key=True), job(),
                    sa.Column("claim_index", sa.Integer),
                    *(sa.Column(k, sa.String, nullable=False) for k in
                      ("created_at","previous","replacement","old_status","new_status")),
                    sqlite_autoincrement=True)
    op.create_index("ix_semantic_reviews_job_id","semantic_reviews",["job_id"])


def downgrade():
    op.execute('DROP TRIGGER semantic_completion')
    op.drop_table("semantic_reviews")
    op.drop_table("semantic_chunks")

