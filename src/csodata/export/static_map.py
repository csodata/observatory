"""Render unclustered static live map PNGs and Open Graph social share card.

Follows docs/design/data-visualisation.md layer draw order:
1. Sea background
2. UK/Ireland land silhouette (Natural Earth 50m public domain)
3. Modelled river reaches & coastal plume puffs (low opacity, modelled ramp only)
4. Observed not_discharging monitors (neutral grey-blue, never green/teal)
5. Observed offline monitors (hollow purple ring)
6. Observed recent_48h monitors (amber)
7. Observed discharging monitors (largest, red with subtle halo)
"""

from __future__ import annotations

import json
import math
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

from PIL import Image, ImageDraw, ImageFont

UK_TZ = ZoneInfo("Europe/London")
COASTLINE_ASSET = Path(__file__).parent / "assets" / "uk_coastline.geojson"

# Default UK bounding box covering England, Wales, Scotland, and Northern Ireland
DEFAULT_BBOX = (-8.25, 49.7, 2.05, 59.1)  # min_lon, min_lat, max_lon, max_lat


@dataclass(frozen=True)
class MapPalette:
    sea: tuple[int, int, int]
    land_uk: tuple[int, int, int]
    land_ctx: tuple[int, int, int]
    coast_uk: tuple[int, int, int]
    coast_ctx: tuple[int, int, int]
    model_stops: tuple[tuple[int, int, int], ...]
    idle: tuple[int, int, int]
    offline: tuple[int, int, int]
    offline_fill: tuple[int, int, int]
    recent: tuple[int, int, int]
    discharging: tuple[int, int, int]
    discharging_halo: tuple[int, int, int]
    text: tuple[int, int, int]
    muted: tuple[int, int, int]
    panel_bg: tuple[int, int, int, int]
    panel_border: tuple[int, int, int, int]
    accent: tuple[int, int, int]


DARK_PALETTE = MapPalette(
    sea=(11, 18, 32),
    land_uk=(24, 37, 59),
    land_ctx=(16, 26, 44),
    coast_uk=(52, 74, 108),
    coast_ctx=(35, 50, 76),
    model_stops=((14, 165, 233), (56, 189, 248), (99, 102, 241), (232, 121, 249)),
    idle=(100, 116, 139),
    offline=(168, 85, 247),
    offline_fill=(11, 18, 32),
    recent=(245, 158, 11),
    discharging=(239, 68, 68),
    discharging_halo=(254, 226, 226),
    text=(230, 237, 247),
    muted=(147, 164, 191),
    panel_bg=(18, 28, 46, 220),
    panel_border=(39, 55, 84, 255),
    accent=(56, 189, 248),
)

LIGHT_PALETTE = MapPalette(
    sea=(218, 231, 244),
    land_uk=(250, 252, 255),
    land_ctx=(237, 242, 248),
    coast_uk=(148, 163, 184),
    coast_ctx=(190, 203, 218),
    model_stops=((2, 132, 199), (3, 105, 161), (67, 56, 202), (162, 28, 175)),
    idle=(148, 163, 184),
    offline=(126, 34, 206),
    offline_fill=(255, 255, 255),
    recent=(217, 119, 6),
    discharging=(220, 38, 38),
    discharging_halo=(127, 29, 29),
    text=(15, 23, 42),
    muted=(71, 85, 105),
    panel_bg=(255, 255, 255, 228),
    panel_border=(208, 219, 232, 255),
    accent=(2, 132, 199),
)


def _merc_y(lat_deg: float) -> float:
    clamped = max(-85.0, min(85.0, lat_deg))
    rad = math.radians(clamped)
    return math.log(math.tan(math.pi / 4.0 + rad / 2.0))


def _load_font(size: int, bold: bool = False) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    candidates = (
        [
            "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
            "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf",
            "/System/Library/Fonts/Supplemental/Arial Bold.ttf",
            "/System/Library/Fonts/Helvetica.ttc",
        ]
        if bold
        else [
            "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
            "/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf",
            "/System/Library/Fonts/Supplemental/Arial.ttf",
            "/System/Library/Fonts/Helvetica.ttc",
        ]
    )
    for path in candidates:
        p = Path(path)
        if p.exists():
            try:
                return ImageFont.truetype(str(p), size=size)
            except OSError:
                continue
    try:
        return ImageFont.load_default(size=size)
    except TypeError:
        return ImageFont.load_default()


