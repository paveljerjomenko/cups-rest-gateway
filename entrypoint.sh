#!/bin/sh
set -eu
mkdir -p /etc/cups /run/cups /var/spool/cups
if [ ! -f /etc/cups/cupsd.conf ]; then cp -a /opt/cups-default/. /etc/cups/; fi
/usr/sbin/cupsd
exec /opt/venv/bin/uvicorn app:app --host 0.0.0.0 --port 8080
