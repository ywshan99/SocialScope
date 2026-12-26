from collections import Counter
from datetime import date, timedelta
import re

from fastapi import HTTPException


def baseline(scope):
    if not scope.compare and not scope.baseline_start:
        return "", ""
    try:
        start, end = map(date.fromisoformat, (scope.start, scope.end))
        duration = end-start
        first = date.fromisoformat(scope.baseline_start) if scope.baseline_start else start-duration-timedelta(days=1)
        last = first+duration
        if not scope.compare or last >= start:
            raise ValueError
        return first.isoformat(), last.isoformat()
    except (ValueError, OverflowError):
        raise HTTPException(422, "请选择完整的本期日期，等长基期必须在本期之前") from None


def features(body, title):
    return dict(titled=bool(title.strip()), exclamation=bool(re.search("[!！]", body)),
                multiline=sum(bool(line.strip()) for line in body.splitlines()) > 1,
                hashtag=bool(re.search(r"(?<!\w)[#＃]\w", body)))


def changes(previous, report):
    before, after = previous["records"], report["records"]
    n, m = len(before), len(after)

    def distribution(field):
        left, right = [Counter(r[field] for r in rows if r[field]) for rows in (before,after)]
        names = sorted(left.keys() | right.keys(), key=lambda k:(-abs(right[k]-left[k]),-right[k],k))
        return [dict(name=k, before=left[k], after=right[k], delta=right[k]-left[k],
                     points=round(100*(right[k]/m-left[k]/n),2) if n and m else None)
                for k in names]

    return dict(delta=m-n, percent=round(100*(m-n)/n,2) if n else None,
                topics=distribution("topic"), platforms=distribution("platform"))
