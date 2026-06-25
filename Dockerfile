FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

WORKDIR /app

RUN apt-get update && apt-get install -y --no-install-recommends build-essential curl && rm -rf /var/lib/apt/lists/*

ENV PIP_INDEX_URL=https://pypi.org/simple
ENV PIP_DEFAULT_TIMEOUT=120

COPY pyproject.toml /app/pyproject.toml
RUN pip install --no-cache-dir --retries 10 --upgrade pip setuptools wheel && pip install --no-cache-dir --retries 10 .

COPY app /app/app
COPY README.md /app/README.md

CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
