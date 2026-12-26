"""Request-local media prefetch for batches of current publications."""
from collections import defaultdict

from sqlalchemy import func, select
from sqlalchemy.orm import Bundle

from ..models import Account, Analysis, EvidenceRow, Media, MediaBlob, Output, RawItem, Work
from ..permissions import expired


def prefetch(db, keys):
    grouped = defaultdict(list)
    if not keys:
        return grouped
    # Only the latest eligible run per medium and kind contributes to the fingerprint.
    stmt = (select(Media, MediaBlob, Work, Analysis)
            .select_from(Media)
            .join(RawItem, RawItem.id == Media.item_id)
            .join(Account, Account.id == RawItem.account_id)
            .join(MediaBlob, Media.blob_id == MediaBlob.id)
            .join(Work, Work.media_id == Media.id)
            .join(Analysis, Analysis.job_id == Work.id)
            .where(Media.item_id.in_(keys), Media.account_id == Account.id, Work.state == "done",
                   Analysis.subject_id == Account.subject_id, Analysis.account_id == Account.id,
                   Analysis.source_sha == MediaBlob.sha256).order_by(Work.id.desc()))
    seen = set()
    evidence = {}
    for media, blob, job, run in db.execute(stmt):
        pair = media.id, job.kind
        if pair in seen or expired(media.expires_at):
            continue
        seen.add(pair)
        rows = evidence[job.id] = []
        grouped[media.item_id].append((media, blob, job, run, rows))

    jobs = list(evidence)
    for start in range(0,len(jobs),400):
        ids = jobs[start:start+400]
        ranked = select(EvidenceRow.id, func.row_number().over(
            partition_by=EvidenceRow.job_id, order_by=EvidenceRow.id).label("rn")
        ).where(EvidenceRow.job_id.in_(ids)).subquery()
        # Read only evidence and locator columns. Neither binary output nor ORM identity
        # tracking is needed to compare the source identifiers in snapshot().
        evidence_columns = Bundle("ev", EvidenceRow.id, EvidenceRow.job_id, EvidenceRow.output_id,
                                  EvidenceRow.text, EvidenceRow.input_sha, EvidenceRow.locator)
        output_columns = Bundle("out", Output.id, Output.media_id, Output.sha256, Output.kind)
        stmt = (select(evidence_columns, output_columns).join(ranked, ranked.c.id == EvidenceRow.id)
                .outerjoin(Output, Output.id == EvidenceRow.output_id)
                .where(ranked.c.rn <= 25).order_by(EvidenceRow.id))
        for ev, out in db.execute(stmt):
            evidence[ev.job_id].append((ev, out))
    return grouped
