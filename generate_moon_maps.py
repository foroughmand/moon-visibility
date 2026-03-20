from __future__ import annotations

import argparse
import json
import logging
import math
import urllib.request
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import pandas as pd
from skyfield import almanac
from skyfield.api import load, wgs84

logger = logging.getLogger(__name__)

MOON_RADIUS_KM = 1737.4

INDEX_FILENAME = "lunar_months_index.json"

# Natural Earth 110m outlines for index.html (coastlines + land boundaries only)
_NE_GEOJSON_BASE = "https://raw.githubusercontent.com/nvkelso/natural-earth-vector/v5.1.2/geojson"
OUTLINE_GEOJSON_FILES = {
    "ne_110m_coastline.geojson": f"{_NE_GEOJSON_BASE}/ne_110m_coastline.geojson",
    "ne_110m_admin_0_boundary_lines_land.geojson": f"{_NE_GEOJSON_BASE}/ne_110m_admin_0_boundary_lines_land.geojson",
}


def ensure_outline_assets(repo_root: Path | None = None) -> None:
    if repo_root is None:
        repo_root = Path(__file__).resolve().parent
    assets = repo_root / "assets"
    assets.mkdir(parents=True, exist_ok=True)
    for filename, url in OUTLINE_GEOJSON_FILES.items():
        dest = assets / filename
        if dest.exists() and dest.stat().st_size > 1000:
            continue
        try:
            print(f"Downloading outline basemap {filename} ...")
            urllib.request.urlretrieve(url, dest)
        except Exception as exc:
            print(
                f"Warning: could not download {filename} ({exc}). "
                "Place Natural Earth GeoJSON files in assets/ for map outlines in index.html."
            )


@dataclass
class CrescentMetrics:
    city: str
    latitude: float
    longitude: float
    local_date: str
    # Local mean solar time reference (UTC + λ/15 h), not civil IANA timezone.
    timezone: str
    sunset_local: str | None
    moonset_local: str | None
    best_time_local: str | None
    lag_minutes: float | None
    odeh_v: float | None
    odeh_zone: str | None
    yallop_q: float | None
    yallop_zone: str | None
    visible_possible: bool
    status: str


def crescent_metrics_to_dict(m: CrescentMetrics) -> dict:
    """JSON-friendly dict for API / tooling (NaN → None)."""
    d = {
        "city": m.city,
        "latitude": m.latitude,
        "longitude": m.longitude,
        "local_date": m.local_date,
        "timezone": m.timezone,
        "sunset_local": m.sunset_local,
        "moonset_local": m.moonset_local,
        "best_time_local": m.best_time_local,
        "lag_minutes": m.lag_minutes,
        "odeh_v": m.odeh_v,
        "odeh_zone": m.odeh_zone,
        "yallop_q": m.yallop_q,
        "yallop_zone": m.yallop_zone,
        "visible_possible": m.visible_possible,
        "status": m.status,
    }
    return json_safe(d)


def mean_solar_timezone(longitude_deg: float) -> timezone:
    """Fixed offset for local mean solar time: UTC + λ/15 hours (no DST, no IANA).

    The ``local_date`` argument to :func:`compute_crescent_metrics` is interpreted as
    a calendar date in this time reference: from 00:00 LMT to 24:00 LMT at ``longitude_deg``.
    """
    return timezone(timedelta(hours=longitude_deg / 15.0))


def mean_solar_time_reference_label(longitude_deg: float) -> str:
    """Stable string for CSV/JSON (not an IANA timezone name)."""
    h = longitude_deg / 15.0
    return f"LMT λ={longitude_deg}° (UTC{h:+.6g}h)"


def to_utc(dt_local: datetime) -> datetime:
    return dt_local.astimezone(timezone.utc)


def odeh_zone(v: float) -> str:
    if v >= 5.65:
        return "A: naked eye"
    if v >= 2.0:
        return "B: optical aid; maybe naked eye"
    if v >= -0.96:
        return "C: optical aid only"
    return "D: not visible"


def yallop_zone(q: float) -> str:
    if q > 0.216:
        return "A: easily visible"
    if q > -0.014:
        return "B: visible under perfect conditions"
    if q > -0.160:
        return "C: may need optical aid"
    if q > -0.232:
        return "D: optical aid needed"
    if q > -0.293:
        return "E: not visible with telescope"
    return "F: not visible"


