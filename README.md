# Moon Visibility (Fast Version)

Simple website + Python generator for global moon-visibility maps (Odeh + Yallop).

## 1) Install

```bash
pip install -r requirements.txt
```

## 2) Generate data/maps

Whole lunar months for a year (recommended):

```bash
python generate_moon_maps.py --year 2026
```

Optional: filter to one Gregorian month only:

```bash
python generate_moon_maps.py --year 2026 --month 3
```

Faster/lower quality:

```bash
python generate_moon_maps.py --lat-step 15 --lon-step 15
```

Optional noisy diagnostics (adjacent OK vs “moon does not set”—usually ignorable):

```bash
python generate_moon_maps.py --year 2026 --diagnose-grid-adjacent
```

## 3) Files created

- `moon_visibility_maps/lunar_months_index.json` — list of lunar months, metadata, and `data_file` for each (used by the website).
- `moon_visibility_maps/YYYY_LM-xx.csv` — one grid table per lunar month (small files you can regenerate or replace independently).

By default, each run **merges** into `lunar_months_index.json`: rows with the same `lunar_month_key` (e.g. `2026_LM-09`) are replaced; other months stay. Use `--no-merge-index` to rebuild the index from only this run. To add a month by hand, place `YYYY_LM-xx.csv` next to the index and append a matching object to the `lunar_months` array (same fields as the generator).

## 4) Debug one grid cell

```bash
python verify_point.py --lat -10 --lon -150 --date 2026-03-18
```

**Calendar date / “local” times:** Each grid point uses **local mean solar time (LMT)** for its calendar day: fixed offset **UTC + λ/15 hours** (longitude λ in °). This is a single geometric reference—not civil time zones, DST, or `timezonefinder`—so results are consistent on land and ocean.

**“Moon does not set after sunset”:** On some evenings the thin crescent sets *before* the Sun; this pipeline then reports no post-sunset moonset and skips Odeh/Yallop. Neighboring cells at different latitude can still get finite scores—that is expected, not necessarily a bug.

## 5) Compare cities (interactive Odeh / Yallop vs date)

1. **City search** in the browser uses **[Photon](https://photon.komoot.io/)** (OpenStreetMap data, no API key).
2. **Metrics** use the same Python code as the generator (`compute_crescent_metrics`). The static page calls a small local API:

```bash
python city_compare_server.py
```

Default URL: `http://127.0.0.1:5051/api/city-metrics`. If you change `--port`, edit `CITY_METRICS_API` near the top of `index.html`.

Then open the site, choose **View → Compare cities**, add places, pick the lunar month, and click **Load charts**.

## 6) Open website

Open `index.html` in your browser.

If deployed under `.../moon/`, keep this structure:

- `moon/index.html`
- `moon/assets/ne_110m_coastline.geojson` and `moon/assets/ne_110m_admin_0_boundary_lines_land.geojson` (coast + country outlines; auto-downloaded when you run the generator)
- `moon/moon_visibility_maps/lunar_months_index.json` and the per-month `*.csv` files it references

**Note:** Open the site via a local HTTP server if `fetch` to `./assets/*.geojson` fails with `file://`.

Then the page will load data and show:

- year selector
- lunar month selector (with start hint in Gregorian date)
- **Global grid maps** or **Compare cities** (see §5)
- all candidate dates (`-1..+1`) on one page for the selected lunar month (grid view)

**Lunar month names** in `lunar_months_index.json` are **Islamic (Hijri) month names** tied to each **astronomical new moon** (conjunction), via the **Umm al-Qura** calendar in [`hijridate`](https://pypi.org/project/hijridate/) — not “first new moon in January = Muharram” and not the Gregorian month number. Each entry also has **`hijri_year`** (AH) for that month start. Regenerate after pulling updates so old `Rabi I`–style placeholders are replaced.

# Related website for actual moon crescent sighting 
- https://astronomycenter.net/
- https://www.moonsighting.org.uk/moon.html
