FROM python:3.13-alpine

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1

WORKDIR /app
COPY sync.py .

RUN adduser -D -u 10001 app
USER 10001

ENTRYPOINT ["python", "/app/sync.py"]