def compute_crescent_metrics(
    city_name: str, lat: float, lon: float, local_date: str, ts=None, eph=None
) -> CrescentMetrics:
    tz = mean_solar_timezone(lon)
    time_ref = mean_solar_time_reference_label(lon)

    if ts is None:
        ts = load.timescale()
    if eph is None:
        eph = load("de421.bsp")

    earth = eph["earth"]
    sun = eph["sun"]
    moon = eph["moon"]
    location = wgs84.latlon(latitude_degrees=lat, longitude_degrees=lon)
    observer = earth + location

    date_obj = datetime.strptime(local_date, "%Y-%m-%d").date()
    local_start = datetime(date_obj.year, date_obj.month, date_obj.day, 0, 0, 0, tzinfo=tz)
    local_end = local_start + timedelta(days=1)

    t0 = ts.from_datetime(to_utc(local_start))
    t1 = ts.from_datetime(to_utc(local_end))

    # Prefer find_settings (Skyfield >= 1.47) over legacy sunrise_sunset + find_discrete:
    # legacy risings_and_settings + find_discrete can pick a different moon event at some longitudes.
    sunset_utc = None
    if hasattr(almanac, "find_settings"):
        try:
            t_sun_set, sun_ok = almanac.find_settings(observer, sun, t0, t1)
            for ti, ok in zip(t_sun_set, sun_ok):
                if ok:
                    sunset_utc = ti.utc_datetime().replace(tzinfo=timezone.utc)
                    break
        except Exception as exc:
            logger.debug("find_settings(sun) failed, trying legacy: %s", exc)

    if sunset_utc is None:
        f_sun = almanac.sunrise_sunset(eph, location)
        t_sun, y_sun = almanac.find_discrete(t0, t1, f_sun)
        for ti, yi in zip(t_sun, y_sun):
            if yi == 0:
                sunset_utc = ti.utc_datetime().replace(tzinfo=timezone.utc)
                break

    if sunset_utc is None:
        return CrescentMetrics(
            city=city_name,
            latitude=lat,
            longitude=lon,
            local_date=local_date,
            timezone=time_ref,
            sunset_local=None,
            moonset_local=None,
            best_time_local=None,
            lag_minutes=None,
            odeh_v=None,
            odeh_zone=None,
            yallop_q=None,
            yallop_zone=None,
            visible_possible=False,
            status="No sunset found",
        )

    search_end = ts.from_datetime(to_utc(local_end + timedelta(hours=12)))

    moonset_utc = None
    if hasattr(almanac, "find_settings"):
        try:
            # Match risings_and_settings() default horizon (-34′ refraction; no extra SD),
            # not find_settings()'s built-in lunar horizon (refraction + semi-diameter).
            t_moon_set, moon_ok = almanac.find_settings(
                observer, moon, t0, search_end, horizon_degrees=-34.0 / 60.0
            )
            for ti, ok in zip(t_moon_set, moon_ok):
                if not ok:
                    continue
                event_utc = ti.utc_datetime().replace(tzinfo=timezone.utc)
                if event_utc > sunset_utc:
                    moonset_utc = event_utc
                    break
        except Exception as exc:
            logger.debug("find_settings(moon) failed, trying legacy: %s", exc)

    if moonset_utc is None:
        f_moon = almanac.risings_and_settings(eph, moon, location)
        t_moon, y_moon = almanac.find_discrete(t0, search_end, f_moon)
        for ti, yi in zip(t_moon, y_moon):
            event_utc = ti.utc_datetime().replace(tzinfo=timezone.utc)
            if yi == 0 and event_utc > sunset_utc:
                moonset_utc = event_utc
                break

    if moonset_utc is None:
        return CrescentMetrics(
            city=city_name,
            latitude=lat,
            longitude=lon,
            local_date=local_date,
            timezone=time_ref,
            sunset_local=sunset_utc.astimezone(tz).strftime("%Y-%m-%d %H:%M:%S %Z"),
            moonset_local=None,
            best_time_local=None,
            lag_minutes=None,
            odeh_v=None,
            odeh_zone=None,
            yallop_q=None,
            yallop_zone=None,
            visible_possible=False,
            status="Moon does not set after sunset",
        )

    lag_minutes = (moonset_utc - sunset_utc).total_seconds() / 60.0
    if lag_minutes <= 0:
        return CrescentMetrics(
            city=city_name,
            latitude=lat,
            longitude=lon,
            local_date=local_date,
            timezone=time_ref,
            sunset_local=sunset_utc.astimezone(tz).strftime("%Y-%m-%d %H:%M:%S %Z"),
            moonset_local=moonset_utc.astimezone(tz).strftime("%Y-%m-%d %H:%M:%S %Z"),
            best_time_local=None,
            lag_minutes=lag_minutes,
            odeh_v=None,
            odeh_zone=None,
            yallop_q=None,
            yallop_zone=None,
            visible_possible=False,
            status="Moon sets before/at sunset",
        )

    best_time_utc = sunset_utc + timedelta(minutes=(4.0 / 9.0) * lag_minutes)
    t_best = ts.from_datetime(best_time_utc)

    obs = observer.at(t_best)
    sun_app = obs.observe(sun).apparent()
    moon_app = obs.observe(moon).apparent()

    sun_alt, _, _ = sun_app.altaz()
    moon_alt, _, moon_distance = moon_app.altaz()

    arcv_deg = moon_alt.degrees - sun_alt.degrees
    arcl_deg = sun_app.separation_from(moon_app).degrees

    moon_sd_rad = math.asin(MOON_RADIUS_KM / moon_distance.km)
    moon_sd_arcmin = math.degrees(moon_sd_rad) * 60.0
    crescent_width_arcmin = moon_sd_arcmin * (1.0 - math.cos(math.radians(arcl_deg)))

    odeh_v = arcv_deg - (
        -0.1018 * (crescent_width_arcmin**3)
        + 0.7319 * (crescent_width_arcmin**2)
        - 6.3226 * crescent_width_arcmin
        + 7.1651
    )

    yallop_q = (
        arcv_deg
        - (
            11.8371
            - 6.3226 * crescent_width_arcmin
            + 0.7319 * (crescent_width_arcmin**2)
            - 0.1018 * (crescent_width_arcmin**3)
        )
    ) / 10.0

    return CrescentMetrics(
        city=city_name,
        latitude=lat,
        longitude=lon,
        local_date=local_date,
        timezone=time_ref,
        sunset_local=sunset_utc.astimezone(tz).strftime("%Y-%m-%d %H:%M:%S %Z"),
        moonset_local=moonset_utc.astimezone(tz).strftime("%Y-%m-%d %H:%M:%S %Z"),
        best_time_local=best_time_utc.astimezone(tz).strftime("%Y-%m-%d %H:%M:%S %Z"),
        lag_minutes=lag_minutes,
        odeh_v=odeh_v,
        odeh_zone=odeh_zone(odeh_v),
        yallop_q=yallop_q,
        yallop_zone=yallop_zone(yallop_q),
        visible_possible=True,
        status="OK",
    )


