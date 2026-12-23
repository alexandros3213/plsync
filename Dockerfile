# Multi-arch base (linux/arm64 on the Pi 5, linux/amd64 elsewhere).
FROM python:3.12-slim-bookworm

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

WORKDIR /app

# flac: lossless WAV -> FLAC conversion (with --verify) and the fake-FLAC spectrum check.
# libchromaprint-tools: fpcalc, the audio fingerprint for AcoustID.
RUN apt-get update && apt-get install -y --no-install-recommends flac libchromaprint-tools ffmpeg \
    && rm -rf /var/lib/apt/lists/*

# All dependencies ship aarch64 wheels, so no compiler is needed.
COPY requirements.txt .
RUN pip install -r requirements.txt

COPY plsync ./plsync
# The plugin guide and the plugins that come with plsync (template, lyrics, CD mascot):
# the Plugins page offers the guide and the template as downloads.
COPY docs/plugins.md ./docs/plugins.md
COPY plugins ./plugins

# Default non-root user; docker-compose overrides it with PUID:PGID.
RUN useradd --uid 1000 --user-group --no-create-home plsync
USER 1000:1000

EXPOSE 8080
HEALTHCHECK --interval=30s --timeout=5s --start-period=20s --retries=3 \
    CMD python -c "import urllib.request,sys; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:8080/health', timeout=4).status == 200 else 1)"

CMD ["python", "-m", "plsync.main"]
