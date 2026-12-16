"""
pdf_report.py — Generador de Boletín Familiar estilo Hogwarts (PDF A4 + HTML web responsive).

100% genérico para cualquier familia de la Comunidad de Madrid:
  - Deduce automáticamente el apellido familiar a partir de los alumnos devueltos por Raíces
    (o usa `family_name` si se configura en ~/.config/roble-notas/config.json).
  - Soporta 1, 2, 3 o 4+ hijos con las 4 Casas ilustradas (Gryffindor, Ravenclaw, Hufflepuff, Slytherin).
  - Genera PDF A4 con WeasyPrint + carpeta web HTML responsive con fondo estrellado y descarga del PDF.
"""

from __future__ import annotations

import html
import json
import shutil
from collections import defaultdict
from datetime import datetime
from pathlib import Path
from typing import Any

import weasyprint

ASSETS_DIR = Path(__file__).resolve().parent / "assets"
CONFIG_FILE = Path.home() / ".config" / "roble-notas" / "config.json"

HOUSES: dict[str, dict[str, str]] = {
    "gryffindor": {
        "name": "Casa Gryffindor",
        "short": "Gryffindor",
        "traits": "Coraje, Valentía y Determinación",
        "motto": "«Donde habitan los valientes de corazón»",
        "primary": "#740001",
        "primary_dark": "#490001",
        "primary_mid": "#961419",
        "accent": "#c99626",
        "tint": "#fdf5eb",
        "border": "#b58024",
        "table_head": "#f2dec4",
        "crest_file": "crest_gryffindor.jpg",
    },
    "ravenclaw": {
        "name": "Casa Ravenclaw",
        "short": "Ravenclaw",
        "traits": "Ingenio, Sabiduría y Creatividad",
        "motto": "«Una inteligencia sin límites es el mayor tesoro»",
        "primary": "#0e2a5c",
        "primary_dark": "#081938",
        "primary_mid": "#1b4380",
        "accent": "#c49438",
        "tint": "#f4f7fc",
        "border": "#335c99",
        "table_head": "#dde7f5",
        "crest_file": "crest_ravenclaw.jpg",
    },
    "hufflepuff": {
        "name": "Casa Hufflepuff",
        "short": "Hufflepuff",
        "traits": "Esfuerzo, Lealtad y Constancia",
        "motto": "«Justos, leales y sin temor al trabajo»",
        "primary": "#6e4c0b",
        "primary_dark": "#422c04",
        "primary_mid": "#9c6d14",
        "accent": "#d4a62a",
        "tint": "#fdf9ec",
        "border": "#b58b20",
        "table_head": "#f5e8c0",
        "crest_file": "crest_hufflepuff.jpg",
    },
    "slytherin": {
        "name": "Casa Slytherin",
        "short": "Slytherin",
        "traits": "Ambición, Astucia y Liderazgo",
        "motto": "«Aquellos de gran determinación logran grandes hazañas»",
        "primary": "#144d33",
        "primary_dark": "#0a2c1d",
        "primary_mid": "#1f6b47",
        "accent": "#b99c4c",
        "tint": "#f3faf5",
        "border": "#2d6b4d",
        "table_head": "#d7ecde",
        "crest_file": "crest_slytherin.jpg",
    },
}

DEFAULT_HOUSE_ORDER = ["gryffindor", "ravenclaw", "hufflepuff", "slytherin"]


def _esc(val: Any) -> str:
    return html.escape(str(val or ""))


def _fmt_num(val: float) -> str:
    return f"{val:.2f}".replace(".", ",")


def _parse_date(date_str: str) -> datetime:
    for fmt in ("%d/%m/%Y", "%Y-%m-%d", "%d-%m-%Y"):
        try:
            return datetime.strptime((date_str or "").strip(), fmt)
        except ValueError:
            continue
    return datetime(2099, 1, 1)


def _first_name(full_name: str) -> str:
    if "," in full_name:
        return full_name.split(",", 1)[1].strip()
    return full_name.strip().split()[0]


def _display_name(full_name: str) -> str:
    if "," in full_name:
        surnames, given = [p.strip() for p in full_name.split(",", 1)]
        return f"{given} {surnames}"
    return full_name.strip()


def _infer_family_title(reports: list[Any], cfg: dict[str, Any]) -> str:
    if cfg.get("family_name"):
        return str(cfg["family_name"]).strip()
    surnames = []
    for rep in reports:
        if "," in rep.name:
            surnames.append(rep.name.split(",", 1)[0].strip())
    if surnames:
        # Apellido común o del primer alumno
        return f"Familia {surnames[0]}"
    return "Boletín Familiar"


def _house_for_student(student_name: str, idx: int, cfg: dict[str, Any]) -> dict[str, str]:
    custom_houses: dict[str, str] = cfg.get("houses") or {}
    low = student_name.lower()
    for key, hname in custom_houses.items():
        if key.lower() in low and hname.lower() in HOUSES:
            return HOUSES[hname.lower()]
    return HOUSES[DEFAULT_HOUSE_ORDER[idx % len(DEFAULT_HOUSE_ORDER)]]


def _hogwarts_rank(num: float | None) -> tuple[str, str, str]:
    if num is None:
        return "—", "Pendiente", "rank-neutral"
    if num >= 9.0:
        return "E", "Extraordinario", "rank-e"
    if num >= 7.0:
        return "S", "Supera Expectativas", "rank-s"
    if num >= 5.0:
        return "A", "Aceptable", "rank-a"
    return "I", "Insatisfactorio", "rank-i"


def _bar_color(num: float, house: dict[str, str]) -> str:
    if num >= 9.0:
        return "#1f6b47"
    if num >= 7.0:
        return house["primary_mid"]
    if num >= 5.0:
        return "#b87a14"
    return "#8c1d24"


def _short_subject(subj: str) -> str:
    mapping = {
        "Ciencias de la Naturaleza": "C. Naturaleza",
        "Ciencias Sociales": "C. Sociales",
        "Lengua Castellana y Literatura": "Lengua",
        "Lengua Extranjera (Inglés)": "Inglés",
        "Matemáticas": "Matemáticas",
        "Educación Física": "Ed. Física",
        "Educación Artística: Música y Danza": "Música",
        "Educación Artística: Educación plástica y visual": "Plástica",
        "Educación en Valores Cívicos y Éticos": "Valores",
    }
    return mapping.get(subj, subj[:18] + ("…" if len(subj) > 18 else ""))


def _praise_message(rep: Any, house: dict[str, str]) -> str:
    first = _first_name(rep.name)
    nums_acts = [a for a in rep.activities if a.grade_num is not None]
    if not nums_acts:
        return f"¡Ánimo, {first}! Tu pergamino de {house['short']} está listo para registrar tus primeras pruebas."

    nums = [a.grade_num for a in nums_acts]
    avg_val = sum(nums) / len(nums)
    best = max(nums_acts, key=lambda a: a.grade_num)
    top_cnt = sum(1 for n in nums if n >= 9.0)
    tens = [a for a in nums_acts if a.grade_num >= 9.99]

    best_subj = _short_subject(best.subject)
    pr_word = "prueba" if top_cnt == 1 else "pruebas"
    if avg_val >= 9.0:
        if tens:
            t_subj = _short_subject(tens[0].subject)
            return (
                f"¡Extraordinario, {first}! Sumas {top_cnt} {pr_word} de nivel Extraordinario "
                f"(incluido un 10,00 perfecto en {t_subj}) con una media brillante de {_fmt_num(avg_val)}."
            )
        return (
            f"¡Extraordinario, {first}! Llevas {top_cnt} {pr_word} por encima del 9 y una media "
            f"sobresaliente de {_fmt_num(avg_val)} para {house['short']}."
        )
    if tens:
        t_subj = _short_subject(tens[0].subject)
        return (
            f"¡Bravo, {first}! Has clavado un 10,00 perfecto en {t_subj} ({tens[0].title}) "
            f"y mantienes una estupenda media de {_fmt_num(avg_val)} en {house['short']}."
        )
    if avg_val >= 8.0:
        return (
            f"¡Gran trabajo, {first}! Tu mejor nota es un {_fmt_num(best.grade_num)} en {best_subj} "
            f"y llevas una media magnífica de {_fmt_num(avg_val)}."
        )
    return (
        f"¡Muy buen esfuerzo, {first}! Destaca tu {_fmt_num(best.grade_num)} en {best_subj} "
        f"con una media de {_fmt_num(avg_val)} este trimestre."
    )


def _asset_url(filename: str, web_mode: bool) -> str:
    if web_mode:
        return f"assets/{filename}"
    p = ASSETS_DIR / filename
    return p.as_uri() if p.exists() else ""