def _format_uk_timestamp(iso: str | None) -> str:
    if not iso:
        return "Latest snapshot"
    try:
        dt = datetime.fromisoformat(iso.replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=UK_TZ)
        local = dt.astimezone(UK_TZ)
        return local.strftime("%-d %b %Y, %H:%M %Z")
    except ValueError:
        return iso


def _lerp_model_color(norm: float, stops: tuple[tuple[int, int, int], ...]) -> tuple[int, int, int]:
    t = max(0.0, min(1.0, norm))
    scaled = t * (len(stops) - 1)
    idx = min(len(stops) - 2, int(scaled))
    frac = scaled - idx
    c0, c1 = stops[idx], stops[idx + 1]
    return (
        int(c0[0] + (c1[0] - c0[0]) * frac),
        int(c0[1] + (c1[1] - c0[1]) * frac),
        int(c0[2] + (c1[2] - c0[2]) * frac),
    )


class _Projector:
    def __init__(
        self,
        width: int,
        height: int,
        bbox: tuple[float, float, float, float] = DEFAULT_BBOX,
        pad_px: int = 24,
    ) -> None:
        min_lon, min_lat, max_lon, max_lat = bbox
        self.min_x = math.radians(min_lon)
        self.max_x = math.radians(max_lon)
        self.min_y = _merc_y(min_lat)
        self.max_y = _merc_y(max_lat)
        span_x = self.max_x - self.min_x
        span_y = self.max_y - self.min_y
        avail_w = max(1, width - pad_px * 2)
        avail_h = max(1, height - pad_px * 2)
        self.scale = min(avail_w / span_x, avail_h / span_y)
        draw_w = span_x * self.scale
        draw_h = span_y * self.scale
        self.off_x = (width - draw_w) / 2.0
        self.off_y = (height - draw_h) / 2.0

    def __call__(self, lon: float, lat: float) -> tuple[float, float]:
        x = self.off_x + (math.radians(lon) - self.min_x) * self.scale
        y = self.off_y + (self.max_y - _merc_y(lat)) * self.scale
        return x, y


