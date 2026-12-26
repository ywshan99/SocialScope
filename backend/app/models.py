from datetime import datetime, timezone

from sqlalchemy import DDL, JSON, event, ForeignKey, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from .db import Base


def now():
    return datetime.now(timezone.utc).isoformat()


class Record:
    id: Mapped[int] = mapped_column(primary_key=True)
    created_at: Mapped[str] = mapped_column(default=now)
    updated_at: Mapped[str] = mapped_column(default=now, onupdate=now)


class Subject(Record, Base):
    __tablename__ = "subjects"
    name: Mapped[str] = mapped_column(String(80))
    note: Mapped[str] = mapped_column(String(500))


class Account(Record, Base):
    __tablename__ = "accounts"
    __table_args__ = (UniqueConstraint("platform", "handle"),)
    subject_id: Mapped[int] = mapped_column(ForeignKey("subjects.id", ondelete="CASCADE"), index=True)
    platform: Mapped[str] = mapped_column(String(40))
    handle: Mapped[str] = mapped_column(String(120))
    nickname: Mapped[str] = mapped_column(String(80))



class RawItem(Record, Base):
    __tablename__ = "raw_items"
    __table_args__ = (UniqueConstraint("account_id", "external_id"), {"sqlite_autoincrement": True})
    account_id: Mapped[int] = mapped_column(ForeignKey("accounts.id", ondelete="CASCADE"))
    external_id: Mapped[str]
    expires_at: Mapped[str | None]
    version: Mapped[int]


class Revision(Base):
    __tablename__ = "raw_revisions"
    item_id: Mapped[int] = mapped_column(ForeignKey("raw_items.id", ondelete="CASCADE"), primary_key=True)
    version: Mapped[int] = mapped_column(primary_key=True)
    text: Mapped[str]
    title: Mapped[str]
    source_url: Mapped[str]
    published_at: Mapped[str]
    modified_at: Mapped[str]
    imported_at: Mapped[str] = mapped_column(default=now)
    filename: Mapped[str]
    file_sha256: Mapped[str]
    position: Mapped[int]
    authorization: Mapped[str]
    platform: Mapped[str]
    handle: Mapped[str]
    owner_name: Mapped[str]
    owner_id: Mapped[int]
    field_map: Mapped[dict[str,str] | None] = mapped_column(JSON(none_as_null=True))



class MediaBlob(Base):
    __tablename__ = "media_blobs"
    id: Mapped[int] = mapped_column(primary_key=True)
    sha256: Mapped[str] = mapped_column(unique=True)
    size: Mapped[int]
    mime: Mapped[str]
    data: Mapped[bytes] = mapped_column(deferred=True)


class Media(Record, Base):
    __tablename__ = "media"
    __table_args__ = ({"sqlite_autoincrement": True},)
    account_id: Mapped[int] = mapped_column(ForeignKey("accounts.id", ondelete="CASCADE"), index=True)
    item_id: Mapped[int | None] = mapped_column(ForeignKey("raw_items.id", ondelete="CASCADE"), index=True)
    blob_id: Mapped[int] = mapped_column(ForeignKey("media_blobs.id"), index=True)
    filename: Mapped[str]
    authorization: Mapped[str]
    expires_at: Mapped[str | None]
    origin_platform: Mapped[str]
    origin_handle: Mapped[str]


class MediaTask(Record, Base):
    __tablename__ = "media_tasks"
    account_id: Mapped[int] = mapped_column(ForeignKey("accounts.id", ondelete="CASCADE"))
    item_id: Mapped[int | None] = mapped_column(ForeignKey("raw_items.id", ondelete="CASCADE"))
    media_id: Mapped[int | None] = mapped_column(ForeignKey("media.id", ondelete="CASCADE"))
    filename: Mapped[str]
    status: Mapped[str]
    message: Mapped[str]


event.listen(Media.__table__, "after_create", DDL("""CREATE TRIGGER release_media AFTER DELETE ON media
BEGIN
    DELETE FROM media_blobs WHERE id = OLD.blob_id
    AND NOT EXISTS (SELECT 1 FROM media WHERE blob_id = OLD.blob_id);
END"""))



class Work(Record, Base):
    __tablename__ = "work_queue"
    __table_args__ = {"sqlite_autoincrement": True}
    media_id: Mapped[int | None] = mapped_column(ForeignKey("media.id", ondelete="CASCADE"), index=True)
    kind: Mapped[str]
    state: Mapped[str] = mapped_column(index=True)
    attempt: Mapped[int] = mapped_column(default=0)
    progress: Mapped[int] = mapped_column(default=0)
    message: Mapped[str] = mapped_column(default="")


class Output(Base):
    __tablename__ = "media_outputs"
    __table_args__ = (UniqueConstraint("media_id", "kind", "ordinal"), {"sqlite_autoincrement": True})
    id: Mapped[int] = mapped_column(primary_key=True)
    media_id: Mapped[int] = mapped_column(ForeignKey("media.id", ondelete="CASCADE"))
    kind: Mapped[str]
    ordinal: Mapped[int] = mapped_column(default=0)
    timestamp_ms: Mapped[int | None]
    mime: Mapped[str]
    size: Mapped[int]
    sha256: Mapped[str]
    data: Mapped[bytes] = mapped_column(deferred=True)


