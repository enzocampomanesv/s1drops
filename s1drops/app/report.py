"""One-page PDF "case sheet" for a change: the facts, how sure we are and why,
where it is, the radar signal over time and (if fetched) before/after photos.

Made for sharing outside the app (partners, legal teams, press), so it holds no
validator names and never the admins' private reference data: verdicts appear
only as counts and evidence types, and only when the person making the report
may see them. Drawn with matplotlib (already a dependency), no extra packages.
"""
from __future__ import annotations

import io
import textwrap
from datetime import date
from typing import Dict, List, Optional, Sequence

import matplotlib

matplotlib.use("Agg")
import matplotlib.dates  # noqa: E402
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402

from . import basemap, confidence, findings, places, validation  # noqa: E402

A4 = (8.27, 11.69)
# White for printing and sharing; dark (Space4All's colours) for showing it on the site.
LIGHT = dict(GROUND="white", DEEP="#f2f2f2", LINE="#cccccc", STRONG="#222222", INK="#222222",
             MUTED="#666666", DROP="#d62728", SPAN="#d62728", SPAN_ALPHA=0.15, TREND="#1f77b4",
             PASS="#888888", BAND="#9e9e9e", OUTLINE="#111111", HALO="white", MAPGROUND="#f2f2f2",
             MARK={confidence.GOOD: "#2e7d32", confidence.OK: "#f9a825",
                   confidence.WEAK: "#c62828", confidence.NONE: "#9e9e9e"})
DARK = dict(GROUND="#0e1416", DEEP="#0b1012", LINE="#3a484e", STRONG="#f4f6f5", INK="#e8ecea",
            MUTED="#9aa6a6", DROP="#f08a80", SPAN="#d73027", SPAN_ALPHA=0.35, TREND="#e3a857",
            PASS="#74add1", BAND="#9aa6a6", OUTLINE="#ffffbf", HALO="#0b1012", MAPGROUND="#1a2226",
            MARK={confidence.GOOD: "#9fd3a8", confidence.OK: "#f9a825",
                  confidence.WEAK: "#f08a80", confidence.NONE: "#9aa6a6"})

DISCLAIMER = (
    "How to read this: the Sentinel-1 radar satellites measure how strongly the ground "
    "reflects their signal. Buildings reflect strongly; when they are removed the signal "
    "drops and stays low. A lasting drop is a lead to check, not proof of an eviction: "
    "construction, flooding or vegetation can look similar. Confidence combines the "
    "drop's strength, agreement between satellite tracks, how long the drop has lasted "
    "and, where available, validators' verdicts.")


