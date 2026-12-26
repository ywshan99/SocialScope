"""Content-level local semantic jobs, index and evidence invalidation."""
import sqlalchemy as sa
from alembic import op

revision = "006"
down_revision = "005"

TRIGGERS = (
    """CREATE TRIGGER semantic_item AFTER UPDATE OF version, expires_at, account_id ON raw_items
BEGIN DELETE FROM semantic_index WHERE item_id = OLD.id; END""",
    """CREATE TRIGGER semantic_owner AFTER UPDATE OF subject_id, platform, handle ON accounts
BEGIN DELETE FROM semantic_index WHERE item_id IN (SELECT id FROM raw_items WHERE account_id=OLD.id); END""",
    """CREATE TRIGGER semantic_media BEFORE DELETE ON media
BEGIN DELETE FROM semantic_index WHERE item_id = OLD.item_id; END""",
    """CREATE TRIGGER semantic_grant AFTER UPDATE OF expires_at, item_id ON media
BEGIN DELETE FROM semantic_index WHERE item_id = OLD.item_id; END""",
    """CREATE TRIGGER semantic_run BEFORE DELETE ON work_queue WHEN OLD.kind IN ('ocr','transcription')
BEGIN DELETE FROM semantic_index WHERE item_id = (SELECT item_id FROM media WHERE id=OLD.media_id); END""",
    """CREATE TRIGGER semantic_evidence AFTER INSERT ON analysis_evidence
BEGIN DELETE FROM semantic_index WHERE item_id = (SELECT item_id FROM media JOIN work_queue ON media.id=work_queue.media_id WHERE work_queue.id=NEW.job_id); END""",
    """CREATE TRIGGER semantic_cleanup AFTER DELETE ON semantic_index
BEGIN DELETE FROM work_queue WHERE id=OLD.job_id AND kind='semantic'; END""",
)


def upgrade():
    op.create_table("semantic_index",
        sa.Column("item_id", sa.Integer, sa.ForeignKey("raw_items.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("job_id", sa.Integer, sa.ForeignKey("work_queue.id", ondelete="CASCADE"), unique=True, nullable=False),
        *(sa.Column(key, sa.String, nullable=False) for key in ("fingerprint", "models", "config", "review")),
        *(sa.Column(key, sa.String) for key in ("expires_at", "device", "claims", "reviewed_at")),
        sa.Column("vector", sa.LargeBinary))
    for trigger in TRIGGERS:
        op.execute(trigger)


def downgrade():
    for trigger in TRIGGERS:
        op.execute("DROP TRIGGER " + trigger.split()[2])
    op.drop_table("semantic_index")
    op.execute("DELETE FROM work_queue WHERE kind='semantic'")

