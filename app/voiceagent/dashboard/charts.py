"""Server-side SVG charts (the dashboard runs no JavaScript).

Colours follow a validated palette: series 1 brand violet #4a3aff, series 2 orange #f47230
(adjacent colour-blind ΔE 35.1). Orange is below 3:1 on white, so every chart that uses it
also prints its numbers (cap labels and a table view). Status colours are only used with labels.
"""
from __future__ import annotations

import datetime as dt
import math

SERIES = ["#4a3aff", "#f47230"]
STATUS = {"good": "#0aac23", "warning": "#fbb315", "serious": "#f18a59", "critical": "#dc3c3d"}
NEUTRAL = "#d0d5dd"


def _nice_step(top: float, ticks: int = 4) -> int:
    raw = max(top, 1) / ticks
    mag = 10 ** math.floor(math.log10(raw))
    for f in (1, 2, 2.5, 5, 10):
        if f * mag >= raw:
            return max(1, math.ceil(f * mag))
    return max(1, math.ceil(10 * mag))


def _top_rounded(x, y, w, h, r=4.0) -> str:
    """Column with a rounded data end (top) and a square baseline."""
    r = min(r, h, w / 2)
    return (f"M{x:.1f},{y + h:.1f} V{y + r:.1f} Q{x:.1f},{y:.1f} {x + r:.1f},{y:.1f} "
            f"H{x + w - r:.1f} Q{x + w:.1f},{y:.1f} {x + w:.1f},{y + r:.1f} V{y + h:.1f} Z")


def _right_rounded(x, y, w, h, r=4.0) -> str:
    """Bar with a rounded data end (right) and a square baseline (left)."""
    r = min(r, w, h / 2)
    return (f"M{x:.1f},{y:.1f} H{x + w - r:.1f} Q{x + w:.1f},{y:.1f} {x + w:.1f},{y + r:.1f} "
            f"V{y + h - r:.1f} Q{x + w:.1f},{y + h:.1f} {x + w - r:.1f},{y + h:.1f} H{x:.1f} Z")


def week_columns(days: list[dict]) -> dict:
    """Stacked columns per day: incoming (series 1) at the base, outgoing (series 2) on top.
    days: [{"date": date, "inbound": int, "outbound": int}, ...]"""
    W, H, left, right, top, bottom = 640, 230, 36, 8, 22, 30
    plot_w, plot_h = W - left - right, H - top - bottom
    totals = [d["inbound"] + d["outbound"] for d in days]
    step = _nice_step(max(totals or [0]))
    y_max = step * 4
    band = plot_w / max(len(days), 1)
    bar_w = min(24.0, band * 0.5)
    scale = plot_h / y_max
    ticks = [{"y": top + plot_h - v * scale, "label": f"{v:,}"} for v in range(0, y_max + 1, step)]
    cols = []
    for i, d in enumerate(days):
        x = left + band * i + (band - bar_w) / 2
        base = top + plot_h
        segs = []
        parts = [("Incoming", d["inbound"], SERIES[0]), ("Outgoing", d["outbound"], SERIES[1])]
        drawn = [p for p in parts if p[1] > 0]
        y = base
        for j, (name, value, color) in enumerate(drawn):
            h = max(value * scale, 1.0)
            if j > 0:                    # 2px surface gap between stacked segments
                y -= 2
            seg_top = y - h
            is_top = j == len(drawn) - 1
            path = (_top_rounded(x, seg_top, bar_w, h) if is_top else
                    f"M{x:.1f},{y:.1f} V{seg_top:.1f} H{x + bar_w:.1f} V{y:.1f} Z")
            segs.append({"path": path, "color": color, "title": f"{name}: {value}"})
            y = seg_top
        label = d["date"].strftime("%a")
        cols.append({"segs": segs, "total": totals[i], "cx": x + bar_w / 2, "cap_y": y - 6,
                     "label": label, "day": d["date"].strftime("%d %b"),
                     "title": f"{d['date'].strftime('%A %d %B')}: {d['inbound']} incoming, "
                              f"{d['outbound']} outgoing"})
    return {"w": W, "h": H, "left": left, "right": W - right, "base": top + plot_h,
            "label_y": H - 10, "ticks": ticks, "cols": cols, "empty": sum(totals) == 0,
            "series": [("Incoming", SERIES[0]), ("Outgoing", SERIES[1])]}


def hbars(rows: list[tuple[str, int]]) -> dict:
    """One-series horizontal bars (label left, value at the tip)."""
    # Sized for the narrow side card (~340px) so the SVG draws close to 1:1 and text stays readable.
    W, label_w, row_h, bar_h, value_w = 300, 122, 42, 16, 30
    plot_w = W - label_w - value_w
    top = max((v for _, v in rows), default=0) or 1
    out = []
    for i, (label, value) in enumerate(rows):
        y = i * row_h + (row_h - bar_h) / 2
        w = value / top * plot_w
        out.append({"label": label, "value": value, "text_y": i * row_h + row_h / 2 + 5,
                    "path": _right_rounded(label_w, y, w, bar_h) if value else "",
                    "value_x": label_w + w + 8})
    return {"w": W, "h": max(len(rows), 1) * row_h, "rows": out, "label_w": label_w,
            "color": SERIES[0]}


CONTACT_COLORS = {
    "done": STATUS["good"], "answered": SERIES[0], "calling": SERIES[0], "pending": NEUTRAL,
    "no_answer": STATUS["warning"], "do_not_call": STATUS["serious"], "failed": STATUS["critical"],
}
CONTACT_ORDER = ["done", "answered", "calling", "pending", "no_answer", "do_not_call", "failed"]


def segmented(counts: dict[str, int], width: int = 600) -> dict:
    """Thin 8px segmented bar of campaign contact states, 2px gaps, rounded ends."""
    total = sum(counts.values())
    parts, x = [], 0.0
    present = [k for k in CONTACT_ORDER if counts.get(k)]
    gaps = 2 * max(len(present) - 1, 0)
    for k in present:
        w = counts[k] / total * (width - gaps)
        parts.append({"key": k, "x": x, "w": w, "color": CONTACT_COLORS[k], "n": counts[k]})
        x += w + 2
    return {"w": width, "parts": parts, "total": total}


def last_days(rows, today: dt.date, n: int = 7) -> list[dict]:
    by_day = {r["day"]: r for r in rows}
    out = []
    for i in range(n - 1, -1, -1):
        d = today - dt.timedelta(days=i)
        r = by_day.get(d)
        out.append({"date": d, "inbound": r["inbound"] if r else 0, "outbound": r["outbound"] if r else 0})
    return out
