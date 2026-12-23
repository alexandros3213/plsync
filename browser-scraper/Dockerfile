# Headless-Chromium sidecar that reads full Spotify playlists (>100 tracks).
# Multi-arch (arm64 on the Pi). Version must match the pip package below.
FROM mcr.microsoft.com/playwright/python:v1.49.1-noble
ENV PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1 PIP_DISABLE_PIP_VERSION_CHECK=1
WORKDIR /srv
RUN pip install --break-system-packages playwright==1.49.1 fastapi==0.115.6 uvicorn==0.32.1
COPY app.py .
# Runs as the image's default root user: Chromium needs no extra privileges
# here (it uses --no-sandbox) and the container has no published ports,
# no volumes and sits on the internal compose network only.
EXPOSE 8090
CMD ["uvicorn", "app:app", "--host", "0.0.0.0", "--port", "8090"]
