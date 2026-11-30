FROM python:3.13-alpine

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    ATALAYA_PORT=8099

WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir --disable-pip-version-check -r requirements.txt

COPY config.yaml ./
COPY atalaya_server ./atalaya_server
COPY web ./web

# Starts as root only to read /data/options.json, then drops to nobody (see __main__.py).
EXPOSE 8099
CMD ["python", "-m", "atalaya_server"]