def _render_map_canvas(
    width: int,
    height: int,
    palette: MapPalette,
    outfalls_geojson: dict[str, Any],
    coastline_geojson: dict[str, Any] | None,
    rivers_geojson: dict[str, Any] | None = None,
    timeline_data: dict[str, Any] | None = None,
    supersample: int = 2,
    pad_px: int = 24,
    draw_legend: bool = False,
) -> Image.Image:
    sw, sh = width * supersample, height * supersample
    base = Image.new("RGBA", (sw, sh), (*palette.sea, 255))
    draw = ImageDraw.Draw(base, "RGBA")
    proj = _Projector(sw, sh, DEFAULT_BBOX, pad_px=pad_px * supersample)

    # 1. Land silhouette (Ireland/Isle of Man slightly muted behind UK)
    if coastline_geojson:
        features = coastline_geojson.get("features", [])
        # Draw context islands first, then GBR
        ordered = sorted(features, key=lambda f: 1 if f.get("properties", {}).get("iso") == "GBR" else 0)
        for feat in ordered:
            is_uk = feat.get("properties", {}).get("iso") == "GBR"
            fill = palette.land_uk if is_uk else palette.land_ctx
            stroke = palette.coast_uk if is_uk else palette.coast_ctx
            geom = feat.get("geometry", {})
            gtype = geom.get("type")
            coords = geom.get("coordinates", [])
            polys = [coords] if gtype == "Polygon" else (coords if gtype == "MultiPolygon" else [])
            for poly in polys:
                if not poly:
                    continue
                outer = [proj(lon, lat) for lon, lat in poly[0]]
                if len(outer) >= 3:
                    draw.polygon(outer, fill=(*fill, 255), outline=(*stroke, 255), width=max(1, supersample))
                # Carve inner rings (lakes) using sea color
                for hole in poly[1:]:
                    hole_pts = [proj(lon, lat) for lon, lat in hole]
                    if len(hole_pts) >= 3:
                        draw.polygon(hole_pts, fill=(*palette.sea, 255))

    # 2. Modelled rivers (latest timeline frame if available, underneath all observed points)
    if rivers_geojson:
        reach_intensity: dict[Any, float] = {}
        if timeline_data and timeline_data.get("reach_frames"):
            last_frame = timeline_data["reach_frames"][-1] or []
            for row in last_frame:
                if len(row) >= 3:
                    fid = row[0]
                    pers = float(row[2])
                    norm = min(1.0, pers / 3.0)
                    if norm > 0.03:
                        reach_intensity[fid] = norm

        r_overlay = Image.new("RGBA", (sw, sh), (0, 0, 0, 0))
        r_draw = ImageDraw.Draw(r_overlay, "RGBA")
        for feat in rivers_geojson.get("features", []):
            fid = feat.get("id")
            norm = reach_intensity.get(fid, 0.0)
            if norm <= 0.0:
                continue
            geom = feat.get("geometry", {})
            gtype = geom.get("type")
            coords = geom.get("coordinates", [])
            lines = [coords] if gtype == "LineString" else (coords if gtype == "MultiLineString" else [])
            col = _lerp_model_color(norm, palette.model_stops)
            alpha = int(75 + norm * 115)
            lw = max(supersample, int((1.0 + norm * 1.4) * supersample))
            for line in lines:
                pts = [proj(lon, lat) for lon, lat in line]
                if len(pts) >= 2:
                    r_draw.line(pts, fill=(*col, alpha), width=lw, joint="curve")
        base.alpha_composite(r_overlay)

    # 3. Modelled coastal plumes (latest timeline frame, translucent soft discs)
    if timeline_data and timeline_data.get("puff_frames"):
        p_overlay = Image.new("RGBA", (sw, sh), (0, 0, 0, 0))
        p_draw = ImageDraw.Draw(p_overlay, "RGBA")
        puffs = timeline_data["puff_frames"][-1] or []
        max_log = math.log10(1.0 + 12.0 * 4.0)
        for puff in puffs:
            if len(puff) < 5:
                continue
            lon, lat, sigma_m, _bact, pers = (
                float(puff[0]),
                float(puff[1]),
                float(puff[2]),
                float(puff[3]),
                float(puff[4]),
            )
            if pers < 0.04:
                continue
            norm = min(1.0, math.log10(1.0 + pers * 4.0) / max_log)
            px, py = proj(lon, lat)
            rad = max(2.2 * supersample, min(11.0 * supersample, (sigma_m / 900.0) * supersample))
            col = _lerp_model_color(norm, palette.model_stops)
            # Soft double-ring glow
            p_draw.ellipse(
                (px - rad, py - rad, px + rad, py + rad),
                fill=(*col, int(22 + norm * 38)),
            )
            inner = rad * 0.52
            p_draw.ellipse(
                (px - inner, py - inner, px + inner, py + inner),
                fill=(*col, int(48 + norm * 70)),
            )
        base.alpha_composite(p_overlay)

    # 4. Partition observed monitors in strict draw order
    idle_pts: list[tuple[float, float]] = []
    offline_pts: list[tuple[float, float]] = []
    recent_pts: list[tuple[float, float]] = []
    discharging_pts: list[tuple[float, float]] = []

    for feat in outfalls_geojson.get("features", []):
        geom = feat.get("geometry") or {}
        coords = geom.get("coordinates")
        if not coords or len(coords) < 2:
            continue
        lon, lat = float(coords[0]), float(coords[1])
        px, py = proj(lon, lat)
        if px < -10 or py < -10 or px > sw + 10 or py > sh + 10:
            continue
        state = (feat.get("properties") or {}).get("s")
        if state == "discharging":
            discharging_pts.append((px, py))
        elif state == "recent_48h":
            recent_pts.append((px, py))
        elif state == "offline":
            offline_pts.append((px, py))
        else:
            idle_pts.append((px, py))

    o_draw = ImageDraw.Draw(base, "RGBA")

    # Not discharging: smallest, neutral slate (never green/teal)
    r_idle = max(1.0, 1.05 * supersample)
    idle_col = (*palette.idle, 130)
    for px, py in idle_pts:
        o_draw.ellipse((px - r_idle, py - r_idle, px + r_idle, py + r_idle), fill=idle_col)

    # Offline: hollow purple ring
    r_off = 2.05 * supersample
    off_w = max(1, int(0.9 * supersample))
    for px, py in offline_pts:
        o_draw.ellipse(
            (px - r_off, py - r_off, px + r_off, py + r_off),
            fill=(*palette.offline_fill, 230),
            outline=(*palette.offline, 235),
            width=off_w,
        )

    # Recent <=48 h: amber filled
    r_rec = 1.8 * supersample
    rec_col = (*palette.recent, 225)
    for px, py in recent_pts:
        o_draw.ellipse((px - r_rec, py - r_rec, px + r_rec, py + r_rec), fill=rec_col)

    # Discharging: largest, red with subtle halo on top of everything
    r_halo = 3.6 * supersample
    r_act = 2.1 * supersample
    for px, py in discharging_pts:
        o_draw.ellipse(
            (px - r_halo, py - r_halo, px + r_halo, py + r_halo),
            fill=(*palette.discharging, 48),
        )
    for px, py in discharging_pts:
        o_draw.ellipse(
            (px - r_act, py - r_act, px + r_act, py + r_act),
            fill=(*palette.discharging, 245),
            outline=(*palette.discharging_halo, 115),
            width=max(1, int(0.55 * supersample)),
        )

    if draw_legend:
        _draw_compact_legend(base, palette, supersample)

    return base.resize((width, height), Image.Resampling.LANCZOS).convert("RGB")


