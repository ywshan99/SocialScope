import pytest
from pydantic import ValidationError

from app.extensions import Claim, Collector, Registry
from app.schemas import AccountInput


def test_no_empty_evidence():
    with pytest.raises(ValidationError):
        Claim(text="test", evidence_ids=[])


def test_handle():
    with pytest.raises(ValidationError):
        AccountInput(subject_id=1, platform="test", handle="  ")


def test_registry():
    class TestCollector(Collector):
        platform = "test"

        async def fetch(self, handle, *, permission_ref, cursor=None):
            raise NotImplementedError

    registry = Registry()
    registry.register(TestCollector)
    assert registry.collectors["test"] is TestCollector
    with pytest.raises(ValueError):
        registry.register(TestCollector)



def test_media_contracts():
    from app.extensions import MediaClaim, Segment, Region
    with pytest.raises(ValidationError):
        Segment(media_id=1, text="test", start_ms=40, end_ms=20)
    with pytest.raises(ValidationError):
        Region(media_id=1, text="test", x=0, y=0, width=0, height=1)
    with pytest.raises(ValidationError):
        MediaClaim(text="test", media_ids=[])