def build(*, place: str, area_name: str, c: Dict, rating: "confidence.Rating",
          events: Sequence["findings.Event"], signal: "findings.RelativeSignal",
          min_change: float, cube, mag: np.ndarray, resolution: float,
          land_use: str = "", link: str = "", photos: Optional[Dict] = None,
          verdicts: Sequence["validation.Record"] = (), fmt: str = "pdf",
          cache_dir=None, dark: bool = False) -> bytes:
    """The PDF (or, with fmt="png", a picture of the page) as bytes. `c` is the listed change (area or pixel), `mag` the drop
    layer shown inside the change's outline, `photos` the before/after result from the
    photo panel, `cache_dir` where OpenStreetMap tiles are kept (None: no base map),
    `dark` the site's dark colours instead of white."""
    P = DARK if dark else LIGHT
    fig = plt.figure(figsize=A4)
    fig.patch.set_facecolor(P["GROUND"])
    ev = _event_for(events, c.get("date_after"))

    # --- header -------------------------------------------------------------
    fig.text(0.06, 0.955, f"Detected change {places.near(place)}" if place else "Detected change",
             fontsize=15, weight="bold", color=P["STRONG"], va="top")
    fig.text(0.06, 0.928, f"{area_name} · report made {date.today():%d %b %Y}",
             fontsize=9, color=P["MUTED"], va="top")

    # --- facts (left) ---------------------------------------------------------
    lines: List[tuple] = []
    when = findings.when_text(ev.start, ev.end) if ev else _month(c.get("date_after"))
    lines.append(("When", when))
    drop = abs(float(c.get("drop_db", 0.0)))
    lines.append(("Change", f"{findings.strength(-drop, min_change)} drop · "
                            f"{findings.change_text(-drop)} (−{drop:.1f} dB)"))
    if "area_ha" in c:
        lines.append(("Area", f"{c['area_ha']:g} ha ({c['n_cells']} pixels of "
                              f"{resolution:g} m)"))
    if land_use:
        lines.append(("Land use", land_use))
    lines.append(("Location", f"{c['lat']:.5f}, {c['lon']:.5f}"))
    y = 0.885
    for k, v in lines:
        fig.text(0.06, y, k, fontsize=9, color=P["MUTED"], va="top")
        fig.text(0.19, y, v, fontsize=9.5, color=P["INK"], va="top")
        y -= 0.024

    y -= 0.008
    fig.text(0.06, y, "Confidence", fontsize=9, color=P["MUTED"], va="top")
    fig.text(0.19, y, f" {rating.label} ", fontsize=10, weight="bold", color="white",
             va="top", bbox=dict(boxstyle="round,pad=0.25", fc=rating.colour, ec="none"))
    y -= 0.03
    for f in rating.factors:
        fig.text(0.19, y, confidence.MARKS[f.level], fontsize=10, weight="bold",
                 color=P["MARK"][f.level], va="top")
        body = textwrap.fill(f"{f.name}: {f.text}", 52)
        fig.text(0.215, y, body, fontsize=8.5, color=P["INK"], va="top")
        y -= 0.02 * (body.count("\n") + 1)

    if verdicts:
        y -= 0.008
        fig.text(0.06, y, "Verdicts", fontsize=9, color=P["MUTED"], va="top")
        for line in _verdict_lines(verdicts):
            body = textwrap.fill(line, 54)
            fig.text(0.19, y, body, fontsize=8.5, color=P["INK"], va="top")
            y -= 0.02 * (body.count("\n") + 1)

    # --- map (right) ------------------------------------------------------------
    ax_map = fig.add_axes([0.62, 0.66, 0.33, 0.25])
    _drop_map(ax_map, cube, mag, c, resolution, cache_dir, P)

    # --- signal over time ---------------------------------------------------------
    ax = fig.add_axes([0.09, 0.42, 0.86, 0.17])      # legend below it ends ~0.37
    _signal_chart(ax, signal, events, c, min_change, P)

    # --- photos -------------------------------------------------------------------
    if photos:
        _photos(fig, photos, P)
    else:
        fig.text(0.06, 0.29, "Satellite photos were not fetched for this report "
                             "(use “Get photos” in the app first to include them).",
                 fontsize=8.5, color=P["MUTED"], va="top", style="italic")

    # --- footer -------------------------------------------------------------------
    foot = textwrap.fill(DISCLAIMER, 125)      # small but light enough on the dark page
    fig.text(0.06, 0.085, foot, fontsize=7, color=P["MUTED"], va="top")
    credits = (f"Contains modified Copernicus Sentinel data {date.today().year}. "
               "Map and place names © OpenStreetMap contributors.")
    if link:
        credits = f"Open this change in the app: {link}\n" + credits
    fig.text(0.06, 0.035, credits, fontsize=7, color=P["MUTED"], va="top")

    buf = io.BytesIO()
    fig.savefig(buf, format=fmt, dpi=110 if fmt == "png" else None, facecolor=P["GROUND"])
    plt.close(fig)
    return buf.getvalue()


def _event_for(events, date_after):
    drops = [e for e in events if e.is_drop]
    if not drops:
        return None
    if not date_after:
        return min(drops, key=lambda e: e.delta_db)
    day = np.datetime64(str(date_after)[:10], "D")
    return min(drops, key=lambda e: abs((e.end - day) / np.timedelta64(1, "D")))