def _draw_compact_legend(img: Image.Image, palette: MapPalette, s: int) -> None:
    draw = ImageDraw.Draw(img, "RGBA")
    font = _load_font(12 * s, bold=False)
    items: list[tuple[str, str]] = [
        ("discharging", "Discharging"),
        ("recent", "Recent ≤48 h"),
        ("offline", "Offline"),
        ("idle", "Not discharging"),
        ("model", "Model est. (72 h)"),
    ]
    pad_x = 11 * s
    pad_y = 8 * s
    row_h = 19 * s
    box_w = 148 * s
    box_h = pad_y * 2 + row_h * len(items)
    x0 = img.width - box_w - 14 * s
    y0 = 14 * s
    draw.rounded_rectangle(
        (x0, y0, x0 + box_w, y0 + box_h),
        radius=8 * s,
        fill=palette.panel_bg,
        outline=palette.panel_border,
        width=max(1, s),
    )
    for i, (kind, label) in enumerate(items):
        cy = y0 + pad_y + i * row_h + row_h // 2
        cx = x0 + pad_x + 5 * s
        r = 4 * s
        if kind == "discharging":
            draw.ellipse((cx - r, cy - r, cx + r, cy + r), fill=(*palette.discharging, 255))
        elif kind == "recent":
            draw.ellipse((cx - r, cy - r, cx + r, cy + r), fill=(*palette.recent, 255))
        elif kind == "offline":
            draw.ellipse(
                (cx - r, cy - r, cx + r, cy + r),
                fill=(*palette.offline_fill, 255),
                outline=(*palette.offline, 255),
                width=max(1, int(1.5 * s)),
            )
        elif kind == "idle":
            draw.ellipse((cx - r + s, cy - r + s, cx + r - s, cy + r - s), fill=(*palette.idle, 220))
        elif kind == "model":
            # Mini ramp bar
            draw.rounded_rectangle(
                (cx - r, cy - 2 * s, cx + r + 2 * s, cy + 2 * s),
                radius=2 * s,
                fill=(*palette.model_stops[2], 230),
            )
        draw.text((cx + 12 * s, cy), label, font=font, fill=(*palette.text, 255), anchor="lm")