def _evolution_chart_svg(activities: list[Any], chart_id: str, house: dict[str, str]) -> tuple[str, str]:
    pts_raw = [a for a in activities if a.grade_num is not None]
    if not pts_raw:
        return '<div class="chart-empty">Sin calificaciones numéricas para trazar la evolución.</div>', "—"

    pts = sorted(
        enumerate(pts_raw),
        key=lambda item: (_parse_date(item[1].start_date or item[1].created_date), item[0]),
    )
    ordered = [item[1] for item in pts]

    W, H = 640, 152
    pad_l, pad_r, pad_t, pad_b = 30, 14, 20, 38
    inner_x_pad = 26
    plot_w = W - pad_l - pad_r
    plot_h = H - pad_t - pad_b

    nums = [a.grade_num for a in ordered if a.grade_num is not None]
    avg_val = sum(nums) / len(nums)
    max_val = max(nums)
    min_val = min(nums)

    y_min = 0.0 if min_val < 5.0 else (4.0 if min_val < 6.0 else 5.0)
    y_max = 10.45

    def x_pos(i: int) -> float:
        usable_w = plot_w - 2 * inner_x_pad
        if len(ordered) == 1:
            return pad_l + plot_w / 2
        return pad_l + inner_x_pad + (usable_w * i) / (len(ordered) - 1)

    def y_pos(val: float) -> float:
        ratio = (val - y_min) / (y_max - y_min)
        return pad_t + plot_h * (1.0 - max(0.0, min(1.0, ratio)))

    y_ticks = [5, 6, 7, 8, 9, 10] if y_min >= 4.0 else [0, 2, 4, 6, 8, 10]
    grid_parts = []
    for tick in y_ticks:
        if tick < y_min:
            continue
        yp = y_pos(float(tick))
        grid_parts.append(
            f'<line x1="{pad_l}" y1="{yp:.1f}" x2="{W - pad_r}" y2="{yp:.1f}" '
            f'stroke="#e0cfa9" stroke-width="0.85" stroke-dasharray="3,3"/>'
            f'<text x="{pad_l - 6}" y="{yp + 3:.1f}" text-anchor="end" '
            f'font-family="Helvetica, Arial, sans-serif" font-size="8.2" fill="#6b5335">{tick}</text>'
        )

    y_avg = y_pos(avg_val)
    avg_line = (
        f'<line x1="{pad_l}" y1="{y_avg:.1f}" x2="{W - pad_r}" y2="{y_avg:.1f}" '
        f'stroke="{house["accent"]}" stroke-width="1.5" stroke-dasharray="6,3"/>'
    )

    coords = [(x_pos(i), y_pos(a.grade_num)) for i, a in enumerate(ordered)]
    line_d = " ".join(f"{'M' if i == 0 else 'L'}{x:.1f},{y:.1f}" for i, (x, y) in enumerate(coords))
    base_y = pad_t + plot_h
    area_d = f"{line_d} L{coords[-1][0]:.1f},{base_y:.1f} L{coords[0][0]:.1f},{base_y:.1f} Z"

    point_parts = []
    n = len(ordered)
    for i, (a, (x, y)) in enumerate(zip(ordered, coords)):
        is_peak = a.grade_num == max_val
        fill_col = "#1f6b47" if a.grade_num >= 9.0 else house["primary_mid"]
        r = 5.0 if is_peak else 3.8
        point_parts.append(
            f'<circle cx="{x:.1f}" cy="{y:.1f}" r="{r}" fill="{fill_col}" stroke="#fdf6e3" stroke-width="1.6"/>'
        )

        prev_v = ordered[i - 1].grade_num if i > 0 else a.grade_num
        next_v = ordered[i + 1].grade_num if i < n - 1 else a.grade_num
        is_dip = (a.grade_num < prev_v and a.grade_num <= next_v) or (a.grade_num <= prev_v and a.grade_num < next_v)
        if y < pad_t + 16:
            lbl_y = y + 14
        elif is_dip and y < base_y - 17:
            lbl_y = y + 14
        else:
            lbl_y = y - 8.5

        star = "★" if is_peak else ""
        point_parts.append(
            f'<text x="{x:.1f}" y="{lbl_y:.1f}" text-anchor="middle" '
            f'font-family="Helvetica, Arial, sans-serif" font-size="8.2" font-weight="bold" fill="#2b1912">'
            f'{star}{_fmt_num(a.grade_num)}</text>'
        )

        raw_d = a.start_date or a.created_date or ""
        short_d = raw_d[:5] if len(raw_d) >= 5 else f"#{i+1}"
        subj_short = _short_subject(a.subject)
        if len(subj_short) > 10:
            subj_short = subj_short[:9] + "."
        stagger = 9 if (n > 10 and i % 2 == 1) else 0
        x_lbl_y1 = base_y + 12 + stagger
        x_lbl_y2 = x_lbl_y1 + 9
        point_parts.append(
            f'<text x="{x:.1f}" y="{x_lbl_y1:.1f}" text-anchor="middle" '
            f'font-family="Helvetica, Arial, sans-serif" font-size="7.4" font-weight="bold" fill="#5c3d1e">{_esc(short_d)}</text>'
            f'<text x="{x:.1f}" y="{x_lbl_y2:.1f}" text-anchor="middle" '
            f'font-family="Helvetica, Arial, sans-serif" font-size="6.9" fill="#7a6244">{_esc(subj_short)}</text>'
        )

    svg = f"""
    <svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {W} {H}" style="width: 100%; height: auto; display: block;">
      <defs>
        <linearGradient id="areaGrad_{chart_id}" x1="0" y1="0" x2="0" y2="1">
          <stop offset="0%" stop-color="{house['primary']}" stop-opacity="0.24"/>
          <stop offset="100%" stop-color="{house['accent']}" stop-opacity="0.02"/>
        </linearGradient>
      </defs>
      <rect x="{pad_l}" y="{pad_t}" width="{plot_w}" height="{plot_h}" fill="#fbf5e6" rx="5" stroke="#dfcda8" stroke-width="0.9"/>
      {"".join(grid_parts)}
      <path d="{area_d}" fill="url(#areaGrad_{chart_id})"/>
      <path d="{line_d}" fill="none" stroke="{house['primary']}" stroke-width="2.3" stroke-linejoin="round" stroke-linecap="round"/>
      {avg_line}
      {"".join(point_parts)}
    </svg>
    """
    return svg, _fmt_num(avg_val)


def _bars_chart_svg(activities: list[Any], house: dict[str, str]) -> str:
    nums_acts = [a for a in activities if a.grade_num is not None]
    if not nums_acts:
        return '<div class="chart-empty">Sin datos numéricos para barras comparativas.</div>'

    nums = [a.grade_num for a in nums_acts]
    avg_val = sum(nums) / len(nums)
    best_act = max(nums_acts, key=lambda a: a.grade_num)
    worst_act = min(nums_acts, key=lambda a: a.grade_num)

    by_subj: dict[str, list[float]] = defaultdict(list)
    for a in nums_acts:
        by_subj[a.subject].append(a.grade_num)

    summary_rows = [
        ("★ Nota más alta", best_act.grade_num, f"{_short_subject(best_act.subject)} · {best_act.title}", "#1f6b47", None, None),
        ("◆ Nota media", avg_val, f"{len(nums_acts)} pruebas evaluadas", house["primary"], None, None),
        ("▼ Nota más baja", worst_act.grade_num, f"{_short_subject(worst_act.subject)} · {worst_act.title}", "#a67119", None, None),
    ]

    subj_rows = []
    for subj, vals in sorted(by_subj.items(), key=lambda kv: -(sum(kv[1]) / len(kv[1]))):
        s_avg = sum(vals) / len(vals)
        lo, hi = min(vals), max(vals)
        rng_txt = f"{len(vals)} pr. ({_fmt_num(lo)}–{_fmt_num(hi)})" if len(vals) > 1 else "1 prueba"
        subj_rows.append((_short_subject(subj), s_avg, rng_txt, _bar_color(s_avg, house), lo, hi))

    W = 640
    label_w = 114
    bar_x = label_w + 8
    bar_max_w = 318
    val_x = bar_x + bar_max_w + 10
    row_h = 18.0
    total_h = int(20 + len(summary_rows) * row_h + 18 + 14 + len(subj_rows) * row_h + 6)

    parts = []
    for mark in (5, 7, 9, 10):
        mx = bar_x + (bar_max_w * mark / 10.0)
        parts.append(
            f'<line x1="{mx:.1f}" y1="15" x2="{mx:.1f}" y2="{total_h - 4}" '
            f'stroke="#e3d3b1" stroke-width="0.8" stroke-dasharray="2,2"/>'
            f'<text x="{mx:.1f}" y="11" text-anchor="middle" font-family="Helvetica, Arial, sans-serif" '
            f'font-size="7.5" fill="#7a6244">{mark}</text>'
        )

    def draw_row(y: float, label: str, val: float, note: str, color: str, lo: float | None, hi: float | None) -> str:
        bw = max(2.0, bar_max_w * min(10.0, max(0.0, val)) / 10.0)
        out = (
            f'<text x="{label_w}" y="{y + 11.5:.1f}" text-anchor="end" '
            f'font-family="Georgia, serif" font-size="8.8" font-weight="bold" fill="#2b1912">{_esc(label)}</text>'
            f'<rect x="{bar_x}" y="{y + 2:.1f}" width="{bar_max_w}" height="11.5" rx="3.5" fill="#efe4ca" stroke="#d8c39b" stroke-width="0.65"/>'
            f'<rect x="{bar_x}" y="{y + 2:.1f}" width="{bw:.1f}" height="11.5" rx="3.5" fill="{color}"/>'
        )
        if lo is not None and hi is not None and hi > lo:
            x_lo = bar_x + bar_max_w * (lo / 10.0)
            x_hi = bar_x + bar_max_w * (hi / 10.0)
            out += (
                f'<line x1="{x_lo:.1f}" y1="{y + 7.7:.1f}" x2="{x_hi:.1f}" y2="{y + 7.7:.1f}" stroke="#f6dca0" stroke-width="1.8"/>'
                f'<circle cx="{x_lo:.1f}" cy="{y + 7.7:.1f}" r="2.3" fill="#2b1912" stroke="#f6dca0" stroke-width="0.8"/>'
                f'<circle cx="{x_hi:.1f}" cy="{y + 7.7:.1f}" r="2.3" fill="#e5c158" stroke="#2b1912" stroke-width="0.7"/>'
            )
        note_short = note if len(note) <= 34 else note[:33] + "…"
        out += (
            f'<text x="{val_x}" y="{y + 11.5:.1f}" font-family="Helvetica, Arial, sans-serif" '
            f'font-size="8.9" font-weight="bold" fill="#2b1912">{_fmt_num(val)}</text>'
            f'<text x="{val_x + 36}" y="{y + 11.5:.1f}" font-family="Helvetica, Arial, sans-serif" '
            f'font-size="7.8" fill="#6b5335">{_esc(note_short)}</text>'
        )
        return out

    y_cur = 16.0
    parts.append(
        f'<text x="4" y="11" font-family="Georgia, serif" font-size="8.3" font-weight="bold" fill="{house["primary"]}">'
        f'EXTREMOS Y MEDIA GLOBAL</text>'
    )
    for row in summary_rows:
        parts.append(draw_row(y_cur, *row))
        y_cur += row_h

    y_cur += 6
    parts.append(f'<line x1="4" y1="{y_cur:.1f}" x2="{W - 4}" y2="{y_cur:.1f}" stroke="#d8c39b" stroke-width="0.85"/>')
    y_cur += 12
    parts.append(
        f'<text x="4" y="{y_cur:.1f}" font-family="Georgia, serif" font-size="8.3" font-weight="bold" fill="{house["primary"]}">'
        f'MEDIA POR ASIGNATURA (con rango mín.–máx.)</text>'
    )
    y_cur += 5
    for row in subj_rows:
        parts.append(draw_row(y_cur, *row))
        y_cur += row_h

    return f"""
    <svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {W} {total_h}" style="width: 100%; height: auto; display: block;">
      {"".join(parts)}
    </svg>
    """


