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

# The official clients of Claude and ChatGPT, unmodified, for the owner's own plans (atalaya_server/agents). Each
# download is checked: Anthropic's signing key against the sum its documentation gives, Codex against its release.
ARG CODEX_VERSION=0.180.0
RUN set -e; \
    wget -qO /etc/apk/keys/claude-code.rsa.pub https://downloads.claude.ai/keys/claude-code.rsa.pub; \
    echo "395759c1f7449ef4cdef305a42e820f3c766d6090d142634ebdb049f113168b6  /etc/apk/keys/claude-code.rsa.pub" | sha256sum -c -; \
    echo "https://downloads.claude.ai/claude-code/apk/stable" >> /etc/apk/repositories; \
    apk add --no-cache bash claude-code; \
    case "$(apk --print-arch)" in \
      x86_64) sum=f23628aea0d7a2f5c42e74dcd844cb3694fc950871a4eefcae456fb91889892d ;; \
      aarch64) sum=86a0ec0e3dbf19e3e8c202006d9d373f901bea4b4448725e0bdbb0f617fb9f76 ;; \
      *) echo "no Codex for this machine"; exit 0 ;; \
    esac; \
    wget -qO /tmp/codex.zst "https://github.com/openai/codex/releases/download/rust-v$CODEX_VERSION/codex-$(apk --print-arch)-unknown-linux-musl.zst"; \
    echo "$sum  /tmp/codex.zst" | sha256sum -c -; \
    apk add --no-cache --virtual .unpack zstd; \
    zstd -dq /tmp/codex.zst -o /usr/local/bin/codex; \
    chmod 755 /usr/local/bin/codex; \
    apk del .unpack; \
    rm /tmp/codex.zst

COPY config.yaml ./
COPY atalaya_server ./atalaya_server
COPY web ./web
# The Windows PC's agent, served to the PC to install and update it (pc.py).
COPY pc_agent ./pc_agent
COPY mac_agent ./mac_agent

# Starts as root only to read /data/options.json, then drops to nobody (see __main__.py).
EXPOSE 8099 8443 8444 8098
CMD ["python", "-m", "atalaya_server"]
