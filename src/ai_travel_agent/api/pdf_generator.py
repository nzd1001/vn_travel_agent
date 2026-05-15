"""Beautiful travel itinerary PDF using fpdf2.

Uses system fonts (Arial on Windows, DejaVu/Liberation on Linux/macOS) for full
Unicode / Vietnamese support.  Falls back to the built-in core font Helvetica if
no system font is found (ASCII-only in that case).
"""

import os
import platform
import traceback

from fpdf import FPDF

# ---------------------------------------------------------------------------
# Colour palette
# ---------------------------------------------------------------------------
_NAVY    = (15,  40,  80)
_BLUE    = (37,  99, 235)
_ORANGE  = (234, 88,  12)
_LIGHT   = (241, 245, 249)
_CARD    = (248, 250, 252)
_WHITE   = (255, 255, 255)
_TEXT    = (15,  23,  42)
_MUTED   = (100, 116, 139)
_BORDER  = (203, 213, 225)

_DAY_PALETTE = [
    (16, 185, 129),
    (59, 130, 246),
    (239, 68,  68),
    (168, 85, 247),
    (245, 158, 11),
    (20, 184, 166),
    (236, 72, 153),
    (99, 102, 241),
]

_W = 210   # A4 width  (mm)
_M =  18   # side margin (mm)


# ---------------------------------------------------------------------------
# Font detection
# ---------------------------------------------------------------------------

def _find_fonts() -> tuple[str | None, str | None]:
    """(regular_path, bold_path) for a Unicode-capable TTF font, or (None, None)."""
    sys = platform.system()
    if sys == "Windows":
        base = r"C:\Windows\Fonts"
        pairs = [
            ("arial.ttf",   "arialbd.ttf"),
            ("calibri.ttf", "calibrib.ttf"),
            ("tahoma.ttf",  "tahomabd.ttf"),
        ]
        candidates = [(os.path.join(base, r), os.path.join(base, b)) for r, b in pairs]
    elif sys == "Darwin":
        candidates = [
            ("/Library/Fonts/Arial.ttf",    "/Library/Fonts/Arial Bold.ttf"),
            ("/Library/Fonts/Verdana.ttf",  "/Library/Fonts/Verdana Bold.ttf"),
        ]
    else:
        candidates = [
            ("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
             "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"),
            ("/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf",
             "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf"),
            ("/usr/share/fonts/truetype/ubuntu/Ubuntu-R.ttf",
             "/usr/share/fonts/truetype/ubuntu/Ubuntu-B.ttf"),
        ]
    for reg, bold in candidates:
        if os.path.exists(reg):
            return reg, (bold if os.path.exists(bold) else None)
    return None, None


# ---------------------------------------------------------------------------
# Low-level helpers
# ---------------------------------------------------------------------------

def _font(pdf: FPDF, name: str, size: int, bold=False, color=_TEXT):
    pdf.set_font(name, style="B" if bold else "", size=size)
    pdf.set_text_color(*color)


def _fill_rect(pdf: FPDF, x, y, w, h, color):
    pdf.set_fill_color(*color)
    pdf.rect(x, y, w, h, style="F")


def _hline(pdf: FPDF, y, color=_BORDER):
    pdf.set_draw_color(*color)
    pdf.set_line_width(0.25)
    pdf.line(_M, y, _W - _M, y)


def _txt(v) -> str:
    return str(v).strip() if v else ""


def _nl(pdf: FPDF):
    """Move to start of next line (replaces deprecated ln=True in cell())."""
    pdf.set_x(_M)
    pdf.ln(0)


# ---------------------------------------------------------------------------
# Cover page
# ---------------------------------------------------------------------------

