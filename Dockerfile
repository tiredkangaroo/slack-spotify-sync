FROM python:3.13-alpine

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1

WORKDIR /app
COPY sync.py .

# Run as an unprivileged user; mount a volume at /data and set
# STATE_FILE=/data/state.json to keep a rotated Spotify refresh token.
RUN adduser -D -u 10001 app && mkdir /data && chown app /data
USER 10001

ENTRYPOINT ["python", "/app/sync.py"]
