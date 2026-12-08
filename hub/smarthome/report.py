"""Energy & usage reports: PDF (reportlab) and CSV."""
from __future__ import annotations

import csv
import io
from datetime import datetime
from pathlib import Path

from reportlab.graphics.charts.barcharts import VerticalBarChart
from reportlab.graphics.shapes import Drawing, String
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

from smarthome.stats import Stats

FONT, FONT_BOLD = "Helvetica", "Helvetica-Bold"
_DEJAVU = Path("/usr/share/fonts/truetype/dejavu")
if (_DEJAVU / "DejaVuSans.ttf").exists() and (_DEJAVU / "DejaVuSans-Bold.ttf").exists():
    # DejaVu has the ₹ glyph; Helvetica does not
    pdfmetrics.registerFont(TTFont("DejaVu", str(_DEJAVU / "DejaVuSans.ttf")))
    pdfmetrics.registerFont(TTFont("DejaVu-Bold", str(_DEJAVU / "DejaVuSans-Bold.ttf")))
    FONT, FONT_BOLD = "DejaVu", "DejaVu-Bold"

INK = colors.HexColor("#1d2330")
MUTED = colors.HexColor("#6b7280")
LINE = colors.HexColor("#e5e7eb")
ACCENT = colors.HexColor("#2563eb")
ZEBRA = colors.HexColor("#f7f8fa")


def _fmt_dt(ts: float, with_time: bool = True) -> str:
    return datetime.fromtimestamp(ts).strftime("%d %b %Y %H:%M" if with_time else "%d %b %Y")


def _hours(h: float) -> str:
    total_min = int(round(h * 60))
    return f"{total_min // 60}h {total_min % 60:02d}m"


def _money(cur: str, value: float) -> str:
    if FONT == "Helvetica" and cur == "₹":
        cur = "Rs "
    return f"{cur}{value:,.2f}"


def _table(rows: list[list], col_widths: list[float], align_right_from: int = 1) -> Table:
    t = Table(rows, colWidths=col_widths, repeatRows=1)
    style = [
        ("FONT", (0, 0), (-1, 0), FONT_BOLD, 9),
        ("FONT", (0, 1), (-1, -1), FONT, 9),
        ("TEXTCOLOR", (0, 0), (-1, 0), MUTED),
        ("TEXTCOLOR", (0, 1), (-1, -1), INK),
        ("LINEBELOW", (0, 0), (-1, 0), 0.8, INK),
        ("LINEBELOW", (0, 1), (-1, -1), 0.25, LINE),
        ("ALIGN", (align_right_from, 0), (-1, -1), "RIGHT"),
        ("TOPPADDING", (0, 0), (-1, -1), 4),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
    ]
    for i in range(1, len(rows)):
        if i % 2 == 0:
            style.append(("BACKGROUND", (0, i), (-1, i), ZEBRA))
    t.setStyle(TableStyle(style))
    return t


def _daily_chart(ts: dict, width: float) -> Drawing:
    buckets = ts["buckets"]
    totals = [sum(s["kwh"][i] for s in ts["series"].values()) for i in range(len(buckets))]
    labels = [datetime.fromisoformat(b["label"]).strftime("%d %b") for b in buckets]
    h = 60 * mm
    d = Drawing(width, h)
    chart = VerticalBarChart()
    chart.x, chart.y = 32, 24
    chart.width, chart.height = width - 44, h - 40
    chart.data = [totals or [0]]
    chart.bars[0].fillColor = ACCENT
    chart.bars[0].strokeColor = None
    chart.barWidth = 10
    chart.groupSpacing = 9
    chart.valueAxis.valueMin = 0
    chart.valueAxis.labels.fontName = FONT
    chart.valueAxis.labels.fontSize = 7
    chart.valueAxis.strokeColor = LINE
    chart.valueAxis.gridStrokeColor = LINE
    chart.valueAxis.visibleGrid = True
    chart.categoryAxis.categoryNames = labels or [""]
    chart.categoryAxis.labels.fontName = FONT
    chart.categoryAxis.labels.fontSize = 6.5
    chart.categoryAxis.strokeColor = LINE
    if len(labels) > 16:
        chart.categoryAxis.labels.angle = 45
        chart.categoryAxis.labels.boxAnchor = "ne"
    d.add(chart)
    d.add(String(0, h - 8, "kWh per day", fontName=FONT, fontSize=8, fillColor=MUTED))
    return d