def _month(d) -> str:
    return f"{pd.Timestamp(d):%b %Y}" if d else "–"


def _verdict_lines(verdicts) -> List[str]:
    """Counts per verdict and the evidence used; no names."""
    counting = [r for r in verdicts if r.source == "user" and r.counts]
    if not counting:
        return ["None recorded yet."]
    out = []
    for key, label in validation.VERDICTS.items():
        rs = [r for r in counting if r.verdict == key]
        if rs:
            ev = sorted({validation.EVIDENCE[e] for r in rs for e in r.evidence})
            out.append(f"{label}: {len(rs)}" + (f" (evidence: {', '.join(ev)})" if ev else ""))
    return out


def _drop_map(ax, cube, mag, c, resolution, cache_dir=None, P=LIGHT):
    """The change on an OpenStreetMap base: its outline, and inside it only, how far
    the signal dropped (see-through, so the streets stay readable)."""
    from matplotlib.collections import LineCollection, PolyCollection
    from pyproj import Transformer

    cells = [tuple(x) for x in (c.get("cells") or [(c["row"], c["col"])])]
    tx = Transformer.from_crs(cube.attrs["crs"], "EPSG:3857", always_xy=True)
    xs = np.asarray(cube["x"].values, dtype="float64")
    ys = np.asarray(cube["y"].values, dtype="float64")
    h = resolution / 2

    def corners(r, k):      # north-west, north-east, south-east, south-west
        x, y = xs[k], ys[r]
        return np.column_stack(tx.transform([x - h, x + h, x + h, x - h], [y + h, y + h, y - h, y - h]))

    quads = {rk: corners(*rk) for rk in cells}
    pts = np.vstack(list(quads.values()))
    (x0, y0), (x1, y1) = pts.min(0), pts.max(0)
    box = ax.get_position()
    fw, fh = ax.figure.get_size_inches()
    aspect = (box.width * fw) / (box.height * fh)
    half_h = max((y1 - y0) / 2, (x1 - x0) / 2 / aspect) * 1.35 + 250
    cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
    west, east, south, north = cx - half_h * aspect, cx + half_h * aspect, cy - half_h, cy + half_h

    ax.set_facecolor(P["MAPGROUND"])
    tiles = (basemap.osm((west, south, east, north), cache_dir, dark=P is DARK)
             if cache_dir is not None else None)
    if tiles is not None:
        img, (l, b, r, t) = tiles
        ax.imshow(img, extent=(l, r, b, t), interpolation="bilinear", zorder=0)
    # Shaded against the change's own weakest and strongest cells.
    vals = np.nan_to_num(np.array([mag[rk] for rk in quads], dtype="float64"))
    lo, span = vals.min(), max(float(np.ptp(vals)), 1e-6)
    red = matplotlib.colors.to_rgb("#e8412c")
    ax.add_collection(PolyCollection(
        list(quads.values()), zorder=1, linewidths=0, antialiaseds=False,
        facecolors=[red + (0.25 + 0.55 * (v - lo) / span,) for v in vals]))
    # Outline: a cell's side is drawn where its neighbour there isn't part of the change.
    inside = set(cells)
    edges = [(q[i], q[(i + 1) % 4]) for (r, k), q in quads.items()
             for i, (dr, dk) in enumerate(((-1, 0), (0, 1), (1, 0), (0, -1))) if (r + dr, k + dk) not in inside]
    ax.add_collection(LineCollection(edges, colors=P["HALO"], linewidths=3.4, capstyle="round", zorder=2))
    ax.add_collection(LineCollection(edges, colors=P["OUTLINE"], linewidths=1.7, capstyle="round", zorder=3))
    ax.set_xlim(west, east); ax.set_ylim(south, north)
    ax.set_aspect("equal")
    ax.set_xticks([]); ax.set_yticks([])
    for s in ax.spines.values():
        s.set_color(P["LINE"])
    ax.set_title("The change, darker red where the drop is stronger", fontsize=8, color=P["INK"])
    # Web Mercator metres are stretched by 1/cos(latitude).
    km = (east - west) * np.cos(np.radians(float(c["lat"]))) / 1000
    ax.set_xlabel(f"about {km:.1f} km across · north up" + (" · © OpenStreetMap" if tiles is not None else ""),
                  fontsize=7, color=P["MUTED"])