def _mobile_bars_html(activities: list[Any], house: dict[str, str]) -> str:
    """Versión nativa HTML/CSS de barras comparativas para pantallas móviles (100% legible sin zoom)."""
    nums_acts = [a for a in activities if a.grade_num is not None]
    if not nums_acts:
        return '<div class="chart-empty">Sin datos numéricos para barras comparativas.</div>'

    nums = [a.grade_num for a in nums_acts]
    avg_val = sum(nums) / len(nums)
    best_act = max(nums_acts, key=lambda a: a.grade_num)
    worst_act = min(nums_acts, key=lambda a: a.grade_num)

    by_subj: dict[str, list[float]] = defaultdict(list)
    for a in nums_acts:
        by_subj[a.subject].append(a.grade_num)

    def _bar_item(label: str, val: float, meta: str, color: str) -> str:
        pct = int(round(min(10.0, max(0.0, val)) * 10))
        return f"""
        <div class="mbar-item">
          <div class="mbar-top">
            <span class="mbar-lbl">{_esc(label)}</span>
            <span class="mbar-val">{_fmt_num(val)}</span>
          </div>
          <div class="mbar-track"><div class="mbar-fill" style="width:{pct}%; background:{color};"></div></div>
          <div class="mbar-meta">{_esc(meta)}</div>
        </div>
        """

    top_items = [
        _bar_item("★ Nota más alta", best_act.grade_num, f"{_short_subject(best_act.subject)} · {best_act.title}", "#1f6b47"),
        _bar_item("◆ Nota media", avg_val, f"{len(nums_acts)} pruebas evaluadas", house["primary"]),
        _bar_item("▼ Nota más baja", worst_act.grade_num, f"{_short_subject(worst_act.subject)} · {worst_act.title}", "#a67119"),
    ]

    subj_items = []
    for subj, vals in sorted(by_subj.items(), key=lambda kv: -(sum(kv[1]) / len(kv[1]))):
        s_avg = sum(vals) / len(vals)
        lo, hi = min(vals), max(vals)
        meta = f"{len(vals)} pruebas · rango {_fmt_num(lo)}–{_fmt_num(hi)}" if len(vals) > 1 else "1 prueba"
        subj_items.append(_bar_item(_short_subject(subj), s_avg, meta, _bar_color(s_avg, house)))

    return f"""
    <div class="mobile-bars">
      <div class="mbar-sec-title" style="color:{house['primary']};">Extremos y media global</div>
      {"".join(top_items)}
      <div class="mbar-sec-title" style="color:{house['primary']}; margin-top: 10px;">Media por asignatura</div>
      {"".join(subj_items)}
    </div>
    """


def _mobile_activities_html(activities: list[Any], house: dict[str, str]) -> str:
    """Tarjetas limpias por asignatura para ver todas las pruebas en móvil sin recortes ni scroll horizontal."""
    if not activities:
        return '<div class="pending-note">Sin pruebas evaluables registradas todavía en este trimestre.</div>'

    groups: list[tuple[str, str, list[Any]]] = []
    idx_map: dict[str, int] = {}
    for a in activities:
        key = f"{a.subject}||{a.teacher}"
        if key not in idx_map:
            idx_map[key] = len(groups)
            groups.append((a.subject, a.teacher, []))
        groups[idx_map[key]][2].append(a)

    group_blocks = []
    for subj, teacher, items in groups:
        rows = []
        for a in items:
            fecha = a.start_date or a.created_date or "—"
            r_sig, _, r_cls = _hogwarts_rank(a.grade_num)
            new_tag = ' <span class="tag-new">NUEVA</span>' if a.is_new else ""
            upd = f' <span class="prev-grade">(antes {_esc(a.previous_grade)})</span>' if a.previous_grade else ""
            rows.append(f"""
            <div class="mact-row {'row-new' if a.is_new else ''}">
              <div class="mact-info">
                <div class="mact-title">{_esc(a.title)}{new_tag}</div>
                <div class="mact-meta">{_esc(a.category)} · {_esc(fecha)}{upd}</div>
              </div>
              <div class="mact-score">
                <span class="grade-badge {r_cls}">{_esc(a.grade_raw)}</span>
                <span class="timo-chip {r_cls}">{r_sig}</span>
              </div>
            </div>
            """)
        group_blocks.append(f"""
        <div class="mact-group" style="border-left-color: {house['primary']};">
          <div class="mact-group-head" style="background: {house['table_head']}; color: {house['primary_dark']};">
            <strong>{_esc(subj)}</strong>
            {f'<span class="mact-teacher">Prof. {_esc(teacher)}</span>' if teacher else ''}
          </div>
          {"".join(rows)}
        </div>
        """)
    return f'<div class="mobile-act-list">{"".join(group_blocks)}</div>'


