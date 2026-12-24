FROM python:3.13-alpine

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    ATALAYA_PORT=8099

WORKDIR /app
COPY requirements.txt .
# openssl makes the self-signed certificate for HTTPS and asks Let's Encrypt for the public one; tzdata gives the energy days their time zone;
# cups-filters and gutenprint-cups turn the songbook into what the house's Canon prints (songs/printer.py; CUPS itself never runs);
# iproute2 is the full `ip` (busybox's lacks -o), for the sweep of the home network (presence.py);
# ffmpeg joins the parts of an announcement into one file (audio.py).
RUN apk add --no-cache openssl tzdata iproute2 ffmpeg poppler-utils tesseract-ocr tesseract-ocr-data-eng \
        cups cups-filters ghostscript gutenprint gutenprint-libs gutenprint-cups \
    && /usr/lib/cups/driver/gutenprint.5.3 cat gutenprint.5.3://bjc-MG6100-series/expert > /app/canon.ppd \
    && grep -q "MG6100" /app/canon.ppd \
    && pip install --no-cache-dir --disable-pip-version-check -r requirements.txt

COPY install_pose.py ./
RUN python install_pose.py

COPY config.yaml ./
COPY atalaya_server ./atalaya_server
COPY web ./web
# The Windows PC's agent, served to the PC to install and update it (pc.py).
COPY pc_agent ./pc_agent
COPY mac_agent ./mac_agent

# Starts as root only to read /data/options.json, then drops to nobody (see __main__.py).
EXPOSE 8099 8443 8444 8098
CMD ["python", "-m", "atalaya_server"]
