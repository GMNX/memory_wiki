from __future__ import annotations

import asyncio
import json

from fastapi import APIRouter, Depends
from fastapi.responses import StreamingResponse

from app.api.deps import get_container
from app.api.schemas.memory import MemoryCatResponse, MemoryListResponse
from app.clients.storage import compile_grep_query
from app.core.container import Container

router = APIRouter(tags=["memory"])


@router.get("/memory/ls", response_model=MemoryListResponse)
def list_memory(path: str = "", container: Container = Depends(get_container)) -> MemoryListResponse:
    return MemoryListResponse(entries=container.storage.list_tree(path))


@router.get("/memory/cat", response_model=MemoryCatResponse)
def cat_memory(path: str, container: Container = Depends(get_container)) -> MemoryCatResponse:
    content, info = container.storage.read_text(path)
    return MemoryCatResponse(
        path=info.path,
        content=content,
        metadata=info.metadata,
        size=info.size,
        last_modified=info.last_modified,
    )


@router.get("/memory/grep")
async def grep_memory(q: str, path: str = "", container: Container = Depends(get_container)) -> StreamingResponse:
    regex = compile_grep_query(q)

    async def event_stream():
        async for match in container.storage.stream_grep(
            path=path,
            regex=regex,
            max_concurrency=container.settings.grep_max_concurrency,
        ):
            yield json.dumps(match) + "\n"
            await asyncio.sleep(0)

    return StreamingResponse(event_stream(), media_type="application/x-ndjson")
