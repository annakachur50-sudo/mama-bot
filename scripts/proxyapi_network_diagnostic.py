#!/usr/bin/env python3
"""Non-billing connectivity probe for Render -> ProxyAPI.

Checks DNS, TCP/443, TLS and a minimal unauthenticated HTTP HEAD to /v1beta/models.
It never sends an API key and never calls model/generation endpoints.
Run from the Render service shell: python scripts/proxyapi_network_diagnostic.py
"""
from __future__ import annotations

import argparse
import json
import socket
import ssl
import time
from datetime import datetime, timezone

HOST = "api.proxyapi.ru"
PORT = 443
HEAD_PATH = "/v1beta/models"


def ms(seconds: float) -> float:
    return round(seconds * 1000, 1)


def probe_once(connect_timeout: float, http_timeout: float) -> dict:
    result: dict = {
        "timestamp_utc": datetime.now(timezone.utc).isoformat(),
        "host": HOST,
        "port": PORT,
        "connect_timeout_seconds": connect_timeout,
        "http_timeout_seconds": http_timeout,
    }

    started = time.monotonic()
    try:
        infos = socket.getaddrinfo(HOST, PORT, type=socket.SOCK_STREAM)
        addresses = []
        for family, socktype, proto, _, sockaddr in infos:
            ip = sockaddr[0]
            item = {"family": "IPv6" if family == socket.AF_INET6 else "IPv4", "ip": ip}
            if item not in addresses:
                addresses.append(item)
        result["dns"] = {"ok": True, "elapsed_ms": ms(time.monotonic() - started), "addresses": addresses}
    except Exception as exc:
        result["dns"] = {"ok": False, "elapsed_ms": ms(time.monotonic() - started), "error_type": type(exc).__name__, "error": str(exc)[:240]}
        return result

    tcp_ok = False
    tls_ok = False
    for address in addresses[:6]:
        family = socket.AF_INET6 if address["family"] == "IPv6" else socket.AF_INET
        sockaddr = (address["ip"], PORT, 0, 0) if family == socket.AF_INET6 else (address["ip"], PORT)
        raw = socket.socket(family, socket.SOCK_STREAM)
        raw.settimeout(connect_timeout)
        tcp_started = time.monotonic()
        try:
            raw.connect(sockaddr)
            result["tcp"] = {"ok": True, "ip": address["ip"], "elapsed_ms": ms(time.monotonic() - tcp_started)}
            tcp_ok = True
        except Exception as exc:
            result.setdefault("tcp_attempts", []).append({
                "ip": address["ip"],
                "ok": False,
                "elapsed_ms": ms(time.monotonic() - tcp_started),
                "error_type": type(exc).__name__,
                "error": str(exc)[:240],
            })
            raw.close()
            continue

        raw.settimeout(connect_timeout)
        tls_started = time.monotonic()
        try:
            context = ssl.create_default_context()
            with context.wrap_socket(raw, server_hostname=HOST) as tls_sock:
                result["tls"] = {
                    "ok": True,
                    "elapsed_ms": ms(time.monotonic() - tls_started),
                    "version": tls_sock.version(),
                    "cipher": tls_sock.cipher()[0] if tls_sock.cipher() else None,
                }
                tls_ok = True
                tls_sock.settimeout(http_timeout)
                request = (
                    f"HEAD {HEAD_PATH} HTTP/1.1\r\n"
                    f"Host: {HOST}\r\n"
                    "User-Agent: mama247-connectivity-check/1.0\r\n"
                    "Connection: close\r\n\r\n"
                ).encode("ascii")
                http_started = time.monotonic()
                try:
                    tls_sock.sendall(request)
                    status_line = tls_sock.makefile("rb").readline(512).decode("latin-1", "replace").strip()
                    result["http_head"] = {
                        "ok": status_line.startswith("HTTP/"),
                        "elapsed_ms": ms(time.monotonic() - http_started),
                        "status_line": status_line or None,
                        "note": "HEAD /v1beta/models only; no API key and no generation request",
                    }
                except Exception as exc:
                    result["http_head"] = {
                        "ok": False,
                        "elapsed_ms": ms(time.monotonic() - http_started),
                        "error_type": type(exc).__name__,
                        "error": str(exc)[:240],
                    }
            break
        except Exception as exc:
            result["tls"] = {
                "ok": False,
                "ip": address["ip"],
                "elapsed_ms": ms(time.monotonic() - tls_started),
                "error_type": type(exc).__name__,
                "error": str(exc)[:240],
            }
            raw.close()
            break

    if not tcp_ok:
        result["tls"] = {"ok": False, "skipped": "TCP connection could not be established"}
    elif not tls_ok:
        result.setdefault("http_head", {"ok": False, "skipped": "TLS handshake failed"})
    return result


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--rounds", type=int, default=3, choices=range(1, 6))
    parser.add_argument("--connect-timeout", type=float, default=7.0)
    parser.add_argument("--http-timeout", type=float, default=3.0)
    args = parser.parse_args()

    print(json.dumps({
        "diagnostic": "ProxyAPI connectivity only",
        "billing": "No generation endpoint, no API key, no expected credit usage",
        "rounds": args.rounds,
        "results": [
            probe_once(args.connect_timeout, args.http_timeout)
            for _ in range(args.rounds)
        ],
    }, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
