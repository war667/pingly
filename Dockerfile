FROM python:3.12-slim

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PIP_NO_CACHE_DIR=1

WORKDIR /app

COPY requirements.txt .
RUN pip install -r requirements.txt

COPY . .

ENV PINGLY_DB=/data/pingly.db \
    FLASK_HOST=0.0.0.0 \
    FLASK_PORT=5000

VOLUME ["/data"]
EXPOSE 5000

# Default command runs the web UI. docker-compose overrides for the worker.
CMD ["python", "app.py", "web"]