def _cover(pdf: FPDF, data: dict, fn: str):
    pdf.add_page()

    # Background
    _fill_rect(pdf, 0, 0, _W, 297, _NAVY)
    # Top stripe
    _fill_rect(pdf, 0, 0, _W, 5, _ORANGE)
    # Bottom stripe
    _fill_rect(pdf, 0, 292, _W, 5, _ORANGE)

    # --- label ---
    _font(pdf, fn, 9, color=_ORANGE)
    pdf.set_xy(0, 58)
    pdf.cell(_W, 6, "TRAVEL ITINERARY", align="C", new_x="LMARGIN", new_y="NEXT")

    pdf.ln(5)

    # --- destination ---
    dest = _txt(data.get("destination")).upper()
    _font(pdf, fn, 34, bold=True, color=_WHITE)
    pdf.set_x(0)
    pdf.multi_cell(_W, 13, dest, align="C")

    # --- thin divider ---
    pdf.ln(6)
    mid = _W / 2
    pdf.set_draw_color(*_ORANGE)
    pdf.set_line_width(0.7)
    pdf.line(mid - 28, pdf.get_y(), mid + 28, pdf.get_y())

    # --- dates ---
    days_list = data.get("days", [])
    pdf.ln(8)
    if days_list:
        d0 = _txt(days_list[0].get("date"))
        d1 = _txt(days_list[-1].get("date"))
        date_str = f"{d0}  -  {d1}"
    else:
        date_str = _txt(data.get("start_date"))
    _font(pdf, fn, 12, color=(170, 195, 230))
    pdf.set_x(0)
    pdf.cell(_W, 7, date_str, align="C", new_x="LMARGIN", new_y="NEXT")

    pdf.ln(2)
    n = len(days_list)
    _font(pdf, fn, 9, color=(130, 165, 210))
    pdf.set_x(0)
    pdf.cell(_W, 6, f"{n} day{'s' if n != 1 else ''}", align="C", new_x="LMARGIN", new_y="NEXT")

    # --- info pills ---
    acc = data.get("accommodation") or {}
    cs  = data.get("cost_summary")  or {}
    pills = []
    if acc.get("name"):          pills.append(("Hotel",  _txt(acc["name"])))
    if cs.get("grand_total"):    pills.append(("Total",  _txt(cs["grand_total"])))
    if cs.get("budget"):         pills.append(("Budget", _txt(cs["budget"])))

    if pills:
        pw   = (_W - 2 * _M) / len(pills)
        py   = 170
        for i, (label, value) in enumerate(pills):
            px = _M + i * pw
            _fill_rect(pdf, px + 2, py, pw - 4, 24, (28, 55, 105))
            _font(pdf, fn, 7, color=_ORANGE)
            pdf.set_xy(px + 2, py + 3)
            pdf.cell(pw - 4, 5, label, align="C", new_x="LMARGIN", new_y="NEXT")
            _font(pdf, fn, 9, bold=True, color=_WHITE)
            pdf.set_xy(px + 2, py + 10)
            # truncate long values so they fit in the pill
            v = value if len(value) <= 28 else value[:26] + ".."
            pdf.cell(pw - 4, 5, v, align="C", new_x="LMARGIN", new_y="NEXT")

    # --- generated by ---
    _font(pdf, fn, 7, color=(75, 105, 155))
    pdf.set_xy(0, 256)
    pdf.cell(_W, 5, "Generated by Hanh Trinh AI  -  Your personal travel planner", align="C",
             new_x="LMARGIN", new_y="NEXT")


# ---------------------------------------------------------------------------
# Day page
# ---------------------------------------------------------------------------

def _day_page(pdf: FPDF, day: dict, idx: int, fn: str):
    color = _DAY_PALETTE[idx % len(_DAY_PALETTE)]
    pdf.add_page()

    # Day header band
    _fill_rect(pdf, 0, 0, _W, 20, color)

    num   = _txt(day.get("number"))
    date  = _txt(day.get("date"))
    theme = _txt(day.get("theme"))

    _font(pdf, fn, 10, bold=True, color=_WHITE)
    pdf.set_xy(_M, 3)
    pdf.cell(_W - 2 * _M, 7, f"DAY {num}   {date}", new_x="LMARGIN", new_y="NEXT")

    pdf.set_x(_M)
    _font(pdf, fn, 8, color=(220, 235, 255))
    pdf.cell(_W - 2 * _M, 5, theme)

    # Weather (right-aligned in header)
    weather = _txt(day.get("weather"))
    if weather:
        _font(pdf, fn, 7, color=(210, 230, 255))
        pdf.set_xy(_W - _M - 55, 6)
        pdf.multi_cell(55, 4, weather, align="R")

    pdf.set_y(24)

    for sec in day.get("sections", []):
        _section(pdf, sec, color, fn)

    # Daily total
    total = _txt(day.get("total_cost"))
    if total:
        y = pdf.get_y() + 3
        if y > 275:
            pdf.add_page()
            y = 15
        _fill_rect(pdf, _M, y, _W - 2 * _M, 10, _LIGHT)
        _font(pdf, fn, 8, bold=True, color=_BLUE)
        pdf.set_xy(_M + 3, y + 2)
        pdf.cell(_W - 2 * _M - 6, 5, f"Daily Total:  {total}", align="R")
        pdf.set_y(y + 12)