def _render_og_card(
    map_img: Image.Image,
    summary_stats: dict[str, Any],
    palette: MapPalette = DARK_PALETTE,
) -> Image.Image:
    w, h = 1200, 630
    card = Image.new("RGB", (w, h), palette.sea)
    draw = ImageDraw.Draw(card, "RGBA")

    # Right-side unclustered live UK map (blends seamlessly into card sea background)
    map_box_w = 520
    map_box_h = 590
    map_x = w - map_box_w - 28
    map_y = (h - map_box_h) // 2

    fitted = map_img.copy()
    fitted.thumbnail((map_box_w, map_box_h), Image.Resampling.LANCZOS)
    fx = map_x + (map_box_w - fitted.width) // 2
    fy = map_y + (map_box_h - fitted.height) // 2
    card.paste(fitted, (fx, fy))

    # Left editorial typography
    lx = 56
    f_eyebrow = _load_font(18, bold=True)
    f_title = _load_font(44, bold=True)
    f_sub = _load_font(20, bold=False)
    f_stat_val = _load_font(38, bold=True)
    f_stat_lbl = _load_font(16, bold=False)
    f_foot = _load_font(16, bold=False)

    # Brand dot + label
    draw.ellipse((lx, 56, lx + 14, 70), fill=palette.accent)
    draw.text((lx + 24, 63), "csodata.github.io/observatory", font=f_eyebrow, fill=palette.accent, anchor="lm")

    # Title
    draw.text((lx, 108), "UK Storm Overflow", font=f_title, fill=palette.text)
    draw.text((lx, 158), "Observatory", font=f_title, fill=palette.text)

    # Scope line
    total = int(summary_stats.get("total_monitors") or 0)
    n_cos = len(summary_stats.get("companies") or []) or 11
    ts_str = _format_uk_timestamp(summary_stats.get("generated_at_utc"))
    draw.text(
        (lx, 224),
        f"Live snapshot across all {n_cos} UK water companies",
        font=f_sub,
        fill=palette.muted,
    )
    draw.text((lx, 252), f"Observed {ts_str}", font=f_sub, fill=palette.muted)

    # Stat cards (2x2 grid)
    discharging = int(summary_stats.get("total_discharging") or 0)
    recent = int(summary_stats.get("total_recent_48h") or 0)
    offline = int(summary_stats.get("total_offline") or 0)
    not_discharging = max(0, total - discharging - recent - offline)

    stats_grid = [
        (f"{discharging:,}", "Discharging now", palette.discharging),
        (f"{recent:,}", "Recent ≤48 h", palette.recent),
        (f"{not_discharging:,}", "Not discharging", palette.text),
        (f"{offline:,}", "Offline / no data", palette.offline),
    ]
    cw, ch, gx, gy = 270, 96, 20, 18
    sy0 = 310
    for i, (val, lbl, col) in enumerate(stats_grid):
        r, c = divmod(i, 2)
        bx = lx + c * (cw + gx)
        by = sy0 + r * (ch + gy)
        draw.rounded_rectangle(
            (bx, by, bx + cw, by + ch),
            radius=12,
            fill=(18, 28, 46, 255),
            outline=palette.panel_border,
            width=1,
        )
        draw.text((bx + 20, by + 34), val, font=f_stat_val, fill=col, anchor="lm")
        draw.text((bx + 20, by + 70), lbl, font=f_stat_lbl, fill=palette.muted, anchor="lm")

    # Footer caveat (explicit evidence-tier / non-safety note)
    draw.text(
        (lx, h - 58),
        f"{total:,} monitors · Model estimates beneath observed points",
        font=f_foot,
        fill=palette.muted,
    )
    draw.text(
        (lx, h - 34),
        "Not a water-safety verdict · Open methods & raw data",
        font=f_foot,
        fill=palette.muted,
    )

    return card


def render_static_live_maps(out_dir: str | Path = "web/public/data") -> dict[str, str]:
    """Generate live_map_dark.png, live_map_light.png, and og_share.png in out_dir."""
    out = Path(out_dir)
    outfalls_path = out / "uk_outfalls.geojson"
    summary_path = out / "summary_stats.json"
    if not outfalls_path.exists() or not summary_path.exists():
        return {}

    outfalls = json.loads(outfalls_path.read_text(encoding="utf-8"))
    summary = json.loads(summary_path.read_text(encoding="utf-8"))
    coastline = (
        json.loads(COASTLINE_ASSET.read_text(encoding="utf-8")) if COASTLINE_ASSET.exists() else None
    )
    rivers_path = out / "river_network_impacted.geojson"
    rivers = json.loads(rivers_path.read_text(encoding="utf-8")) if rivers_path.exists() else None
    tl_path = out / "transport_timeline.json"
    timeline = json.loads(tl_path.read_text(encoding="utf-8")) if tl_path.exists() else None

    dark_img = _render_map_canvas(
        width=900,
        height=1020,
        palette=DARK_PALETTE,
        outfalls_geojson=outfalls,
        coastline_geojson=coastline,
        rivers_geojson=rivers,
        timeline_data=timeline,
        supersample=2,
        pad_px=20,
        draw_legend=True,
    )
    light_img = _render_map_canvas(
        width=900,
        height=1020,
        palette=LIGHT_PALETTE,
        outfalls_geojson=outfalls,
        coastline_geojson=coastline,
        rivers_geojson=rivers,
        timeline_data=timeline,
        supersample=2,
        pad_px=20,
        draw_legend=True,
    )
    # Clean un-legended dark map for right side of OG card
    og_map = _render_map_canvas(
        width=900,
        height=1020,
        palette=DARK_PALETTE,
        outfalls_geojson=outfalls,
        coastline_geojson=coastline,
        rivers_geojson=rivers,
        timeline_data=timeline,
        supersample=2,
        pad_px=16,
        draw_legend=False,
    )
    og_img = _render_og_card(og_map, summary, DARK_PALETTE)

    dark_path = out / "live_map_dark.png"
    light_path = out / "live_map_light.png"
    og_path = out / "og_share.png"

    dark_img.save(dark_path, format="PNG", optimize=True)
    light_img.save(light_path, format="PNG", optimize=True)
    og_img.save(og_path, format="PNG", optimize=True)

    return {
        "live_map_dark_png": str(dark_path),
        "live_map_light_png": str(light_path),
        "og_share_png": str(og_path),
    }
