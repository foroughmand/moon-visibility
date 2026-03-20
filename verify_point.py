#!/usr/bin/env python3
"""Print crescent metrics for one (lat, lon, date) — useful for debugging grid cells."""

from __future__ import annotations

import argparse
import json
from dataclasses import asdict

from generate_moon_maps import CrescentMetrics, compute_crescent_metrics


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--lat", type=float, required=True)
    p.add_argument("--lon", type=float, required=True)
    p.add_argument("--date", type=str, required=True, help="Local calendar date YYYY-MM-DD")
    p.add_argument("--json", action="store_true", help="Single JSON object on stdout")
    args = p.parse_args()
    m: CrescentMetrics = compute_crescent_metrics(
        city_name="verify", lat=args.lat, lon=args.lon, local_date=args.date
    )
    d = asdict(m)
    if args.json:
        print(json.dumps(d, indent=2, default=str))
    else:
        for k, v in d.items():
            print(f"{k}: {v}")


if __name__ == "__main__":
    main()
