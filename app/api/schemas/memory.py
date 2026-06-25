from __future__ import annotations

from pydantic import BaseModel, Field


class MemoryListEntry(BaseModel):
    path: str
    type: str
    size: int | None = None
    last_modified: str | None = None


class MemoryListResponse(BaseModel):
    entries: list[MemoryListEntry] = Field(default_factory=list)


class MemoryCatResponse(BaseModel):
    path: str
    content: str
    metadata: dict[str, str] = Field(default_factory=dict)
    size: int
    last_modified: str | None = None

