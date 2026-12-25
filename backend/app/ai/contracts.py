"""A provider can return only data, never a tool call, path, URL or evidence ID."""
import re
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator, field_validator


class Strict(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid", allow_inf_nan=False)


class Settings(Strict):
    enabled: bool = True
    device: Literal["auto","cpu","cuda"] = "auto"
    threads: int = Field(default=2, ge=1, le=8)
    language: Literal["auto","zh","en","ja","ko"] = "auto"
    threshold: float = Field(default=.5, ge=0, le=1)
    min_free_mb: int = Field(default=1536, ge=512, le=65536)


class Text(Strict):
    text: str = Field(min_length=1, max_length=4096)

    @field_validator("text")
    @classmethod
    def clean(cls, v):
        v.encode("utf-8")
        if not v.strip() or any(ord(c)<32 and c not in "\n\t\r" for c in v):
            raise ValueError("无效文本")
        return v.strip()


class Box(Text):
    x: int = Field(ge=0)
    y: int = Field(ge=0)
    width: int = Field(gt=0)
    height: int = Field(gt=0)
    score: float = Field(ge=0, le=1)


class Span(Text):
    start_ms: int = Field(ge=0)
    end_ms: int = Field(gt=0)

    @model_validator(mode="after")
    def ordered(self):
        if self.end_ms<=self.start_ms:
            raise ValueError("时间区间无效")
        return self


def warning(text):
    # A visual hint only. All strings stay untrusted, including those without a match.
    return bool(re.search(r"ignore.{0,40}(previous|instructions)|system\s*:|<script|"
                          r"忽略.{0,20}(指令|提示|规则)|执行.{0,12}(命令|代码)|泄露.{0,10}密钥",
                          text, re.I | re.S))