def _signal_chart(ax, sig, events, c, min_change, P=LIGHT):
    x = [pd.Timestamp(d) for d in sig.dates]
    if sig.band:
        ax.axhspan(*sig.band, color=P["BAND"], alpha=0.16, lw=0)
        ax.text(0.005, 0.97, "normal ups and downs", transform=ax.transAxes, fontsize=7,
                color=P["MUTED"], va="top")
    ax.axhline(100, ls=":", lw=0.8, color=P["MUTED"])
    for e in events:
        if e.is_drop:
            ax.axvspan(pd.Timestamp(e.start), pd.Timestamp(e.end), color=P["SPAN"], alpha=P["SPAN_ALPHA"], lw=0)
    ax.plot(x, sig.pct, ".", ms=3, color=P["PASS"], label="Each satellite pass")
    ax.plot(x, sig.trend, "-", lw=1.8, color=P["TREND"], label="Overall trend")
    if c.get("date_after") and len(x):
        level = float(findings.to_pct(-abs(float(c["drop_db"]))))
        ax.plot([pd.Timestamp(c["date_after"]), max(x)], [level, level], ":", lw=1.6,
                color=P["DROP"], label=f"Drop in table (−{abs(float(c['drop_db'])):.1f} dB)")
    # Leave out the odd extreme pass (a ship, a wet roof) so the trend stays readable.
    pct = np.asarray(sig.pct, dtype="float64")
    top = max(150.0, float(np.nanpercentile(pct, 98)) * 1.15) if len(pct) else 150.0
    ax.set_ylim(0, top)
    ax.yaxis.set_major_formatter(matplotlib.ticker.FuncFormatter(lambda v, _: f"{v:.0f}%"))
    ax.set_ylabel("Radar reflection\n(% of usual)", fontsize=8)
    ax.set_facecolor(P["GROUND"])
    ax.yaxis.label.set_color(P["MUTED"])
    ax.tick_params(labelsize=7, colors=P["MUTED"])
    for s in ("left", "bottom"):
        ax.spines[s].set_color(P["LINE"])
    ax.set_title("Radar signal over time", fontsize=9, color=P["INK"], loc="left")
    ax.xaxis.set_major_formatter(matplotlib.dates.DateFormatter("%b %Y"))
    ax.legend(fontsize=7, loc="upper center", bbox_to_anchor=(0.5, -0.12), frameon=False,
              ncol=3, labelcolor=P["INK"])
    for s in ("top", "right"):
        ax.spines[s].set_visible(False)


def _photos(fig, photos, P=LIGHT):
    for i, side in enumerate(("before", "after")):
        cands = photos[side].get("candidates", [])
        ax = fig.add_axes([0.06 + i * 0.46, 0.115, 0.42, 0.21])   # titles end ~0.34
        ax.set_xticks([]); ax.set_yticks([])
        ax.set_facecolor(P["DEEP"])
        for s in ax.spines.values():
            s.set_color(P["LINE"])
        if not cands:
            ax.text(0.5, 0.5, f"No clear {side} photo found", ha="center", va="center",
                    fontsize=8, color=P["MUTED"], transform=ax.transAxes)
            continue
        cand = cands[photos.get(f"{side}_idx", 0) if photos.get(f"{side}_idx", 0) < len(cands)
                     else 0]
        ax.imshow(np.asarray(cand["rgb"]))
        ax.set_title(f"{side.capitalize()}: Sentinel-2, {cand['date']} "
                     f"({cand['cloud'] * 100:.0f}% cloud)", fontsize=8, color=P["INK"])
