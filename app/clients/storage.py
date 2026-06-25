from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
import io
import json
import re
from dataclasses import dataclass
from datetime import UTC, datetime

import boto3
from botocore.client import Config

from app.core.config import Settings
from app.core.errors import InvalidQueryError, NotFoundError


ACTIVE_NAMESPACE_KEY = "system/active-namespace.json"
NAMESPACE_HISTORY_PREFIX = "system/namespace-history/"
RESERVED_ROOT_PREFIXES = ("system/", "namespaces/")


@dataclass(slots=True)
class ObjectInfo:
    path: str
    size: int
    last_modified: str | None
    metadata: dict[str, str]


class MemoryStorage:
    def __init__(self, settings: Settings):
        self.settings = settings
        endpoint = settings.minio_endpoint
        if not endpoint.startswith("http"):
            endpoint = f"http://{endpoint}"
        self.client = boto3.client(
            "s3",
            endpoint_url=endpoint,
            aws_access_key_id=settings.minio_access_key,
            aws_secret_access_key=settings.minio_secret_key,
            config=Config(signature_version="s3v4"),
            region_name="us-east-1",
            use_ssl=settings.minio_secure,
        )
        self.bucket = settings.minio_bucket

    def ensure_bucket(self) -> None:
        buckets = {item["Name"] for item in self.client.list_buckets().get("Buckets", [])}
        if self.bucket not in buckets:
            self.client.create_bucket(Bucket=self.bucket)

    def readiness_check(self) -> None:
        self.client.head_bucket(Bucket=self.bucket)

    def get_active_namespace(self) -> str:
        try:
            payload, _ = self.read_text(ACTIVE_NAMESPACE_KEY, namespace="")
            data = json.loads(payload)
            return data.get("active_namespace", "")
        except NotFoundError:
            return ""

    def set_active_namespace(self, namespace: str) -> None:
        body = json.dumps({"active_namespace": namespace, "updated_at": datetime.now(UTC).isoformat()})
        self.write_text(ACTIVE_NAMESPACE_KEY, body, {"entity-type": "system", "canonical-name": "active-namespace", "content-version": "1"}, namespace="")

    def record_namespace_swap(self, *, job_id: str, previous_namespace: str, new_namespace: str) -> None:
        body = json.dumps(
            {
                "job_id": job_id,
                "previous_namespace": previous_namespace,
                "new_namespace": new_namespace,
                "updated_at": datetime.now(UTC).isoformat(),
            }
        )
        self.write_text(
            f"{NAMESPACE_HISTORY_PREFIX}{job_id}.json",
            body,
            {"entity-type": "system", "canonical-name": "namespace-history", "content-version": "1"},
            namespace="",
        )

    def list_tree(self, path: str, namespace: str | None = None) -> list[dict]:
        normalized = normalize_path(path)
        namespace_prefix = self._namespace_prefix(namespace)
        actual_prefix = f"{namespace_prefix}{normalized}"
        if actual_prefix and not actual_prefix.endswith("/"):
            actual_prefix = f"{actual_prefix}/"
        paginator = self.client.get_paginator("list_objects_v2")
        entries: dict[str, dict] = {}
        for page in paginator.paginate(Bucket=self.bucket, Prefix=actual_prefix, Delimiter="/"):
            for common in page.get("CommonPrefixes", []):
                logical_path = self._strip_namespace(common["Prefix"], namespace_prefix)
                if namespace_prefix == "" and logical_path.startswith(RESERVED_ROOT_PREFIXES):
                    continue
                child = logical_path[len(normalized) :].strip("/") if normalized else logical_path.strip("/")
                if child:
                    entries[logical_path] = {"path": logical_path, "type": "directory"}
            for obj in page.get("Contents", []):
                if obj["Key"] == actual_prefix:
                    continue
                logical_path = self._strip_namespace(obj["Key"], namespace_prefix)
                if namespace_prefix == "" and logical_path.startswith(RESERVED_ROOT_PREFIXES):
                    continue
                rel = logical_path[len(normalized) :] if normalized else logical_path
                rel = rel.lstrip("/")
                if "/" in rel:
                    continue
                entries[logical_path] = {
                    "path": logical_path,
                    "type": "file",
                    "size": obj["Size"],
                    "last_modified": obj["LastModified"].isoformat() if obj.get("LastModified") else None,
                }
        return sorted(entries.values(), key=lambda item: item["path"])

    def read_text(self, path: str, namespace: str | None = None) -> tuple[str, ObjectInfo]:
        normalized = normalize_path(path)
        actual_key = self._actual_key(normalized, namespace)
        try:
            response = self.client.get_object(Bucket=self.bucket, Key=actual_key)
        except self.client.exceptions.NoSuchKey as exc:
            raise NotFoundError(f"Memory file '{normalized}' not found") from exc
        body = response["Body"].read().decode("utf-8")
        info = ObjectInfo(
            path=normalized,
            size=response["ContentLength"],
            last_modified=response.get("LastModified").isoformat() if response.get("LastModified") else None,
            metadata=response.get("Metadata", {}),
        )
        return body, info

    def write_text(self, path: str, content: str, metadata: dict[str, str], namespace: str | None = None) -> None:
        normalized = normalize_path(path)
        actual_key = self._actual_key(normalized, namespace)
        self.client.put_object(
            Bucket=self.bucket,
            Key=actual_key,
            Body=io.BytesIO(content.encode("utf-8")),
            ContentType="text/plain; charset=utf-8",
            Metadata=metadata,
        )

    def delete_text(self, path: str, namespace: str | None = None) -> None:
        normalized = normalize_path(path)
        self.client.delete_object(Bucket=self.bucket, Key=self._actual_key(normalized, namespace))

    def path_exists(self, path: str, namespace: str | None = None) -> bool:
        normalized = normalize_path(path)
        try:
            self.client.head_object(Bucket=self.bucket, Key=self._actual_key(normalized, namespace))
            return True
        except Exception:
            return False

    def list_all_keys(self, *, namespace: str | None = None, prefix: str = "") -> list[str]:
        normalized = normalize_path(prefix)
        actual_prefix = self._actual_key(normalized, namespace) if normalized else self._namespace_prefix(namespace)
        paginator = self.client.get_paginator("list_objects_v2")
        keys: list[str] = []
        namespace_prefix = self._namespace_prefix(namespace)
        for page in paginator.paginate(Bucket=self.bucket, Prefix=actual_prefix):
            for obj in page.get("Contents", []):
                logical_path = self._strip_namespace(obj["Key"], namespace_prefix)
                if namespace_prefix == "" and logical_path.startswith(RESERVED_ROOT_PREFIXES):
                    continue
                keys.append(logical_path)
        return keys

    async def grep(self, *, path: str, query: str, max_concurrency: int, namespace: str | None = None) -> list[dict]:
        regex = compile_grep_query(query)
        return [item async for item in self.stream_grep(path=path, regex=regex, max_concurrency=max_concurrency, namespace=namespace)]

    async def stream_grep(
        self,
        *,
        path: str,
        regex: re.Pattern[str],
        max_concurrency: int,
        namespace: str | None = None,
    ) -> AsyncIterator[dict]:
        keys = self.list_all_keys(namespace=namespace, prefix=path)
        semaphore = asyncio.Semaphore(max_concurrency)

        async def inspect(key: str) -> list[dict]:
            async with semaphore:
                text, _ = await asyncio.to_thread(self.read_text, key, namespace)
                matches = []
                for line_no, line in enumerate(text.splitlines(), start=1):
                    if regex.search(line):
                        matches.append({"path": key, "line_number": line_no, "line": line})
                return matches

        tasks = [asyncio.create_task(inspect(key)) for key in keys]
        try:
            for task in asyncio.as_completed(tasks):
                matches = await task
                for match in matches:
                    yield match
        finally:
            for task in tasks:
                if not task.done():
                    task.cancel()

    def _namespace_prefix(self, namespace: str | None) -> str:
        resolved = self.get_active_namespace() if namespace is None else namespace
        normalized = normalize_path(resolved)
        return f"{normalized}/" if normalized else ""

    def _actual_key(self, path: str, namespace: str | None) -> str:
        prefix = self._namespace_prefix(namespace)
        return f"{prefix}{path}" if prefix else path

    @staticmethod
    def _strip_namespace(key: str, namespace_prefix: str) -> str:
        return key[len(namespace_prefix) :] if namespace_prefix and key.startswith(namespace_prefix) else key


def normalize_path(path: str) -> str:
    cleaned = path.strip().lstrip("/")
    parts = [part for part in cleaned.split("/") if part and part != "."]
    if any(part == ".." for part in parts):
        raise ValueError("Path traversal is not allowed")
    return "/".join(parts)


def compile_grep_query(query: str) -> re.Pattern[str]:
    try:
        return re.compile(query, re.IGNORECASE)
    except re.error as exc:
        raise InvalidQueryError(
            "Invalid grep query pattern",
            {"query": query, "error": str(exc)},
        ) from exc


def build_metadata(content_type: str, canonical_name: str, source_count: int) -> dict[str, str]:
    return {
        "entity-type": content_type,
        "canonical-name": canonical_name,
        "updated-at": datetime.now(UTC).isoformat(),
        "source-count": str(source_count),
        "content-version": "2",
    }
