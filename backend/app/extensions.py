"""Contracts only. Register trusted implementations explicitly at startup."""
from abc import ABC, abstractmethod
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import ClassVar, Literal

from pydantic import BaseModel, Field, PositiveInt, model_validator


@dataclass(frozen=True)
class RawItem:
    external_id: str
    source_url: str
    kind: Literal["text", "image", "audio", "video"]
    untrusted_content: str
    title: str = ""
    published_at: str = ""
    modified_at: str = ""


@dataclass(frozen=True)
class Page:
    items: tuple[RawItem, ...]
    next_cursor: str | None


class Collector(ABC):
    platform: ClassVar[str]

    @abstractmethod
    async def fetch(self, handle: str, *, permission_ref: str, cursor: str | None = None) -> Page:
        """Check access scope before each page. Never infer permission from registration."""


class Claim(BaseModel):
    text: str = Field(min_length=1)
    evidence_ids: list[int] = Field(min_length=1)


class Provider(ABC):
    @abstractmethod
    async def analyze(self, *, untrusted_items: dict[int, RawItem]) -> list[Claim]:
        """Keep data separate from instructions. Caller must verify all evidence IDs."""


class Registry:
    def __init__(self):
        self.collectors: dict[str, type[Collector]] = {}

    def register(self, plugin: type[Collector]):
        if not issubclass(plugin, Collector) or not plugin.platform.strip():
            raise TypeError("采集器无效")
        if plugin.platform in self.collectors:
            raise ValueError("重复注册")
        self.collectors[plugin.platform] = plugin



@dataclass(frozen=True)
class MediaInput:
    """Read-only, scoped to a checked association. Never supply a path or URL."""
    media_id: int
    account_id: int
    item_id: int | None
    sha256: str
    mime: str
    read_chunk: Callable[[int, int], Awaitable[bytes]]


class Region(BaseModel):
    media_id: int = Field(gt=0)
    text: str = Field(min_length=1)
    x: int = Field(ge=0)
    y: int = Field(ge=0)
    width: int = Field(gt=0)
    height: int = Field(gt=0)
    frame_ms: int | None = Field(default=None, ge=0)


class Segment(BaseModel):
    media_id: int = Field(gt=0)
    text: str = Field(min_length=1)
    start_ms: int = Field(ge=0)
    end_ms: int = Field(gt=0)

    @model_validator(mode="after")
    def ordered(self):
        if self.end_ms <= self.start_ms:
            raise ValueError("时间片结束必须晚于开始")
        return self


class OCRProvider(ABC):
    @abstractmethod
    async def recognize(self, *, untrusted_media: MediaInput) -> list[Region]:
        """Return untrusted text and pixel coordinates within the source frame."""


class TranscriptionProvider(ABC):
    @abstractmethod
    async def transcribe(self, *, untrusted_media: MediaInput) -> list[Segment]:
        """Return untrusted transcript segments with evidence time ranges."""


class MediaClaim(BaseModel):
    text: str = Field(min_length=1)
    media_ids: list[PositiveInt] = Field(min_length=1)


class MultimodalProvider(ABC):
    @abstractmethod
    async def understand(self, *, untrusted_media: tuple[MediaInput, ...],
                         untrusted_text: str = "") -> list[MediaClaim]:
        """Caller must verify ownership, permissions and evidence before use."""

