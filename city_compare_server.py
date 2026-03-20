#!/usr/bin/env python3
"""
Local HTTP API for the “Compare cities” view in index.html.

Computes Odeh / Yallop metrics with the same logic as generate_moon_maps.py (Skyfield + LMT).

Run (from repo root):
  python city_compare_server.py

Then open index.html via a local HTTP server and use View → Compare cities.

CORS is enabled for browser fetch from file:// or http://localhost.
"""

from __future__ import annotations

import argparse
import json
import sys
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

# Repo root on path
_ROOT = Path(__file__).resolve().parent
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

from skyfield.api import load  # noqa: E402

from generate_moon_maps import compute_crescent_metrics, crescent_metrics_to_dict  # noqa: E402

_TS = None
_EPH = None


def _ts_eph():
    global _TS, _EPH
    if _TS is None:
        _TS = load.timescale()
        _EPH = load("de421.bsp")
    return _TS, _EPH


class Handler(BaseHTTPRequestHandler):
    def log_message(self, format, *args):
        print("[%s] %s" % (self.log_date_time_string(), format % args))

    def _send_cors(self, status: int = 204, body: bytes | None = None):
        self.send_response(status)
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "POST, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type")
        if body is not None:
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        if body is not None:
            self.wfile.write(body)

    def do_OPTIONS(self):
        if self.path in ("/api/city-metrics", "/api/city-metrics/"):
            self._send_cors(204, None)
        else:
            self.send_error(404)

    def do_POST(self):
        if self.path not in ("/api/city-metrics", "/api/city-metrics/"):
            self.send_error(404)
            return
        length = int(self.headers.get("Content-Length", "0"))
        raw = self.rfile.read(length).decode("utf-8") if length else "{}"
        try:
            payload = json.loads(raw)
        except json.JSONDecodeError:
            self._send_cors(400, b'{"error":"invalid JSON"}')
            return

        cities = payload.get("cities") or []
        dates = payload.get("dates") or []
        if not isinstance(cities, list) or not isinstance(dates, list):
            self._send_cors(400, b'{"error":"cities and dates must be arrays"}')
            return

        ts, eph = _ts_eph()
        results: dict[str, list[dict]] = {}
        for c in cities:
            cid = str(c.get("id", ""))
            label = str(c.get("label", cid))
            try:
                lat = float(c["lat"])
                lon = float(c["lon"])
            except (KeyError, TypeError, ValueError):
                continue
            series: list[dict] = []
            for d in dates:
                if not isinstance(d, str):
                    continue
                m = compute_crescent_metrics(label, lat, lon, d, ts=ts, eph=eph)
                row = crescent_metrics_to_dict(m)
                row["date"] = d
                series.append(row)
            if cid:
                results[cid] = series

        out = json.dumps({"results": results}, ensure_ascii=True, allow_nan=False).encode("utf-8")
        self.send_response(200)
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(out)))
        self.end_headers()
        self.wfile.write(out)


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--host", default="127.0.0.1", help="Bind address (default: 127.0.0.1)")
    p.add_argument("--port", type=int, default=5051, help="Port (default: 5051)")
    args = p.parse_args()
    server = HTTPServer((args.host, args.port), Handler)
    print(f"City compare API: http://{args.host}:{args.port}/api/city-metrics")
    print("POST JSON: {\"cities\":[{\"id\":\"1\",\"label\":\"Paris\",\"lat\":48.85,\"lon\":2.35}],\"dates\":[\"2026-03-18\"]}")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nStopped.")


if __name__ == "__main__":
    main()