def render_html(
    reports: list[Any],
    changes: list[dict[str, Any]],
    cfg: dict[str, Any] | None = None,
    pdf_download_href: str | None = None,
    web_mode: bool = False,
) -> str:
    if cfg is None:
        cfg = json.loads(CONFIG_FILE.read_text(encoding="utf-8")) if CONFIG_FILE.exists() else {}

    now_str = datetime.now().strftime("%d/%m/%Y · %H:%M")
    castle_src = _asset_url("hogwarts_castle_banner.jpg", web_mode)
    family_title = _infer_family_title(reports, cfg)

    first_ev = reports[0].selected_evaluation.get("label", "Evaluación actual") if reports else "Evaluación actual"
    first_year = reports[0].academic_year if reports else ""
    first_school = reports[0].school if reports else "Comunidad de Madrid"

    house_boxes_html = []
    house_names_used: list[str] = []
    all_nums: list[float] = []
    total_top_count = 0
    total_activities = 0

    for idx, rep in enumerate(reports):
        house = _house_for_student(rep.name, idx, cfg)
        house_names_used.append(house["short"])
        crest_src = _asset_url(house["crest_file"], web_mode)
        nums = [a.grade_num for a in rep.activities if a.grade_num is not None]
        all_nums.extend(nums)
        total_activities += len(rep.activities)

        avg_val = (sum(nums) / len(nums)) if nums else None
        max_val = max(nums) if nums else None
        min_val = min(nums) if nums else None
        top_cnt = sum(1 for n in nums if n >= 9.0)
        total_top_count += top_cnt

        sigla, rank_label, rank_cls = _hogwarts_rank(avg_val)
        avg_str = _fmt_num(avg_val) if avg_val is not None else "—"
        max_str = _fmt_num(max_val) if max_val is not None else "—"
        min_str = _fmt_num(min_val) if min_val is not None else "—"
        bar_pct = int(round((avg_val / 10.0) * 100)) if avg_val is not None else 0

        by_subj: dict[str, list[float]] = defaultdict(list)
        for a in rep.activities:
            if a.grade_num is not None:
                by_subj[a.subject].append(a.grade_num)

        mini_bars = []
        for subj, vals in sorted(by_subj.items(), key=lambda kv: -(sum(kv[1]) / len(kv[1]))):
            s_avg = sum(vals) / len(vals)
            pct = int(round((s_avg / 10.0) * 100))
            bcol = _bar_color(s_avg, house)
            mini_bars.append(f"""
            <div class="mbox-bar-row">
              <div class="mbox-bar-lbl">{_esc(_short_subject(subj))}</div>
              <div class="mbox-bar-track"><div class="mbox-bar-fill" style="width:{pct}%; background:{bcol};"></div></div>
              <div class="mbox-bar-num">{_fmt_num(s_avg)}</div>
            </div>
            """)

        praise = _praise_message(rep, house)
        new_cnt = sum(1 for a in rep.activities if a.is_new)
        new_pill = f'<span class="pill-new">+{new_cnt} nueva{"s" if new_cnt != 1 else ""}</span>' if new_cnt else ""

        house_boxes_html.append(f"""
        <div class="house-box" style="border-color: {house['border']}; background: {house['tint']};">
          <div class="house-ribbon" style="background: linear-gradient(135deg, {house['primary_dark']}, {house['primary']} 65%, {house['primary_mid']}); border-bottom-color: {house['accent']};">
            <div class="house-ribbon-name">{_esc(house['name'])}</div>
            <div class="house-ribbon-traits">{_esc(house['traits'])}</div>
          </div>

          <div class="house-box-body">
            <div class="crest-stage">
              <div class="crest-medallion" style="border-color: {house['accent']};">
                {f'<img src="{_esc(crest_src)}" alt="{_esc(house["name"])}" class="crest-img">' if crest_src else ''}
              </div>
              <div class="wax-seal {rank_cls}" style="border-color: {house['accent']};">
                <div class="wax-letter">{sigla}</div>
                <div class="wax-num">{avg_str}</div>
              </div>
            </div>

            <div class="wizard-identity">
              <div class="wizard-name">{_esc(_display_name(rep.name))} {new_pill}</div>
              <div class="wizard-course">{_esc(rep.course)}</div>
              <div class="wizard-rank-pill {rank_cls}">{sigla} · {_esc(rank_label)}</div>
            </div>

            <div class="house-progress-wrap">
              <div class="house-progress-head">
                <span>Progreso del trimestre</span>
                <strong>{avg_str} / 10</strong>
              </div>
              <div class="house-progress-track">
                <div class="house-progress-fill" style="width: {bar_pct}%; background: linear-gradient(90deg, {house['primary']}, {house['accent']});"></div>
              </div>
            </div>

            <div class="house-kpi-grid">
              <div class="hkpi">
                <div class="hkpi-lbl">Media</div>
                <div class="hkpi-val" style="color:{house['primary']};">{avg_str}</div>
              </div>
              <div class="hkpi">
                <div class="hkpi-lbl">Más alta ★</div>
                <div class="hkpi-val" style="color:#165236;">{max_str}</div>
              </div>
              <div class="hkpi">
                <div class="hkpi-lbl">Más baja</div>
                <div class="hkpi-val">{min_str}</div>
              </div>
              <div class="hkpi">
                <div class="hkpi-lbl">Notas ≥ 9</div>
                <div class="hkpi-val" style="color:#8a6209;">{top_cnt} / {len(rep.activities)}</div>
              </div>
            </div>

            <div class="praise-scroll" style="border-left-color: {house['primary']};">
              {_esc(praise)}
            </div>

            <div class="mbox-bars">
              <div class="mbox-bars-title" style="color:{house['primary']};">✦ Medias por asignatura</div>
              {"".join(mini_bars) if mini_bars else '<div class="chart-empty">Sin pruebas registradas aún.</div>'}
            </div>
          </div>

          <div class="house-box-foot" style="border-top-color: {house['accent']}; color: {house['primary']};">
            {_esc(house['motto'])}
          </div>
        </div>
        """)

    # Agrupar cajas de 2 en 2 (soporta 1, 2, 3 o 4+ hijos con simetría perfecta)
    houses_rows_html = []
    for i in range(0, len(house_boxes_html), 2):
        chunk = house_boxes_html[i : i + 2]
        cls = "houses-grid single-box" if len(chunk) == 1 else "houses-grid"
        houses_rows_html.append(f'<div class="{cls}">{"".join(chunk)}</div>')

    fam_avg = _fmt_num(sum(all_nums) / len(all_nums)) if all_nums else "—"
    unique_houses = list(dict.fromkeys(house_names_used))
    if len(unique_houses) > 1:
        houses_join = ", ".join(unique_houses[:-1]) + " y " + unique_houses[-1]
        cup_desc = (
            f"¡Enhorabuena! Entre <strong>{_esc(houses_join)}</strong> lleváis "
            f"<strong>{total_activities} pruebas superadas</strong> y "
            f"<strong>{total_top_count} calificaciones Extraordinarias (≥ 9)</strong>."
        )
    else:
        h_only = unique_houses[0] if unique_houses else "Hogwarts"
        cup_desc = (
            f"¡Gran trimestre en <strong>{_esc(h_only)}</strong>! "
            f"<strong>{total_activities} pruebas superadas</strong> y "
            f"<strong>{total_top_count} calificaciones Extraordinarias (≥ 9)</strong>."
        )

    family_cup_html = f"""
    <div class="family-cup">
      <div class="cup-left">
        <div class="cup-title">✦ Copa de la {_esc(family_title)} · {_esc(first_ev)}</div>
        <div class="cup-desc">{cup_desc}</div>
      </div>
      <div class="cup-stats">
        <div class="cup-stat"><span class="cup-big">{fam_avg}</span><span class="cup-lbl">Media</span></div>
        <div class="cup-stat"><span class="cup-big">{total_top_count} ★</span><span class="cup-lbl">Extraord.</span></div>
        <div class="cup-stat"><span class="cup-big">{total_activities}</span><span class="cup-lbl">Pruebas</span></div>
      </div>
    </div>
    """

    changes_html = ""
    if changes:
        items = []
        for ch in changes:
            if ch["type"] == "new":
                items.append(
                    f'<li><span class="tag-new">NUEVA</span> '
                    f'<strong>{_esc(_display_name(ch["student"]))}</strong> · {_esc(ch["subject"])} — '
                    f'{_esc(ch["title"])}: <strong>{_esc(ch["grade"])}</strong>'
                    f'{" (" + _esc(ch.get("created_date")) + ")" if ch.get("created_date") else ""}</li>'
                )
            else:
                items.append(
                    f'<li><span class="tag-upd">ACTUALIZADA</span> '
                    f'<strong>{_esc(_display_name(ch["student"]))}</strong> · {_esc(ch["subject"])} — '
                    f'{_esc(ch["title"])}: {_esc(ch.get("previous_grade"))} → <strong>{_esc(ch["grade"])}</strong></li>'
                )
        changes_html = f"""
        <div class="owl-box">
          <div class="owl-title">✦ Correo de Lechuzas · Novedades desde la última consulta ({len(changes)})</div>
          <ul>{"".join(items)}</ul>
        </div>
        """

    dossier_pages_html = []
    for idx, rep in enumerate(reports):
        house = _house_for_student(rep.name, idx, cfg)
        crest_src = _asset_url(house["crest_file"], web_mode)
        ev_label = rep.selected_evaluation.get("label", "Evaluación actual")
        close_dates = sorted({a.eval_close_date for a in rep.activities if a.eval_close_date})
        close_note = f" (clausura del trimestre: {close_dates[0]})" if close_dates else ""

        nums = [a.grade_num for a in rep.activities if a.grade_num is not None]
        avg_val = (sum(nums) / len(nums)) if nums else None
        sigla, rank_label, rank_cls = _hogwarts_rank(avg_val)

        evo_svg, avg_str = _evolution_chart_svg(rep.activities, f"st{idx}", house)
        bars_svg = _bars_chart_svg(rep.activities, house)
        mobile_bars_html = _mobile_bars_html(rep.activities, house)
        mobile_acts_html = _mobile_activities_html(rep.activities, house)
        evo_needs_scroll = len([a for a in rep.activities if a.grade_num is not None]) >= 6

        if rep.activities:
            rows_html = []
            prev_subj = None
            for a in rep.activities:
                subj_cell = (
                    f'<strong>{_esc(a.subject)}</strong>'
                    f'<div class="teacher">Prof. {_esc(a.teacher)}</div>'
                    if a.subject != prev_subj
                    else '<span class="same-subj">↳</span>'
                )
                prev_subj = a.subject
                fecha = a.start_date or a.created_date or "—"
                new_tag = ' <span class="tag-new">NUEVA</span>' if a.is_new else ""
                upd_note = (
                    f' <span class="prev-grade">(antes {_esc(a.previous_grade)})</span>'
                    if a.previous_grade
                    else ""
                )
                r_sig, _, r_cls = _hogwarts_rank(a.grade_num)
                rows_html.append(f"""
                <tr class="{'row-new' if a.is_new else ''}">
                  <td>{subj_cell}</td>
                  <td>{_esc(a.title)}{new_tag}</td>
                  <td class="muted">{_esc(a.category)}</td>
                  <td class="center muted">{_esc(fecha)}</td>
                  <td class="center"><span class="grade-badge {r_cls}">{_esc(a.grade_raw)}</span>{upd_note}</td>
                  <td class="center"><span class="timo-chip {r_cls}">{r_sig}</span></td>
                </tr>
                """)
            activities_block = f"""
            <table class="data-table">
              <thead>
                <tr style="background: {house['table_head']};">
                  <th style="width: 33%; border-color: {house['accent']}; color: {house['primary_dark']};">Asignatura / Profesorado</th>
                  <th style="width: 26%; border-color: {house['accent']}; color: {house['primary_dark']};">Prueba Evaluable</th>
                  <th style="width: 12%; border-color: {house['accent']}; color: {house['primary_dark']};">Tipo</th>
                  <th style="width: 12%; border-color: {house['accent']}; color: {house['primary_dark']};" class="center">Fecha</th>
                  <th style="width: 10%; border-color: {house['accent']}; color: {house['primary_dark']};" class="center">Nota</th>
                  <th style="width: 7%; border-color: {house['accent']}; color: {house['primary_dark']};" class="center">T.I.M.O.</th>
                </tr>
              </thead>
              <tbody>
                {"".join(rows_html)}
              </tbody>
            </table>
            """
        else:
            activities_block = '<div class="pending-note">Sin pruebas evaluables registradas todavía en este trimestre.</div>'

        if rep.official_grades:
            og_rows = []
            for g in rep.official_grades:
                r_sig, r_lbl, r_cls = _hogwarts_rank(g.grade_num)
                og_rows.append(f"""
                <tr>
                  <td><strong>{_esc(g.subject)}</strong></td>
                  <td class="center"><span class="grade-badge {r_cls}">{_esc(g.grade_raw)}</span></td>
                  <td class="center"><span class="timo-chip {r_cls}">{r_sig} · {_esc(r_lbl)}</span></td>
                </tr>
                """)
            official_block = f"""
            <h3 style="color: {house['primary']};">✦ Boletín Oficial de Calificaciones · {_esc(ev_label)}</h3>
            <table class="data-table compact">
              <thead>
                <tr style="background: {house['table_head']};">
                  <th style="border-color: {house['accent']};">Asignatura</th>
                  <th style="width: 18%; border-color: {house['accent']};" class="center">Nota Oficial</th>
                  <th style="width: 28%; border-color: {house['accent']};" class="center">Rango T.I.M.O.</th>
                </tr>
              </thead>
              <tbody>{"".join(og_rows)}</tbody>
            </table>
            """
        else:
            official_block = (
                f'<div class="wax-banner" style="border-color: {house["accent"]};">'
                f'<span class="wax-dot" style="background: {house["primary"]};">✦</span> '
                f'<strong>Sello Oficial ({_esc(ev_label)}):</strong> '
                f'pergaminos definitivos aún no publicados en Raíces{_esc(close_note)}.'
                f'</div>'
            )

        obs_block = ""
        if rep.observations:
            obs_items = "".join(
                "<li>" + " · ".join(f"<strong>{_esc(k)}:</strong> {_esc(v)}" for k, v in o.items()) + "</li>"
                for o in rep.observations
            )
            obs_block = f'<h3 style="color: {house["primary"]};">✦ Notas del Claustro de Profesores</h3><ul class="obs-list">{obs_items}</ul>'

        hist_block = ""
        if rep.history:
            by_course: dict[tuple[str, str], list[Any]] = defaultdict(list)
            for h in rep.history:
                if h.grade_raw:
                    by_course[(h.academic_year, h.course)].append(h)
            course_tables = []
            for (yr, crs), hlist in sorted(by_course.items()):
                h_rows = "".join(
                    f'<tr><td>{_esc(h.subject)}</td><td class="center muted">{_esc(h.convocatoria)}</td>'
                    f'<td class="center"><strong>{_esc(h.grade_raw)}</strong></td></tr>'
                    for h in hlist
                )
                course_tables.append(f"""
                <div class="hist-course">
                  <div class="hist-course-title" style="color:{house['primary']};">{_esc(crs)} · Curso {_esc(yr)}</div>
                  <table class="data-table compact"><tbody>{h_rows}</tbody></table>
                </div>
                """)
            if course_tables:
                hist_block = f'<h3 style="color: {house["primary"]};">✦ Archivo de Cursos Anteriores</h3><div class="hist-grid">{"".join(course_tables)}</div>'

        dossier_pages_html.append(f"""
        <div class="parchment-page dossier-page" style="border-color: {house['border']};">
          <div class="dossier-banner" style="background: linear-gradient(135deg, {house['primary_dark']} 0%, {house['primary']} 62%, {house['primary_mid']} 100%); border-color: {house['accent']};">
            <div class="dossier-banner-left">
              <div class="dossier-crest-wrap" style="border-color: {house['accent']};">
                {f'<img src="{_esc(crest_src)}" alt="{_esc(house["name"])}" class="dossier-crest-img">' if crest_src else ''}
              </div>
              <div>
                <div class="banner-kicker">{_esc(house['name'])} · Curso {_esc(rep.academic_year)} · {_esc(ev_label)}</div>
                <h2>{_esc(_display_name(rep.name))}</h2>
                <div class="banner-sub">{_esc(rep.course)} · {_esc(rep.school)} · <em>{_esc(house['motto'])}</em></div>
              </div>
            </div>
            <div class="banner-rank {rank_cls}">
              <div class="banner-rank-title">Nivel Global</div>
              <div class="banner-rank-val">{sigla} · {_esc(rank_label)}</div>
            </div>
          </div>

          <div class="chart-panel" style="border-color: {house['accent']};">
            <div class="chart-head">
              <div class="chart-title" style="color: {house['primary']};">✦ Evolución Cronológica de Calificaciones</div>
              <div class="chart-legend"><span class="dash-sample" style="border-top-color:{house['accent']};"></span> Media: <strong>{avg_str}</strong> &nbsp;·&nbsp; ★ Nota más alta</div>
            </div>
            <div class="chart-scroll {'needs-scroll' if evo_needs_scroll else ''}">
              <div class="chart-scroll-inner">{evo_svg}</div>
            </div>
            {('<div class="scroll-hint mobile-only">⇄ Desliza el gráfico para ver todas las fechas</div>' if evo_needs_scroll else '')}
          </div>

          <div class="chart-panel" style="border-color: {house['accent']};">
            <div class="chart-head">
              <div class="chart-title" style="color: {house['primary']};">✦ Comparativa de Barras: Nota Máxima, Media, Mínima y Materias</div>
              <div class="chart-legend desktop-only">Escala 0–10 · ● mín. / ○ máx.</div>
            </div>
            <div class="desktop-only">{bars_svg}</div>
            <div class="mobile-only">{mobile_bars_html}</div>
          </div>

          <h3 style="color: {house['primary']};">✦ Registro de Pruebas Evaluables ({len(rep.activities)})</h3>
          <div class="desktop-only">{activities_block}</div>
          <div class="mobile-only">{mobile_acts_html}</div>
          {official_block}
          {obs_block}
          {hist_block}
        </div>
        """)

    download_btn = (
        f'<a class="pdf-download-btn" href="{_esc(pdf_download_href)}" download>⬇ PDF A4</a>'
        if pdf_download_href
        else ""
    )
    download_bar_mobile = (
        f'<a class="pdf-download-bar mobile-only" href="{_esc(pdf_download_href)}" download>📜 Ver o Descargar Pergamino PDF A4 para imprimir</a>'
        if pdf_download_href
        else ""
    )

    return f"""<!DOCTYPE html>
<html lang="es">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>Pergamino de Calificaciones · {_esc(family_title)}</title>
<style>
  @page {{
    size: A4 portrait;
    margin: 8.5mm 9.5mm 10.5mm 9.5mm;
    background-color: #f4ead4;
    @bottom-left {{
      content: "Colegio de Magia · Roble / Raíces · {_esc(family_title)} · {now_str}";
      font-family: Georgia, "Times New Roman", serif;
      font-size: 7pt;
      color: #6b5335;
    }}
    @bottom-right {{
      content: "Pergamino " counter(page) " de " counter(pages);
      font-family: Georgia, "Times New Roman", serif;
      font-size: 7pt;
      color: #6b5335;
    }}
  }}

  * {{ box-sizing: border-box; }}

  body {{
    font-family: Georgia, "Palatino Linotype", "Book Antiqua", serif;
    color: #2b1912;
    background-color: #f4ead4;
    font-size: 8.3pt;
    line-height: 1.33;
    margin: 0;
  }}

  .parchment-page {{
    border: 2px solid #9c742e;
    outline: 1px solid #d8bf8a;
    outline-offset: -4px;
    border-radius: 7px;
    padding: 10px 12px;
    background: linear-gradient(180deg, #fcf7ea 0%, #f9f1de 100%);
  }}

  .dossier-page {{
    page-break-before: always;
  }}

  .hero-castle {{
    border-radius: 6px;
    overflow: hidden;
    border: 1.5px solid #c99a32;
    margin-bottom: 10px;
    height: 205px;
    background-color: #131c33;
    background-image:
      linear-gradient(
        180deg,
        rgba(12, 18, 36, 0.45) 0%,
        rgba(12, 18, 36, 0.12) 38%,
        rgba(15, 16, 30, 0.72) 74%,
        rgba(18, 13, 18, 0.92) 100%
      ),
      url("{_esc(castle_src)}");
    background-size: cover;
    background-position: center 42%;
    display: flex;
    flex-direction: column;
    justify-content: space-between;
    padding: 10px 14px 11px 14px;
  }}

  .hero-top-row {{
    display: flex;
    justify-content: space-between;
    align-items: center;
    gap: 8px;
  }}

  .owl-badge {{
    display: inline-block;
    background: rgba(20, 14, 18, 0.72);
    border: 1px solid #e0ba63;
    color: #f7e3a8;
    font-family: Helvetica, Arial, sans-serif;
    font-size: 6.9pt;
    font-weight: 700;
    letter-spacing: 0.08em;
    text-transform: uppercase;
    padding: 3px 9px;
    border-radius: 99px;
  }}

  .pdf-download-btn {{
    display: inline-block;
    padding: 5px 11px;
    background: linear-gradient(135deg, #961419, #5c0a0d);
    color: #fdf6e3 !important;
    text-decoration: none;
    border: 1px solid #e5c158;
    border-radius: 99px;
    font-family: Helvetica, Arial, sans-serif;
    font-size: 7.5pt;
    font-weight: 700;
    letter-spacing: 0.02em;
    box-shadow: 0 3px 10px rgba(0, 0, 0, 0.35);
  }}
  .pdf-download-btn:hover {{ background: #b01820; }}

  .hero-bottom {{ color: #fffaf0; }}

  .hero-kicker {{
    font-family: Helvetica, Arial, sans-serif;
    font-size: 6.8pt;
    font-weight: 700;
    letter-spacing: 0.14em;
    text-transform: uppercase;
    color: #f0cf7b;
    margin-bottom: 2px;
  }}

  .hero-bottom h1 {{
    margin: 0;
    font-size: 19pt;
    letter-spacing: 0.01em;
    color: #ffffff;
    text-shadow: 0 2px 6px rgba(0, 0, 0, 0.65);
  }}

  .hero-sub {{
    font-size: 8.3pt;
    color: #f3e4c3;
    margin-top: 2px;
    font-style: italic;
  }}

  .houses-grid {{
    display: flex;
    gap: 11px;
    margin-bottom: 10px;
    align-items: stretch;
  }}

  .houses-grid.single-box {{
    max-width: 72%;
    margin-left: auto;
    margin-right: auto;
  }}

  .house-box {{
    flex: 1;
    border: 1.8px solid #b58024;
    border-radius: 8px;
    overflow: hidden;
    display: block;
  }}

  .house-ribbon {{
    color: #fdf6e3;
    text-align: center;
    padding: 7px 10px;
    border-bottom: 2px solid #c99626;
  }}

  .house-ribbon-name {{
    font-size: 10.5pt;
    font-weight: 700;
    letter-spacing: 0.08em;
    text-transform: uppercase;
  }}

  .house-ribbon-traits {{
    font-size: 6.9pt;
    font-family: Helvetica, Arial, sans-serif;
    color: #f3dc9b;
    letter-spacing: 0.03em;
    margin-top: 1px;
  }}

  .house-box-body {{ padding: 9px 11px 11px 11px; }}

  .crest-stage {{
    position: relative;
    display: flex;
    justify-content: center;
    align-items: center;
    margin-bottom: 7px;
  }}

  .crest-medallion {{
    width: 106px;
    height: 106px;
    border-radius: 50%;
    background: #fbf5e7;
    border: 2.2px solid #c99626;
    padding: 6px;
    display: flex;
    align-items: center;
    justify-content: center;
    box-shadow: 0 3px 9px rgba(43, 25, 18, 0.14);
  }}

  .crest-img {{
    width: 90px;
    height: 90px;
    object-fit: contain;
    border-radius: 50%;
    display: block;
  }}

  .wax-seal {{
    position: absolute;
    right: 20px;
    bottom: -2px;
    width: 48px;
    height: 48px;
    border-radius: 50%;
    border: 2.2px solid #c99626;
    display: flex;
    flex-direction: column;
    justify-content: center;
    align-items: center;
    box-shadow: 0 2px 6px rgba(0, 0, 0, 0.2);
  }}

  .wax-letter {{ font-size: 12pt; font-weight: 800; line-height: 1; }}
  .wax-num {{ font-size: 7.3pt; font-weight: 700; font-family: Helvetica, Arial, sans-serif; margin-top: 1px; }}

  .wizard-identity {{ text-align: center; margin-bottom: 8px; }}
  .wizard-name {{ font-size: 11.4pt; font-weight: 700; color: #2b1912; }}
  .wizard-course {{ font-size: 7.5pt; font-family: Helvetica, Arial, sans-serif; color: #6b5335; margin: 1px 0 4px 0; }}
  .wizard-rank-pill {{ display: inline-block; font-size: 7.4pt; font-weight: 700; padding: 2px 9px; border-radius: 99px; border: 1px solid currentColor; }}

  .house-progress-wrap {{ margin-bottom: 8px; }}
  .house-progress-head {{ display: flex; justify-content: space-between; font-family: Helvetica, Arial, sans-serif; font-size: 7pt; color: #5c4326; margin-bottom: 3px; }}
  .house-progress-track {{ width: 100%; height: 7px; background: #e9d9b8; border-radius: 99px; overflow: hidden; }}
  .house-progress-fill {{ height: 100%; border-radius: 99px; }}

  .house-kpi-grid {{ display: flex; gap: 4px; margin-bottom: 8px; font-family: Helvetica, Arial, sans-serif; }}
  .hkpi {{ flex: 1; background: #ffffff; border: 1px solid #e1cfa9; border-radius: 5px; padding: 4.5px 4px; text-align: center; }}
  .hkpi-lbl {{ font-size: 5.9pt; text-transform: uppercase; letter-spacing: 0.03em; color: #7a6244; }}
  .hkpi-val {{ font-size: 8.6pt; font-weight: 800; color: #2b1912; margin-top: 1px; }}

  .praise-scroll {{ background: #fffdf6; border: 1px solid #e3d1a9; border-left: 3.5px solid #740001; border-radius: 5px; padding: 6px 8px; font-size: 7.7pt; color: #3a2417; line-height: 1.38; margin-bottom: 8px; }}

  .mbox-bars {{ background: #fffdf6; border: 1px solid #e3d1a9; border-radius: 5px; padding: 6px 8px; }}
  .mbox-bars-title {{ font-size: 7.3pt; font-weight: 700; margin-bottom: 4px; text-transform: uppercase; letter-spacing: 0.04em; font-family: Helvetica, Arial, sans-serif; }}
  .mbox-bar-row {{ display: flex; align-items: center; gap: 6px; margin-bottom: 3.5px; font-family: Helvetica, Arial, sans-serif; font-size: 7.2pt; }}
  .mbox-bar-row:last-child {{ margin-bottom: 0; }}
  .mbox-bar-lbl {{ width: 72px; color: #3a2417; font-weight: 600; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }}
  .mbox-bar-track {{ flex: 1; height: 7px; background: #eee1c4; border-radius: 99px; overflow: hidden; }}
  .mbox-bar-fill {{ height: 100%; border-radius: 99px; }}
  .mbox-bar-num {{ width: 28px; text-align: right; font-weight: 700; color: #2b1912; }}

  .house-box-foot {{ text-align: center; font-size: 7.1pt; font-style: italic; padding: 6px 8px; background: #f5ebd4; border-top: 1px solid #d5bc8a; }}

  .family-cup {{
    display: flex;
    justify-content: space-between;
    align-items: center;
    gap: 12px;
    background: linear-gradient(135deg, #2c1614 0%, #4b1d17 55%, #16284a 100%);
    color: #fdf6e3;
    border: 1.5px solid #d4a62a;
    border-radius: 7px;
    padding: 9px 13px;
    margin-bottom: 8px;
  }}
  .cup-title {{ font-size: 9.2pt; font-weight: 700; color: #f3d37a; margin-bottom: 2px; }}
  .cup-desc {{ font-size: 7.6pt; font-family: Helvetica, Arial, sans-serif; color: #f4e8cd; line-height: 1.35; }}
  .cup-stats {{ display: flex; gap: 10px; flex-shrink: 0; }}
  .cup-stat {{ text-align: center; background: rgba(255, 250, 235, 0.1); border: 1px solid rgba(229, 193, 88, 0.55); border-radius: 6px; padding: 4px 9px; min-width: 58px; }}
  .cup-big {{ display: block; font-size: 10.5pt; font-weight: 800; color: #f7dc8e; font-family: Helvetica, Arial, sans-serif; }}
  .cup-lbl {{ display: block; font-size: 6pt; text-transform: uppercase; letter-spacing: 0.04em; color: #e8d8b5; font-family: Helvetica, Arial, sans-serif; }}

  .legend-strip {{ display: flex; justify-content: space-between; align-items: center; background: #f2e5c9; border: 1px solid #d6bd8c; border-radius: 5px; padding: 4px 10px; font-size: 7pt; font-family: Helvetica, Arial, sans-serif; color: #523b20; }}

  .owl-box {{ background: #fff7df; border: 1px solid #c99a32; border-left: 4px solid #7a151e; border-radius: 5px; padding: 6px 10px; margin-top: 8px; }}
  .owl-title {{ font-weight: 700; color: #7a151e; margin-bottom: 2px; font-size: 8.3pt; }}
  .owl-box ul {{ margin: 0; padding-left: 16px; font-family: Helvetica, Arial, sans-serif; font-size: 7.6pt; }}

  .dossier-banner {{ display: flex; justify-content: space-between; align-items: center; gap: 10px; color: #fdf6e3; padding: 7px 11px; border-radius: 7px; border: 1.6px solid #c99a32; margin-bottom: 8px; }}
  .dossier-banner-left {{ display: flex; align-items: center; gap: 10px; }}
  .dossier-crest-wrap {{ width: 48px; height: 48px; border-radius: 50%; background: #fbf5e7; border: 1.8px solid #e5c158; padding: 3px; flex-shrink: 0; display: flex; align-items: center; justify-content: center; }}
  .dossier-crest-img {{ width: 40px; height: 40px; object-fit: contain; border-radius: 50%; display: block; }}
  .banner-kicker {{ font-size: 6.7pt; text-transform: uppercase; letter-spacing: 0.09em; color: #f0cf7b; font-family: Helvetica, Arial, sans-serif; font-weight: 700; }}
  .dossier-banner h2 {{ margin: 1px 0; font-size: 13pt; color: #ffffff; }}
  .banner-sub {{ font-size: 7.3pt; color: #f2e2be; font-family: Helvetica, Arial, sans-serif; }}
  .banner-rank {{ text-align: right; padding: 4px 10px; border-radius: 6px; border: 1.2px solid #e5c158; flex-shrink: 0; }}
  .banner-rank-title {{ font-size: 6pt; text-transform: uppercase; letter-spacing: 0.06em; font-family: Helvetica, Arial, sans-serif; opacity: 0.85; }}
  .banner-rank-val {{ font-size: 8.6pt; font-weight: 700; }}

  .chart-panel {{ background: #fdf9ef; border: 1px solid #d8c295; border-radius: 6px; padding: 6px 9px 5px 9px; margin-bottom: 8px; page-break-inside: avoid; }}
  .chart-head {{ display: flex; justify-content: space-between; align-items: center; margin-bottom: 3px; }}
  .chart-title {{ font-size: 8.2pt; font-weight: 700; letter-spacing: 0.01em; }}
  .chart-legend {{ font-size: 7pt; font-family: Helvetica, Arial, sans-serif; color: #6b5335; }}
  .dash-sample {{ display: inline-block; width: 14px; border-top: 1.6px dashed #b8860b; vertical-align: middle; margin-right: 3px; }}
  .chart-empty {{ font-size: 7.8pt; font-style: italic; color: #7a6244; padding: 6px 4px; }}

  h3 {{ font-size: 8.7pt; margin: 7px 0 4px 0; letter-spacing: 0.02em; border-bottom: 1px solid #dcc89e; padding-bottom: 2px; }}

  .data-table {{ width: 100%; border-collapse: collapse; font-size: 7.6pt; font-family: Helvetica, Arial, sans-serif; margin-bottom: 6px; }}
  .data-table th {{ text-align: left; font-weight: 700; padding: 4px 6px; border-top: 1.2px solid #b8860b; border-bottom: 1.2px solid #b8860b; font-size: 6.8pt; text-transform: uppercase; letter-spacing: 0.03em; }}
  .data-table td {{ padding: 3.1px 6px; border-bottom: 1px solid #e6d7b6; vertical-align: middle; }}
  .data-table tr:nth-child(even) td {{ background: #f8f0dc; }}
  .data-table tr.row-new td {{ background: #fff3c4; }}
  .data-table.compact td {{ padding: 2.8px 5px; }}

  .center {{ text-align: center; }}
  .muted {{ color: #6b5335; }}
  .teacher {{ font-size: 6.4pt; color: #7a6244; font-style: italic; font-family: Georgia, serif; line-height: 1.15; }}
  .same-subj {{ color: #a89068; padding-left: 8px; }}

  .grade-badge {{ display: inline-block; padding: 1px 5px; border-radius: 4px; font-weight: 700; font-size: 7.6pt; min-width: 34px; text-align: center; }}
  .timo-chip {{ display: inline-block; padding: 0.8px 5px; border-radius: 99px; font-family: Georgia, serif; font-weight: 700; font-size: 7.1pt; border: 1px solid currentColor; }}

  .rank-e {{ background: #dceee3; color: #165236; }}
  .rank-s {{ background: #dde9f5; color: #183d6b; }}
  .rank-a {{ background: #faecc8; color: #7d5207; }}
  .rank-i {{ background: #f6dada; color: #7a151e; }}
  .rank-neutral {{ background: #efe6d2; color: #6b5335; }}

  .pill-new, .tag-new, .tag-upd {{ display: inline-block; font-size: 6pt; font-weight: 700; padding: 1px 4px; border-radius: 4px; font-family: Helvetica, Arial, sans-serif; text-transform: uppercase; }}
  .pill-new, .tag-new {{ background: #7a151e; color: #fdf6e3; }}
  .tag-upd {{ background: #b8860b; color: #ffffff; }}
  .prev-grade {{ font-size: 6.5pt; color: #7a6244; }}

  .wax-banner, .pending-note {{ background: #f3e7cc; border: 1px dashed #b8860b; border-radius: 5px; padding: 5px 9px; font-size: 7.4pt; color: #4f3719; margin-top: 4px; }}
  .wax-dot {{ display: inline-block; background: #7a151e; color: #f3d37a; border-radius: 50%; width: 14px; height: 14px; line-height: 14px; text-align: center; font-size: 7.5pt; margin-right: 4px; }}
  .obs-list {{ margin: 3px 0 6px 0; padding-left: 16px; font-size: 7.6pt; font-family: Helvetica, Arial, sans-serif; }}
  .hist-grid {{ display: flex; flex-wrap: wrap; gap: 8px; }}
  .hist-course {{ flex: 1 1 46%; border: 1px solid #d5bc8a; border-radius: 5px; padding: 5px 7px; background: #fdf9ef; page-break-inside: avoid; }}
  .hist-course-title {{ font-weight: 700; font-size: 7.6pt; margin-bottom: 3px; }}

  /* Visibilidad responsive (en PDF/impresión y escritorio siempre domina desktop-only) */
  .mobile-only {{ display: none; }}
  .desktop-only {{ display: block; }}
  .chart-scroll {{ width: 100%; }}
  .chart-scroll-inner {{ width: 100%; }}

  @media screen {{
    html, body {{ overflow-x: hidden; }}
    body {{
      background-color: #0b1021;
      background-image:
        radial-gradient(1.5px 1.5px at 12% 14%, rgba(255, 232, 163, 0.85), transparent),
        radial-gradient(1.5px 1.5px at 28% 8%, rgba(255, 255, 255, 0.7), transparent),
        radial-gradient(2px 2px at 46% 18%, rgba(240, 207, 123, 0.8), transparent),
        radial-gradient(1.5px 1.5px at 72% 10%, rgba(255, 240, 190, 0.85), transparent),
        radial-gradient(1.5px 1.5px at 88% 22%, rgba(255, 255, 255, 0.65), transparent),
        radial-gradient(2px 2px at 18% 48%, rgba(240, 207, 123, 0.6), transparent),
        radial-gradient(1.5px 1.5px at 84% 58%, rgba(255, 232, 163, 0.75), transparent),
        radial-gradient(ellipse at 50% 0%, rgba(44, 62, 120, 0.55) 0%, rgba(11, 16, 33, 0.96) 65%);
      background-attachment: fixed;
      padding: 22px 14px 40px 14px;
      font-size: 13.5px;
    }}
    .parchment-page {{ max-width: 900px; margin: 0 auto 24px auto; padding: 18px 22px; box-shadow: 0 18px 48px rgba(0, 0, 0, 0.62), 0 0 0 1px rgba(229, 193, 88, 0.35); }}
    .house-box {{ display: flex; flex-direction: column; justify-content: space-between; }}
    .house-box-foot {{ margin-top: auto; }}
    .hero-castle {{ height: 265px; }}
    .hero-bottom h1 {{ font-size: 26px; }}
    .hero-sub {{ font-size: 13px; }}
    .owl-badge {{ font-size: 11px; white-space: nowrap; }}
    .pdf-download-btn {{ font-size: 12px; padding: 6px 13px; white-space: nowrap; }}
    .crest-medallion {{ width: 122px; height: 122px; }}
    .crest-img {{ width: 104px; height: 104px; }}
    .wax-seal {{ right: 26px; width: 54px; height: 54px; }}
    .wizard-name {{ font-size: 18px; }}
    .praise-scroll {{ font-size: 12.5px; }}
    .mbox-bar-row {{ font-size: 12px; }}
    .mbox-bar-lbl {{ width: 96px; }}
    .data-table {{ font-size: 12.5px; }}
    .data-table td {{ padding: 6px 8px; }}
    .data-table th {{ padding: 7px 8px; font-size: 11px; }}
    .chart-title {{ font-size: 13.5px; }}
    .chart-legend {{ font-size: 11.5px; }}
    h3 {{ font-size: 14px; margin: 12px 0 8px 0; }}
  }}

  @media screen and (max-width: 720px) {{
    .desktop-only {{ display: none !important; }}
    .mobile-only {{ display: block !important; }}

    body {{ padding: 8px 6px 26px 6px; font-size: 14px; }}
    .parchment-page {{ padding: 11px 10px; margin-bottom: 14px; outline-offset: -3px; }}
    .hero-castle {{ height: 225px; padding: 9px 10px 10px 10px; }}
    .hero-top-row {{ gap: 6px; }}
    .owl-badge {{ font-size: 9.5px; padding: 3px 8px; letter-spacing: 0.04em; }}
    .pdf-download-btn {{ font-size: 10.5px; padding: 4px 10px; }}
    .hero-kicker {{ font-size: 9.5px; letter-spacing: 0.08em; }}
    .hero-bottom h1 {{ font-size: 21px; line-height: 1.15; }}
    .hero-sub {{ font-size: 11.5px; }}

    .pdf-download-bar {{
      display: block;
      text-align: center;
      margin: 10px 0 2px 0;
      padding: 10px 12px;
      background: linear-gradient(135deg, #8b1218, #570a0e);
      color: #fdf6e3 !important;
      text-decoration: none;
      border: 1.5px solid #d4a62a;
      border-radius: 7px;
      font-family: Helvetica, Arial, sans-serif;
      font-size: 13px;
      font-weight: 700;
      box-shadow: 0 3px 10px rgba(43, 25, 18, 0.25);
    }}

    .houses-grid {{ flex-direction: column; gap: 12px; }}
    .houses-grid.single-box {{ max-width: 100%; }}
    .house-ribbon-name {{ font-size: 14px; }}
    .house-ribbon-traits {{ font-size: 11px; }}
    .wax-seal {{ right: 16%; width: 52px; height: 52px; }}
    .wax-letter {{ font-size: 16px; }}
    .wax-num {{ font-size: 10.5px; }}
    .wizard-name {{ font-size: 18px; }}
    .wizard-course {{ font-size: 12px; }}
    .wizard-rank-pill {{ font-size: 12px; padding: 3px 11px; }}
    .house-progress-head {{ font-size: 11.5px; }}
    .hkpi-lbl {{ font-size: 9px; }}
    .hkpi-val {{ font-size: 13px; }}
    .praise-scroll {{ font-size: 13px; padding: 8px 10px; }}
    .mbox-bars-title {{ font-size: 11px; }}
    .mbox-bar-row {{ font-size: 12px; margin-bottom: 5px; }}
    .mbox-bar-lbl {{ width: 92px; }}
    .mbox-bar-num {{ width: 34px; }}
    .house-box-foot {{ font-size: 11.5px; padding: 7px 8px; }}

    .family-cup {{ flex-direction: column; align-items: stretch; padding: 11px 12px; }}
    .cup-title {{ font-size: 14px; }}
    .cup-desc {{ font-size: 12.5px; }}
    .cup-stats {{ width: 100%; justify-content: space-between; gap: 6px; }}
    .cup-stat {{ flex: 1; padding: 6px 4px; min-width: 0; }}
    .cup-big {{ font-size: 16px; }}
    .cup-lbl {{ font-size: 9px; }}
    .legend-strip {{ flex-wrap: wrap; gap: 5px 10px; font-size: 11px; padding: 7px 9px; }}

    .dossier-banner {{ flex-direction: column; align-items: stretch; gap: 8px; padding: 10px; }}
    .dossier-banner-left {{ gap: 10px; }}
    .dossier-banner h2 {{ font-size: 18px; }}
    .banner-kicker {{ font-size: 10px; }}
    .banner-sub {{ font-size: 11.5px; }}
    .banner-rank {{ text-align: center; padding: 6px 10px; }}
    .banner-rank-title {{ font-size: 9.5px; }}
    .banner-rank-val {{ font-size: 13.5px; }}

    .chart-panel {{ padding: 9px 9px 8px 9px; }}
    .chart-head {{ flex-direction: column; align-items: flex-start; gap: 3px; margin-bottom: 6px; }}
    .chart-title {{ font-size: 13.5px; }}
    .chart-legend {{ font-size: 11.5px; }}

    .chart-scroll.needs-scroll {{
      overflow-x: auto;
      -webkit-overflow-scrolling: touch;
      padding-bottom: 4px;
    }}
    .chart-scroll.needs-scroll .chart-scroll-inner {{
      min-width: 560px;
    }}
    .scroll-hint {{
      text-align: center;
      font-family: Helvetica, Arial, sans-serif;
      font-size: 11px;
      color: #7a6244;
      margin-top: 4px;
    }}

    /* Barras móviles nativas */
    .mobile-bars {{ font-family: Helvetica, Arial, sans-serif; }}
    .mbar-sec-title {{ font-family: Georgia, serif; font-size: 12px; font-weight: 700; text-transform: uppercase; letter-spacing: 0.04em; margin-bottom: 6px; }}
    .mbar-item {{ margin-bottom: 8px; }}
    .mbar-item:last-child {{ margin-bottom: 0; }}
    .mbar-top {{ display: flex; justify-content: space-between; align-items: baseline; margin-bottom: 3px; }}
    .mbar-lbl {{ font-family: Georgia, serif; font-size: 13px; font-weight: 700; color: #2b1912; }}
    .mbar-val {{ font-size: 14px; font-weight: 800; color: #2b1912; }}
    .mbar-track {{ width: 100%; height: 10px; background: #efe4ca; border: 1px solid #d8c39b; border-radius: 99px; overflow: hidden; }}
    .mbar-fill {{ height: 100%; border-radius: 99px; }}
    .mbar-meta {{ font-size: 11px; color: #6b5335; margin-top: 2px; }}

    /* Tarjetas móviles de actividades evaluables */
    .mobile-act-list {{ display: flex; flex-direction: column; gap: 9px; margin-bottom: 10px; font-family: Helvetica, Arial, sans-serif; }}
    .mact-group {{ background: #fffdf6; border: 1px solid #dfcca5; border-left: 4px solid #740001; border-radius: 7px; overflow: hidden; }}
    .mact-group-head {{ padding: 7px 10px; font-size: 13px; display: flex; flex-direction: column; gap: 1px; border-bottom: 1px solid #e4d3ae; }}
    .mact-teacher {{ font-family: Georgia, serif; font-style: italic; font-size: 11px; opacity: 0.85; }}
    .mact-row {{ display: flex; justify-content: space-between; align-items: center; gap: 8px; padding: 8px 10px; border-bottom: 1px solid #efe3c8; }}
    .mact-row:last-child {{ border-bottom: none; }}
    .mact-info {{ min-width: 0; flex: 1; }}
    .mact-title {{ font-size: 13.5px; font-weight: 600; color: #2b1912; }}
    .mact-meta {{ font-size: 11.5px; color: #6b5335; margin-top: 2px; }}
    .mact-score {{ display: flex; align-items: center; gap: 6px; flex-shrink: 0; }}
    .grade-badge {{ font-size: 13px; padding: 3px 8px; min-width: 46px; }}
    .timo-chip {{ font-size: 12px; padding: 2px 7px; }}
    .wax-banner, .pending-note {{ font-size: 12px; padding: 8px 10px; }}
  }}
</style>
</head>
<body>
  <div class="parchment-page cover-page">
    <div class="hero-castle">
      <div class="hero-top-row">
        <span class="owl-badge">✦ Correo de Lechuza · {now_str[:10]}</span>
        {download_btn}
      </div>
      <div class="hero-bottom">
        <div class="hero-kicker">Colegio de Magia y Hechicería · Roble / Raíces · {_esc(first_school)}</div>
        <h1>Pergamino de Calificaciones</h1>
        <div class="hero-sub">{_esc(family_title)} · {_esc(first_ev)} · Curso {_esc(first_year)} · «Draco dormiens nunquam titillandus»</div>
      </div>
    </div>

    {"".join(houses_rows_html)}

    {family_cup_html}

    <div class="legend-strip">
      <span><strong>Escala T.I.M.O.:</strong></span>
      <span><strong>E</strong> Extraordinario (9,0–10)</span>
      <span><strong>S</strong> Supera Expectativas (7,0–8,99)</span>
      <span><strong>A</strong> Aceptable (5,0–6,99)</span>
      <span><strong>I</strong> Insatisfactorio (&lt;5,0)</span>
    </div>

    {changes_html}
    {download_bar_mobile}
  </div>

  {"".join(dossier_pages_html)}
</body>
</html>
"""