def first_day_next_month(year: int, month: int) -> date:
    return date(year + (month // 12), ((month % 12) + 1), 1)


def json_safe(value):
    if isinstance(value, dict):
        return {k: json_safe(v) for k, v in value.items()}
    if isinstance(value, list):
        return [json_safe(v) for v in value]
    if isinstance(value, tuple):
        return [json_safe(v) for v in value]
    if isinstance(value, float):
        if math.isnan(value) or math.isinf(value):
            return None
        return value
    # Handles pandas/NumPy missing values.
    try:
        if pd.isna(value):
            return None
    except Exception:
        pass
    return value


def potential_month_start_dates_for_month(year: int, month: int, ts, eph) -> list[str]:
    month_start = date(year, month, 1)
    month_end = first_day_next_month(year, month) - timedelta(days=1)
    search_start = month_start - timedelta(days=3)
    search_end = month_end + timedelta(days=1)

    t0 = ts.utc(search_start.year, search_start.month, search_start.day)
    t1 = ts.utc(search_end.year, search_end.month, search_end.day, 23, 59, 59)
    t_phase, phase = almanac.find_discrete(t0, t1, almanac.moon_phases(eph))

    # Requested window: from -1 day to +1 day around astronomical new moon.
    candidates: set[str] = set()
    for ti, p in zip(t_phase, phase):
        if p != 0:
            continue
        conj_date = ti.utc_datetime().date()
        for delta in (-1, 0, 1):
            cand = conj_date + timedelta(days=delta)
            if month_start <= cand <= month_end:
                candidates.add(cand.isoformat())

    return sorted(candidates)


def _normalize_hijri_month_name_en(name: str) -> str:
    """Prefer common English spellings (hijridate uses e.g. Ramadhan)."""
    name = name.replace("\u2019", "'").replace("\u2018", "'")
    if name == "Ramadhan":
        return "Ramadan"
    return name


@dataclass(frozen=True)
class IslamicMonthAnchor:
    """Umm al-Qura (``hijridate``): named month and AH year of the first Islamic day 1 on/after conjunction."""

    month_name_en: str
    hijri_year: int


def islamic_month_anchor_for_conjunction(conj_date: date) -> IslamicMonthAnchor:
    """Islamic (Hijri) month for the lunar month starting at astronomical new moon.

    Uses **Umm al-Qura** mapping (via ``hijridate``): the first Islamic **day 1** on or after
    ``conj_date`` fixes the month name and **AH** year (e.g. conjunction in late Ramadan → **Shawwal**).
    """
    from hijridate import Gregorian

    for k in range(0, 16):
        d = conj_date + timedelta(days=k)
        h = Gregorian(d.year, d.month, d.day).to_hijri()
        if h.day == 1:
            return IslamicMonthAnchor(
                month_name_en=_normalize_hijri_month_name_en(h.month_name("en")),
                hijri_year=int(h.year),
            )
    h0 = Gregorian(conj_date.year, conj_date.month, conj_date.day).to_hijri()
    return IslamicMonthAnchor(
        month_name_en=_normalize_hijri_month_name_en(h0.month_name("en")),
        hijri_year=int(h0.year),
    )


def islamic_month_name_for_conjunction(conj_date: date) -> str:
    return islamic_month_anchor_for_conjunction(conj_date).month_name_en


def lunar_months_for_year(year: int, ts, eph, deltas: tuple[int, ...] = (-1, 0, 1)) -> list[dict]:
    search_start = date(year, 1, 1) - timedelta(days=5)
    search_end = date(year, 12, 31) + timedelta(days=5)
    t0 = ts.utc(search_start.year, search_start.month, search_start.day)
    t1 = ts.utc(search_end.year, search_end.month, search_end.day, 23, 59, 59)
    t_phase, phase = almanac.find_discrete(t0, t1, almanac.moon_phases(eph))

    months: list[dict] = []
    month_index = 0
    for ti, p in zip(t_phase, phase):
        if p != 0:
            continue

        conj_date = ti.utc_datetime().date()
        candidate_dates = sorted(
            (conj_date + timedelta(days=delta)).isoformat()
            for delta in deltas
            if (conj_date + timedelta(days=delta)).year == year
        )
        if not candidate_dates:
            continue

        month_index += 1
        anchor = islamic_month_anchor_for_conjunction(conj_date)
        start_hint = candidate_dates[0]
        months.append(
            {
                "lunar_month_id": f"LM-{month_index:02d}",
                "lunar_month_name": anchor.month_name_en,
                "hijri_year": anchor.hijri_year,
                "label": (
                    f"LM-{month_index:02d} - {anchor.month_name_en} {anchor.hijri_year} AH "
                    f"(start ~ {start_hint})"
                ),
                "conjunction_date": conj_date.isoformat(),
                "candidate_dates": candidate_dates,
                "start_hint": start_hint,
            }
        )
    return months


def global_visibility_grid(dates: list[str], lat_step: int = 10, lon_step: int = 10) -> pd.DataFrame:
    ts = load.timescale()
    eph = load("de421.bsp")
    rows: list[dict] = []

    lats = list(range(-60, 61, lat_step))
    # Half-open [-180, 180): lon +180° is the same meridian as -180°; keeping both created
    # duplicate grid points with inconsistent almanac results (e.g. one cell gray "No result"
    # while identical neighbors at -175° computed normally).
    lons = list(range(-180, 180, lon_step))
    for d in dates:
        print(f"Computing grid for {d} ...")
        for lat in lats:
            for lon in lons:
                try:
                    r = compute_crescent_metrics(
                        city_name=f"{lat},{lon}",
                        lat=float(lat),
                        lon=float(lon),
                        local_date=d,
                        ts=ts,
                        eph=eph,
                    )
                    rows.append(
                        {
                            "date": d,
                            "lat": lat,
                            "lon": lon,
                            "status": r.status,
                            "visible_possible": r.visible_possible,
                            "odeh_v": r.odeh_v,
                            "odeh_zone": r.odeh_zone if r.odeh_zone is not None else "No result",
                            "yallop_q": r.yallop_q,
                            "yallop_zone": r.yallop_zone if r.yallop_zone is not None else "No result",
                        }
                    )
                except Exception:
                    rows.append(
                        {
                            "date": d,
                            "lat": lat,
                            "lon": lon,
                            "status": "Error",
                            "visible_possible": False,
                            "odeh_v": None,
                            "odeh_zone": "Error",
                            "yallop_q": None,
                            "yallop_zone": "Error",
                        }
                    )
    return pd.DataFrame(rows)


def log_grid_quality_summary(df: pd.DataFrame, diagnose_adjacent: bool = False) -> None:
    """Optional grid diagnostics.

    Cardinally adjacent **OK** vs **Moon does not set after sunset** is *usually not a bug*:
    latitude changes where the thin crescent can set before vs after sunset; and with **LMT
    per longitude**, the same ``local_date`` spans a different UTC window at each lon, so
    neighbors along longitude can disagree. The old warning was mainly for a duplicate
    **+180° / −180°** column (removed: lon grid is half-open [−180°, 180°)).
    """
    if not diagnose_adjacent:
        return
    for d in sorted(df["date"].unique()):
        sub = df[df["date"] == d]
        if sub.empty:
            continue
        lats = sorted(sub["lat"].unique())
        lons = sorted(sub["lon"].unique())
        if len(lats) < 2 or len(lons) < 2:
            continue
        dlat = float(lats[1] - lats[0])
        dlon = float(lons[1] - lons[0])

        def status_at(lat: float, lon: float) -> str | None:
            m = sub[(sub["lat"] == lat) & (sub["lon"] == lon)]
            return str(m.iloc[0]["status"]) if len(m) else None

        suspicious = 0
        for _, row in sub.iterrows():
            if row["status"] != "Moon does not set after sunset":
                continue
            lat, lon = float(row["lat"]), float(row["lon"])
            for la, lo in ((lat, lon + dlon), (lat, lon - dlon), (lat + dlat, lon), (lat - dlat, lon)):
                if status_at(la, lo) == "OK":
                    suspicious += 1
                    logger.warning(
                        "Grid anomaly %s: lat=%s lon=%s status=%r adjacent to OK at lat=%s lon=%s. "
                        "(Often a false positive; see log_grid_quality_summary docstring.)",
                        d,
                        lat,
                        lon,
                        row["status"],
                        la,
                        lo,
                    )
                    break
        if suspicious:
            logger.warning(
                "%s: %s cell(s) 'Moon does not set after sunset' adjacent to OK (details above)",
                d,
                suspicious,
            )


def _read_lunar_months_index(path: Path) -> dict:
    if not path.is_file():
        return {}
    try:
        with path.open(encoding="utf-8") as f:
            return json.load(f)
    except Exception as exc:
        logger.warning("Could not read %s (%s); starting fresh index", path, exc)
        return {}


def _write_lunar_months_index(
    output_dir: Path,
    new_entries: list[dict],
    lat_step: int,
    lon_step: int,
    merge: bool,
) -> dict:
    """Write ``lunar_months_index.json``. When ``merge`` is True, replace entries with the same
    ``lunar_month_key`` and keep all others (so you can regenerate one lunar month independently)."""
    path = output_dir / INDEX_FILENAME
    prev = _read_lunar_months_index(path) if merge else {}
    old_list = list(prev.get("lunar_months", []))
    new_keys = {e["lunar_month_key"] for e in new_entries}
    merged_list = (
        [m for m in old_list if m.get("lunar_month_key") not in new_keys] + list(new_entries)
        if merge
        else list(new_entries)
    )

    years_set: set[int] = set()
    for m in merged_list:
        y = m.get("year")
        if y is not None:
            years_set.add(int(y))
    years_sorted = sorted(years_set)

    payload = {
        "schema_version": 1,
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "lat_step": lat_step,
        "lon_step": lon_step,
        "years": years_sorted,
        "lunar_months": sorted(
            merged_list,
            key=lambda m: (int(m.get("year", 0)), str(m.get("lunar_month_id", ""))),
        ),
    }
    payload = json_safe(payload)
    output_dir.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=True, allow_nan=False, indent=2)
        f.write("\n")
    return payload


def build_dataset(
    year: int,
    month: int,
    lat_step: int,
    lon_step: int,
    output_dir: Path,
    merge_index: bool = True,
    diagnose_grid_adjacent: bool = False,
) -> dict:
    output_dir.mkdir(parents=True, exist_ok=True)
    ts = load.timescale()
    eph = load("de421.bsp")

    lunar_months = lunar_months_for_year(year, ts, eph, deltas=(-1, 0, 1))
    if month:
        lunar_months = [
            lm
            for lm in lunar_months
            if any(datetime.fromisoformat(d).month == month for d in lm["candidate_dates"])
        ]

    candidate_dates = sorted({d for lm in lunar_months for d in lm["candidate_dates"]})
    if not candidate_dates:
        fd = date(year, month or 1, 1)
        fallback_date = fd.isoformat()
        candidate_dates = [fallback_date]
        fb = islamic_month_anchor_for_conjunction(fd)
        lunar_months = [
            {
                "lunar_month_id": "LM-01",
                "lunar_month_name": fb.month_name_en,
                "hijri_year": fb.hijri_year,
                "label": f"LM-01 - {fb.month_name_en} {fb.hijri_year} AH (start ~ {fallback_date})",
                "conjunction_date": fallback_date,
                "candidate_dates": [fallback_date],
                "start_hint": fallback_date,
            }
        ]

    df = global_visibility_grid(candidate_dates, lat_step=lat_step, lon_step=lon_step)
    log_grid_quality_summary(df, diagnose_adjacent=diagnose_grid_adjacent)
    output_dir.mkdir(parents=True, exist_ok=True)

    index_entries: list[dict] = []
    for lm in lunar_months:
        dates = lm["candidate_dates"]
        sub = df[df["date"].isin(dates)].copy()
        lunar_month_id = lm["lunar_month_id"]
        data_file = f"{year}_{lunar_month_id}.csv"
        sub.to_csv(output_dir / data_file, index=False)
        key = f"{year}_{lunar_month_id}"
        index_entries.append(
            {
                **lm,
                "year": year,
                "lunar_month_key": key,
                "data_file": data_file,
            }
        )

    payload = _write_lunar_months_index(
        output_dir, index_entries, lat_step, lon_step, merge=merge_index
    )
    payload["month_filter_applied"] = month
    payload["last_run_candidate_dates"] = candidate_dates
    payload["last_run_lunar_months_written"] = [e["lunar_month_key"] for e in index_entries]
    return payload


def main() -> None:
    today = date.today()
    parser = argparse.ArgumentParser(description="Generate low-quality fast moon visibility maps.")
    parser.add_argument("--year", type=int, default=today.year)
    parser.add_argument(
        "--month",
        type=int,
        default=0,
        help="Optional Gregorian month filter (1..12). 0 means all lunar months in the year.",
    )
    parser.add_argument("--lat-step", type=int, default=10, help="Larger step is faster and lower quality.")
    parser.add_argument("--lon-step", type=int, default=10, help="Larger step is faster and lower quality.")
    parser.add_argument("--output-dir", default="moon_visibility_maps")
    parser.add_argument(
        "--no-merge-index",
        action="store_true",
        help=f"Replace {INDEX_FILENAME} entirely instead of merging (default: merge by lunar_month_key).",
    )
    parser.add_argument(
        "--diagnose-grid-adjacent",
        action="store_true",
        help=(
            "Log WARNINGs when 'Moon does not set after sunset' is cardinally adjacent to OK "
            "(usually ignorable; see log_grid_quality_summary)."
        ),
    )
    args = parser.parse_args()

    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")

    ensure_outline_assets()

    output_dir = Path(args.output_dir)
    payload = build_dataset(
        args.year,
        args.month,
        args.lat_step,
        args.lon_step,
        output_dir,
        merge_index=not args.no_merge_index,
        diagnose_grid_adjacent=args.diagnose_grid_adjacent,
    )

    written = payload.get("last_run_lunar_months_written", [])
    print(f"Index: {len(payload['lunar_months'])} lunar month(s) total, {len(written)} CSV(s) written this run.")
    print(f"Candidate dates (this run): {', '.join(payload.get('last_run_candidate_dates', []))}")
    print(f"Saved: {output_dir / INDEX_FILENAME}")
    print("Done.")


if __name__ == "__main__":
    main()