def _section(pdf: FPDF, sec: dict, day_color: tuple, fn: str):
    label = _txt(sec.get("label"))
    stime = _txt(sec.get("section_time") or sec.get("sectionTime"))

    # Section label row
    y = pdf.get_y() + 1
    if y > 272:
        pdf.add_page()
        y = 15
    _fill_rect(pdf, _M, y, _W - 2 * _M, 8, _LIGHT)

    # Colour square for section
    _fill_rect(pdf, _M + 2, y + 2, 4, 4, day_color)

    pdf.set_xy(_M + 9, y + 1)
    _font(pdf, fn, 8, bold=True, color=_TEXT)
    pdf.cell(90, 6, label)
    if stime:
        _font(pdf, fn, 7, color=_MUTED)
        pdf.cell(_W - _M - pdf.get_x(), 6, stime, align="R")
    pdf.set_y(y + 10)

    for act in sec.get("activities", []):
        _activity(pdf, act, fn)


def _activity(pdf: FPDF, act: dict, fn: str):
    time_  = _txt(act.get("time"))
    name   = _txt(act.get("name"))
    desc   = _txt(act.get("description"))
    addr   = _txt(act.get("address"))
    cost   = _txt(act.get("cost"))
    travel = _txt(act.get("travel"))

    # Estimate row height, page-break before if needed
    row_h = 6 + (4 if desc else 0) + (4 if addr else 0) + (4 if travel else 0) + 4
    if pdf.get_y() + row_h > 272:
        pdf.add_page()
        pdf.set_y(15)

    y0 = pdf.get_y() + 1

    # Time
    _font(pdf, fn, 7, bold=True, color=_MUTED)
    pdf.set_xy(_M, y0)
    pdf.cell(18, 5, time_)

    # Name
    name_x = _M + 20
    name_w = _W - name_x - _M - 28
    _font(pdf, fn, 9, bold=True, color=_TEXT)
    pdf.set_xy(name_x, y0)
    pdf.multi_cell(name_w, 5, name)

    # Cost (top-right)
    if cost:
        _font(pdf, fn, 8, bold=True, color=_BLUE)
        pdf.set_xy(_W - _M - 26, y0)
        pdf.multi_cell(26, 5, cost, align="R")

    # Details
    if desc:
        pdf.set_x(name_x)
        _font(pdf, fn, 7, color=_MUTED)
        pdf.multi_cell(name_w, 4, desc)

    if addr:
        pdf.set_x(name_x)
        _font(pdf, fn, 7, color=(90, 120, 175))
        pdf.multi_cell(name_w, 4, f"Dia chi: {addr}")

    if travel:
        pdf.set_x(name_x)
        _font(pdf, fn, 7, color=_ORANGE)
        pdf.multi_cell(name_w, 4, f"Di chuyen: {travel}")

    pdf.set_y(pdf.get_y() + 2)
    _hline(pdf, pdf.get_y())
    pdf.set_y(pdf.get_y() + 1)


# ---------------------------------------------------------------------------
# Accommodation card
# ---------------------------------------------------------------------------

def _acc_card(pdf: FPDF, acc: dict, fn: str):
    if not acc or not acc.get("name"):
        return
    y = pdf.get_y() + 4
    h = 36
    _fill_rect(pdf, _M, y, _W - 2 * _M, h, _CARD)
    pdf.set_draw_color(*_BLUE)
    pdf.set_line_width(0.4)
    pdf.rect(_M, y, _W - 2 * _M, h)
    _fill_rect(pdf, _M, y, 3, h, _BLUE)   # left accent bar

    tx = _M + 7
    pdf.set_xy(tx, y + 4)
    _font(pdf, fn, 7, color=_BLUE)
    pdf.cell(0, 4, "ACCOMMODATION", new_x="LMARGIN", new_y="NEXT")

    pdf.set_x(tx)
    _font(pdf, fn, 11, bold=True, color=_TEXT)
    pdf.cell(0, 6, _txt(acc.get("name")), new_x="LMARGIN", new_y="NEXT")

    parts = []
    if acc.get("address"):  parts.append(_txt(acc["address"]))
    if acc.get("price"):    parts.append(f"Rate: {_txt(acc['price'])}")
    if acc.get("total"):    parts.append(f"Total: {_txt(acc['total'])}")
    pdf.set_x(tx)
    _font(pdf, fn, 8, color=_MUTED)
    pdf.multi_cell(_W - tx - _M - 4, 4, "  |  ".join(parts))

    if acc.get("description"):
        pdf.set_x(tx)
        _font(pdf, fn, 7, color=_MUTED)
        pdf.multi_cell(_W - tx - _M - 4, 4, _txt(acc["description"]))

    pdf.set_y(y + h + 4)


# ---------------------------------------------------------------------------
# Cost summary page
# ---------------------------------------------------------------------------