class ModelSetting(Base):
    __tablename__ = "model_settings"
    kind: Mapped[str] = mapped_column(primary_key=True)
    config: Mapped[str]


class Analysis(Base):
    __tablename__ = "analyses"
    job_id: Mapped[int] = mapped_column(ForeignKey("work_queue.id", ondelete="CASCADE"), primary_key=True)
    account_id: Mapped[int]
    subject_id: Mapped[int]
    model: Mapped[str]
    version: Mapped[str]
    config: Mapped[str]
    source_sha: Mapped[str]
    device: Mapped[str | None]
    completed_at: Mapped[str | None]


class EvidenceRow(Base):
    __tablename__ = "analysis_evidence"
    __table_args__ = {"sqlite_autoincrement": True}
    id: Mapped[int] = mapped_column(primary_key=True)
    job_id: Mapped[int] = mapped_column(ForeignKey("analyses.job_id", ondelete="CASCADE"), index=True)
    output_id: Mapped[int | None] = mapped_column(ForeignKey("media_outputs.id", ondelete="CASCADE"), index=True)
    input_sha: Mapped[str]
    text: Mapped[str]
    locator: Mapped[str]
    warning: Mapped[bool]


class Citation(Record, Base):
    __tablename__ = "citations"
    __table_args__ = {"sqlite_autoincrement": True}
    evidence_id: Mapped[int] = mapped_column(ForeignKey("analysis_evidence.id", ondelete="CASCADE"), unique=True)
    note: Mapped[str]


class Semantic(Base):
    __tablename__ = "semantic_index"
    item_id: Mapped[int] = mapped_column(ForeignKey("raw_items.id", ondelete="CASCADE"), primary_key=True)
    job_id: Mapped[int] = mapped_column(ForeignKey("work_queue.id", ondelete="CASCADE"), unique=True)
    fingerprint: Mapped[str]
    expires_at: Mapped[str | None]
    models: Mapped[str]
    config: Mapped[str]
    device: Mapped[str | None]
    vector: Mapped[bytes | None]
    claims: Mapped[str | None]
    review: Mapped[str] = mapped_column(default="pending")
    reviewed_at: Mapped[str | None]


TRIGGERS = (
    """CREATE TRIGGER semantic_completion AFTER UPDATE OF state ON work_queue
WHEN NEW.state='done' AND OLD.state!='done' AND NEW.kind IN ('ocr','transcription')
BEGIN DELETE FROM semantic_index WHERE item_id=(SELECT item_id FROM media WHERE id=NEW.media_id); END""",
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

for trigger in TRIGGERS:
    event.listen(Base.metadata, "after_create", DDL(trigger.replace("CREATE TRIGGER", "CREATE TRIGGER IF NOT EXISTS")))


class ChunkIndex(Base):
    __tablename__ = "semantic_chunks"
    job_id: Mapped[int] = mapped_column(ForeignKey("semantic_index.job_id", ondelete="CASCADE"), primary_key=True)
    body_hash: Mapped[str]
    vectors: Mapped[bytes] = mapped_column(deferred=True)


class ReviewEvent(Base):
    __tablename__ = "semantic_reviews"
    __table_args__ = {"sqlite_autoincrement": True}
    id: Mapped[int] = mapped_column(primary_key=True)
    job_id: Mapped[int] = mapped_column(ForeignKey("semantic_index.job_id", ondelete="CASCADE"), index=True)
    created_at: Mapped[str] = mapped_column(default=now)
    claim_index: Mapped[int | None]
    previous: Mapped[str]
    replacement: Mapped[str]
    old_status: Mapped[str]
    new_status: Mapped[str]


class TopicAlias(Base):
    __tablename__ = "topic_aliases"
    __table_args__ = {"sqlite_autoincrement": True}
    id: Mapped[int] = mapped_column(primary_key=True)
    created_at: Mapped[str] = mapped_column(default=now)
    subject_id: Mapped[int] = mapped_column(ForeignKey("subjects.id", ondelete="CASCADE"), index=True)
    source_job: Mapped[int] = mapped_column(ForeignKey("semantic_index.job_id", ondelete="CASCADE"), unique=True)
    target_job: Mapped[int] = mapped_column(ForeignKey("semantic_index.job_id", ondelete="CASCADE"), index=True)


event.listen(TopicAlias.__table__, "after_create", DDL("""CREATE TRIGGER alias_review AFTER UPDATE OF review, claims ON semantic_index
WHEN NEW.review != 'approved' OR NEW.claims IS NOT OLD.claims
BEGIN DELETE FROM topic_aliases WHERE source_job=OLD.job_id OR target_job=OLD.job_id; END"""))
