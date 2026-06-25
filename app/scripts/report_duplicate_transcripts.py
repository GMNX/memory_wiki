from __future__ import annotations

import argparse
import json

from app.core.config import Settings, get_settings
from app.core.database import build_session_factory
from app.services.transcript_service import TranscriptService


def main() -> None:
    parser = argparse.ArgumentParser(description="Report duplicate processed transcripts by content hash.")
    parser.add_argument("--database-url", dest="database_url", default=None)
    args = parser.parse_args()

    settings = get_settings()
    if args.database_url:
        settings = Settings(
            DATABASE_URL=args.database_url,
            REDIS_URL=settings.redis_url,
            MINIO_ENDPOINT=settings.minio_endpoint,
            MINIO_ACCESS_KEY=settings.minio_access_key,
            MINIO_SECRET_KEY=settings.minio_secret_key,
            MINIO_BUCKET=settings.minio_bucket,
            OPENAI_API_KEY=settings.openai_api_key,
            OPENAI_MODEL=settings.openai_model,
        )
    _, session_factory = build_session_factory(settings)
    session = session_factory()
    try:
        report = TranscriptService(session).report_duplicate_processed_hashes()
        print(json.dumps({"duplicate_processed_hashes": report}, indent=2))
    finally:
        session.close()


if __name__ == "__main__":
    main()