def _summary_page(pdf: FPDF, data: dict, fn: str):
    cs  = data.get("cost_summary")  or {}
    acc = data.get("accommodation") or {}
    if not cs and not acc:
        return

    pdf.add_page()

    # Header
    _fill_rect(pdf, 0, 0, _W, 18, _NAVY)
    pdf.set_xy(_M, 5)
    _font(pdf, fn, 13, bold=True, color=_WHITE)
    pdf.cell(0, 8, "Cost Summary")
    pdf.set_y(22)

    _acc_card(pdf, acc, fn)

    if cs:
        pdf.ln(2)
        pdf.set_x(_M)
        _font(pdf, fn, 9, bold=True, color=_NAVY)
        pdf.cell(0, 6, "Breakdown", new_x="LMARGIN", new_y="NEXT")
        pdf.ln(1)

        rows = []
        if cs.get("accommodation_total"):
            rows.append(("Accommodation", _txt(cs["accommodation_total"])))
        for i, dt in enumerate(cs.get("daily_totals", []), 1):
            rows.append((f"Day {i}", _txt(dt)))

        lw = 100
        vw = _W - 2 * _M - lw

        for label, val in rows:
            y = pdf.get_y()
            _fill_rect(pdf, _M, y, _W - 2 * _M, 7, _CARD)
            pdf.set_xy(_M + 3, y + 1)
            _font(pdf, fn, 8, color=_TEXT)
            pdf.cell(lw, 5, label)
            _font(pdf, fn, 8, bold=True, color=_BLUE)
            pdf.cell(vw, 5, val, align="R")
            pdf.set_y(y + 8)

        # Grand total
        if cs.get("grand_total"):
            y = pdf.get_y() + 2
            _fill_rect(pdf, _M, y, _W - 2 * _M, 11, _NAVY)
            pdf.set_xy(_M + 3, y + 2)
            _font(pdf, fn, 9, bold=True, color=_WHITE)
            pdf.cell(lw, 6, "Grand Total")
            _font(pdf, fn, 10, bold=True, color=_ORANGE)
            pdf.cell(vw, 6, _txt(cs["grand_total"]), align="R")
            pdf.set_y(y + 14)

        # Budget note
        budget = _txt(cs.get("budget"))
        notes  = _txt(cs.get("notes"))
        if budget or notes:
            pdf.ln(4)
            by = pdf.get_y()
            _fill_rect(pdf, _M, by, _W - 2 * _M, 14, (238, 247, 255))
            pdf.set_xy(_M + 4, by + 3)
            _font(pdf, fn, 8, color=_MUTED)
            if budget:
                pdf.cell(0, 4, f"Budget: {budget}", new_x="LMARGIN", new_y="NEXT")
            if notes:
                pdf.set_x(_M + 4)
                _font(pdf, fn, 8, bold=True, color=_BLUE)
                pdf.cell(0, 4, notes, new_x="LMARGIN", new_y="NEXT")


# ---------------------------------------------------------------------------
# Footer on every page (except cover)
# ---------------------------------------------------------------------------

class _PDF(FPDF):
    def __init__(self, fn: str, *a, **kw):
        super().__init__(*a, **kw)
        self._fn = fn
        self._is_cover = True   # first page = cover → no footer

    def header(self):
        # reset flag after first page
        if self._is_cover and self.page > 1:
            self._is_cover = False

    def footer(self):
        if self._is_cover:
            return
        self.set_y(-11)
        self.set_font(self._fn, size=7)
        self.set_text_color(*_MUTED)
        self.cell(0, 5, str(self.page_no()), align="C")


# ---------------------------------------------------------------------------
# Public entry point
# ---------------------------------------------------------------------------

def generate_pdf(data: dict) -> bytes:
    """Return raw PDF bytes for *data* (itinerary JSON dict)."""
    reg, bold = _find_fonts()
    use_core  = reg is None
    fn        = "Helvetica" if use_core else "CustomFont"

    pdf = _PDF(fn=fn, orientation="P", unit="mm", format="A4")
    pdf.set_auto_page_break(auto=True, margin=15)

    if not use_core:
        try:
            pdf.add_font(fn, fname=reg)
            if bold:
                pdf.add_font(fn, style="B", fname=bold)
        except Exception:
            # Font load failed – fall back to core font silently
            fn = "Helvetica"
            pdf._fn = fn

    _cover(pdf, data, fn)
    for i, day in enumerate(data.get("days", [])):
        _day_page(pdf, day, i, fn)
    _summary_page(pdf, data, fn)

    return bytes(pdf.output())
