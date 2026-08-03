FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

WORKDIR /app
COPY pyproject.toml requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt
COPY plex_manager ./plex_manager

VOLUME ["/data"]
ENTRYPOINT ["python", "-m", "plex_manager"]
