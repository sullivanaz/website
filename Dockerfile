FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

RUN apt-get update \
    && apt-get install -y --no-install-recommends nginx \
    && rm -rf /var/lib/apt/lists/* \
    && groupadd --system --gid 10001 app \
    && useradd --system --uid 10001 --gid app --create-home --home-dir /home/app app

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir --only-binary=:all: -r requirements.txt

COPY site-src ./site-src
COPY tools ./tools
COPY README.md ./

RUN mkdir -p /data/dist /data/cache \
    && chown -R app:app /data

EXPOSE 8585

VOLUME ["/data"]

USER app:app

CMD ["python", "tools/run_gallery_service.py"]