def build_pdf(stats: Stats, start: float, end: float) -> bytes:
    s = stats.summary(start, end)
    days = max(1, round((end - start) / 86400))
    ts = stats.timeseries(start, end, "day" if days <= 62 else "month")
    cur = s["currency"]
    tot = s["totals"]

    buf = io.BytesIO()
    doc = SimpleDocTemplate(buf, pagesize=A4, leftMargin=16 * mm, rightMargin=16 * mm,
                            topMargin=16 * mm, bottomMargin=16 * mm,
                            title=f"{s['home_name']} energy report", author="DIY Smart Home hub")
    width = A4[0] - 32 * mm
    base = getSampleStyleSheet()
    h1 = ParagraphStyle("h1", parent=base["Title"], fontName=FONT_BOLD, fontSize=18, alignment=0,
                        textColor=INK, spaceAfter=2)
    h2 = ParagraphStyle("h2", parent=base["Heading2"], fontName=FONT_BOLD, fontSize=12, textColor=INK,
                        spaceBefore=12, spaceAfter=6)
    body = ParagraphStyle("body", parent=base["BodyText"], fontName=FONT, fontSize=9, textColor=INK, leading=13)
    muted = ParagraphStyle("muted", parent=body, textColor=MUTED, fontSize=8)

    story = [
        Paragraph(f"{s['home_name']} — energy &amp; usage report", h1),
        Paragraph(f"{_fmt_dt(start, False)} to {_fmt_dt(end - 1, False)} · generated {_fmt_dt(datetime.now().timestamp())}",
                  muted),
        Spacer(1, 8),
    ]

    kpis = [["Energy", "Cost", "Run time (all devices)", "Switch-ons", "Avg per day"],
            [f"{tot['kwh']:.2f} kWh", _money(cur, tot["cost"]), _hours(tot["runtime_h"]), str(tot["on_count"]),
             f"{tot['kwh'] / days:.2f} kWh"]]
    kt = Table(kpis, colWidths=[width / 5] * 5)
    kt.setStyle(TableStyle([
        ("FONT", (0, 0), (-1, 0), FONT, 8), ("TEXTCOLOR", (0, 0), (-1, 0), MUTED),
        ("FONT", (0, 1), (-1, 1), FONT_BOLD, 13), ("TEXTCOLOR", (0, 1), (-1, 1), INK),
        ("BOX", (0, 0), (-1, -1), 0.5, LINE), ("LINEBEFORE", (1, 0), (-1, -1), 0.5, LINE),
        ("TOPPADDING", (0, 0), (-1, -1), 6), ("BOTTOMPADDING", (0, 0), (-1, -1), 6),
        ("LEFTPADDING", (0, 0), (-1, -1), 8),
    ]))
    story += [kt, Spacer(1, 6),
              Paragraph(f"Tariff {_money(cur, s['tariff_per_kwh'])} per kWh. Energy is estimated from each device's "
                        "rated wattage and the time its relay was on.", muted)]

    story += [Paragraph("Daily energy", h2) if ts["bucket"] == "day" else Paragraph("Monthly energy", h2),
              _daily_chart(ts, width)]

    devices = sorted(s["devices"], key=lambda x: -x["kwh"])
    rows = [["Device", "Room", "Watts", "Run time", "Switch-ons", "kWh", "Cost", "Share"]]
    for x in devices:
        rows.append([x["name"], x["room_name"] or "—", f"{x['watts']:.0f} W", _hours(x["runtime_h"]),
                     str(x["on_count"]), f"{x['kwh']:.3f}", _money(cur, x["cost"]), f"{x['share'] * 100:.0f}%"])
    rows.append(["Total", "", "", _hours(tot["runtime_h"]), str(tot["on_count"]), f"{tot['kwh']:.3f}",
                 _money(cur, tot["cost"]), "100%" if tot["kwh"] else "0%"])
    t = _table(rows, [w * width for w in (0.19, 0.13, 0.08, 0.14, 0.13, 0.1, 0.14, 0.09)], align_right_from=2)
    t.setStyle(TableStyle([("FONT", (0, -1), (-1, -1), FONT_BOLD, 9), ("LINEABOVE", (0, -1), (-1, -1), 0.8, INK)]))
    story += [Paragraph("By device", h2), t]

    rrows = [["Room", "Run time", "Switch-ons", "kWh", "Cost"]]
    for r in sorted(s["rooms"], key=lambda x: -x["kwh"]):
        rrows.append([r["name"], _hours(r["runtime_h"]), str(r["on_count"]), f"{r['kwh']:.3f}",
                      _money(cur, r["cost"])])
    story += [Paragraph("By room", h2), _table(rrows, [w * width for w in (0.32, 0.17, 0.17, 0.17, 0.17)])]

    trows = [["Type", "Run time", "Switch-ons", "kWh", "Cost"]]
    for r in sorted(s["types"], key=lambda x: -x["kwh"]):
        trows.append([r["type"].title() + "s", _hours(r["runtime_h"]), str(r["on_count"]), f"{r['kwh']:.3f}",
                      _money(cur, r["cost"])])
    story += [Paragraph("By type", h2), _table(trows, [w * width for w in (0.32, 0.17, 0.17, 0.17, 0.17)])]

    def footer(canvas, _doc):
        canvas.saveState()
        canvas.setFont(FONT, 7)
        canvas.setFillColor(MUTED)
        canvas.drawString(16 * mm, 9 * mm, f"{s['home_name']} · DIY Smart Home hub")
        canvas.drawRightString(A4[0] - 16 * mm, 9 * mm, f"Page {canvas.getPageNumber()}")
        canvas.restoreState()

    doc.build(story, onFirstPage=footer, onLaterPages=footer)
    return buf.getvalue()


def build_csv(stats: Stats, start: float, end: float) -> str:
    s = stats.summary(start, end)
    out = io.StringIO()
    w = csv.writer(out)
    w.writerow(["device_id", "device", "room", "type", "watts", "runtime_hours", "switch_ons", "kwh",
                f"cost_{s['currency']}"])
    for x in s["devices"]:
        w.writerow([x["id"], x["name"], x["room_name"] or "", x["type"], f"{x['watts']:.1f}",
                    f"{x['runtime_h']:.3f}", x["on_count"], f"{x['kwh']:.4f}", f"{x['cost']:.2f}"])
    return out.getvalue()


def build_events_csv(store, registry, start: float, end: float) -> str:
    out = io.StringIO()
    w = csv.writer(out)
    w.writerow(["time", "device_id", "device", "event", "state", "source"])
    for e in reversed(store.recent_events(limit=100000, start=start, end=end)):
        d = registry.devices.get(e["device_id"])
        state = "" if e["kind"] != "state" else ("on" if e["value"] else "off")
        w.writerow([datetime.fromtimestamp(e["ts"]).isoformat(timespec="seconds"), e["device_id"],
                    d.name if d else "", e["kind"], state, e["source"] or ""])
    return out.getvalue()