def generate_pdf_report(
    reports: list[Any],
    changes: list[dict[str, Any]],
    output_path: Path,
    cfg: dict[str, Any] | None = None,
) -> Path:
    output_path.parent.mkdir(parents=True, exist_ok=True)
    html_str = render_html(reports, changes, cfg=cfg, pdf_download_href=None, web_mode=False)
    weasyprint.HTML(string=html_str, base_url=str(ASSETS_DIR)).write_pdf(str(output_path))
    return output_path


def generate_web_bundle(
    reports: list[Any],
    changes: list[dict[str, Any]],
    pdf_path: Path,
    bundle_dir: Path,
    cfg: dict[str, Any] | None = None,
) -> Path:
    """Crea carpeta web autocontenida con index.html responsive + ilustraciones + PDF A4 descargable."""
    bundle_dir.mkdir(parents=True, exist_ok=True)
    assets_out = bundle_dir / "assets"
    assets_out.mkdir(parents=True, exist_ok=True)
    for asset_name in (
        "hogwarts_castle_banner.jpg",
        "crest_gryffindor.jpg",
        "crest_ravenclaw.jpg",
        "crest_hufflepuff.jpg",
        "crest_slytherin.jpg",
    ):
        src = ASSETS_DIR / asset_name
        if src.exists():
            shutil.copy2(src, assets_out / asset_name)

    pdf_name = pdf_path.name
    shutil.copy2(pdf_path, bundle_dir / pdf_name)
    html_str = render_html(reports, changes, cfg=cfg, pdf_download_href=pdf_name, web_mode=True)
    (bundle_dir / "index.html").write_text(html_str, encoding="utf-8")
    return bundle_dir
