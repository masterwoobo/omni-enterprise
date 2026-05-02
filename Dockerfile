# Omni Phase 1 — minimal API image.
# Phase 2 will split into api / worker / scheduler images.
FROM python:3.11-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1

# system deps
RUN apt-get update && apt-get install -y --no-install-recommends \
        build-essential \
        libpq-dev \
        curl \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

# install python deps first for layer caching
COPY pyproject.toml ./
RUN pip install --upgrade pip && pip install -e ".[dev]"

# copy source
COPY . .

EXPOSE 8000

# default entrypoint set by docker-compose; standalone:
CMD ["uvicorn", "omni.main:app", "--host", "0.0.0.0", "--port", "8000"]
