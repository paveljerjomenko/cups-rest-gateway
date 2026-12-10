FROM debian:bookworm-slim
ENV DEBIAN_FRONTEND=noninteractive PYTHONUNBUFFERED=1
RUN apt-get update && apt-get install -y --no-install-recommends \
    cups cups-client cups-filters ghostscript printer-driver-gutenprint printer-driver-hpcups \
    python3 python3-venv python3-cups ca-certificates && \
    rm -rf /var/lib/apt/lists/*
RUN python3 -m venv --system-site-packages /opt/venv && \
    /opt/venv/bin/pip install --no-cache-dir 'fastapi>=0.110,<1' 'uvicorn>=0.27,<1' 'python-multipart>=0.0.9,<1'
WORKDIR /app
COPY app.py entrypoint.sh ./
RUN chmod +x entrypoint.sh && mkdir -p /opt/cups-default && \
    sed -i '/^Listen localhost:631$/d; /^Port 631$/d; /^WebInterface /d; /^Browsing /d' /etc/cups/cupsd.conf && \
    printf '\nListen /run/cups/cups.sock\nPort 631\nWebInterface Yes\nBrowsing Off\nServerAlias localhost\n' >> /etc/cups/cupsd.conf && \
    cp -a /etc/cups/. /opt/cups-default/
EXPOSE 8080
CMD ["/app/entrypoint.sh"]
