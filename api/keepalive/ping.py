#!/usr/bin/env python3
"""Keepalive para el API en Render.

El free plan de Render apaga el servicio a los 15 minutos sin trafico.
Este script le pega a /health cada 14 minutos para que nunca llegue a dormirse.

Uso:
    python ping.py            # loop infinito (para un cron propio o una VM)
    python ping.py --once     # un solo ping (para cron-job.org, Task Scheduler, etc.)

Variables de entorno:
    PING_URL       URL completa (default: la del deploy)
    PING_INTERVAL  segundos entre pings (default: 840 = 14 minutos)
"""
import os
import sys
import time
import urllib.error
import urllib.request

URL = os.environ.get("PING_URL", "https://autoshopify-api.onrender.com/health")
INTERVAL = int(os.environ.get("PING_INTERVAL", "840"))


def ping(url=URL):
    req = urllib.request.Request(url, headers={"User-Agent": "autoshopify-keepalive/1.0"})
    stamp = time.strftime("%Y-%m-%d %H:%M:%S")
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            print(f"[{stamp}] {url} -> HTTP {resp.status}", flush=True)
            return resp.status
    except urllib.error.HTTPError as exc:
        # Un 404/500 igual cuenta como trafico: lo que importa es que llegue
        # la request y el container quede despierto.
        print(f"[{stamp}] {url} -> HTTP {exc.code}", flush=True)
        return exc.code
    except Exception as exc:
        print(f"[{stamp}] {url} -> ERROR {type(exc).__name__}: {exc}", flush=True)
        return None


if __name__ == "__main__":
    if "--once" in sys.argv:
        sys.exit(0 if ping() is not None else 1)
    print(f"Pingeando {URL} cada {INTERVAL // 60} min. Ctrl+C para salir.", flush=True)
    while True:
        ping()
        time.sleep(INTERVAL)
