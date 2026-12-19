"""Stylesheet for the modern "Dark Control Center" UI.

Color tokens mirror the design prototype
(design_prototype/dark_control_center_full.html). A light variant is
provided for ``ui.display_mode == "light"`` so the modern layout respects
the existing display-mode setting.

All rules are objectName-based (``#sidebar``, ``#navItem``, ``#panel`` …)
so they only affect widgets of the modern window and never leak into the
shared dialogs.
"""

import os
import tempfile

from PyQt6.QtCore import QPointF, Qt
from PyQt6.QtGui import QColor, QPainter, QPixmap
from PyQt6.QtWidgets import QApplication

from wol_app.utils import get_resource_path

_ARROW_DIR = os.path.join(tempfile.gettempdir(), "wol_modern_arrows")

# UI font stack used by the global ``QWidget`` rule (see below).
#
# Two things have to hold at the same time, and the ORDER of the families is
# what makes both work:
#
# 1. Color emoji. The modern UI draws several glyphs as emoji (device tiles
#    🖥️ 🪟 📊, edit/delete ✏️ 🗑️, sidebar 💻 🔧 🕒 📋). Qt >= 6.7
#    resolves those to a color-emoji font automatically, but Qt 6.4 (the distro
#    PyQt6 the .deb runs against) leaves them monochrome when the requested
#    family has no color glyph — so the tiles render black-and-white on Ubuntu.
#    Listing the color-emoji fonts explicitly fixes them on both generations.
#
# 2. Normal text must NOT come from an emoji font. Qt picks the FIRST family
#    that contains a glyph for a code point, and the color-emoji fonts DO
#    contain digits and letters. On Ubuntu "Segoe UI" is not installed, so an
#    emoji font listed directly after it becomes the primary font and every
#    digit/letter renders in the (wide, monospaced-looking) emoji face.
#    Same trap on macOS: none of "Segoe UI" / "Noto Sans" / "Ubuntu" exists
#    there either, so without macOS families in the stack Qt resolves to
#    "Apple Color Emoji" and every label gets huge letter gaps. The concrete
#    text families (incl. the macOS system fonts) therefore come first and
#    the emoji fonts only after them; "sans-serif" stays last as the
#    platform fallback.
_UI_FONT_STACK = (
    '"Segoe UI", "SF Pro Text", ".AppleSystemUIFont", "Helvetica Neue", '
    '"Noto Sans", "Ubuntu", '
    '"Noto Color Emoji", "Apple Color Emoji", "Segoe UI Emoji", '
    'sans-serif'
)


def app_icon_pixmap(size: int) -> QPixmap | None:
    """Load the app logo scaled to ``size``×``size`` (or None).

    Used for the in-app logo tiles (sidebar + about screen). Prefers the
    high-resolution ``icon_modern.png`` and falls back to the ``.ico``
    variants when the PNG is not bundled.
    """
    for name in ("icon_modern.png", "icon_modern.ico", "icon.ico"):
        path = get_resource_path(name)
        if os.path.exists(path):
            pix = QPixmap(path)
            if not pix.isNull():
                return pix.scaled(
                    size, size,
                    Qt.AspectRatioMode.KeepAspectRatio,
                    Qt.TransformationMode.SmoothTransformation,
                )
    return None


#: Dot colour per inference state for the tray overlay. Same palette as the
#: status-pill badge (llama-orange / text-dim grey / amber "unknown").
_INFER_TRAY_COLORS = {
    "active": "#f97316",
    "idle": "#9aa0ab",
    "warn": "#f59e0b",
    "warn_key": "#f59e0b",
    "not_started": "#f59e0b",
    "blocked": "#e0485a",
}


def tray_icon_with_inference(base: QPixmap, state: str) -> QPixmap:
    """App icon with the inference dot overlay for the notification area.

    Mirrors the status-pill badge semantics (host protocol v9) but for the
    ONE device the tray follows (the local machine). Every state is a FILLED
    dot and only the colour differs — orange = a job runs right now, grey =
    the watched server is up but idle, amber = activity not measurable /
    service not running, red = the host reports its API up but this PC
    cannot reach the port. Any other state (incl. "none"/"hidden") returns
    the base icon unchanged.

    A filled dot for all states (2.7.4) instead of the older hollow amber
    ring: at notification-area size (24 px logical, 36 px at 150 % scaling)
    a ring collapses into an unrecognisable blob, so the shape carried no
    information anyway. Colour plus the tooltip line is what distinguishes
    the states here.

    The dot sits at the bottom-right with a dark knockout ring so it stays
    readable on light and dark taskbars alike.

    Two sizing traps, both learned from Fractal (2560x1600 at 150 %):

    * Sizing is DEVICE-INDEPENDENT. On a scaled display
      ``QIcon.pixmap(64, 64)`` is 96 physical px wide with
      ``devicePixelRatio() == 1.5`` while ``QPainter`` addresses logical px;
      geometry derived from ``pix.width()`` put the centre outside the 64 px
      canvas and left only a clipped sliver (dot invisible ≠100 % scaling).
    * The overlay must FIT the canvas. Placing the centre at a fixed 0.8 of
      the side leaves the knockout ring hanging over the edge, and the dot
      then reads as a wedge cut off at the corner. The centre is derived
      from the ring's outer radius, so it is always tangent to the edge.
    """
    pix = QPixmap(base)
    color = _INFER_TRAY_COLORS.get(state)
    if pix.isNull() or color is None:
        return pix

    dpr = pix.devicePixelRatio() or 1.0
    w = pix.width() / dpr
    h = pix.height() / dpr
    s = min(w, h)
    r = 0.19 * s
    ring = r + 0.05 * s
    cx = w - ring
    cy = h - ring

    painter = QPainter(pix)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)

    # Knockout ring: separates the dot from the icon and the taskbar.
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(QColor(18, 20, 26))  # #12141a console background
    painter.drawEllipse(QPointF(cx, cy), ring, ring)

    painter.setBrush(QColor(color))
    painter.drawEllipse(QPointF(cx, cy), r, r)
    painter.end()
    return pix


def _svg_url(name: str, svg: str) -> str:
    """Write an SVG once to the shared temp dir and return its file URL.

    Forward slashes: backslashes are escape characters inside QSS url()
    strings, while Qt on Windows accepts '/' in file paths.
    """
    os.makedirs(_ARROW_DIR, exist_ok=True)
    path = os.path.join(_ARROW_DIR, name)
    if not os.path.exists(path):
        with open(path, "w", encoding="utf-8") as f:
            f.write(svg)
    return path.replace("\\", "/")


def _arrow_url(direction: str, color: str) -> str:
    """Return a file URL of a chevron SVG for spinbox/combobox arrows.

    Qt6 does not render the CSS border-triangle trick for
    ``QSpinBox::up-arrow`` / ``QComboBox::down-arrow`` (it shows a
    filled rectangle instead), so the arrows are drawn as small SVG
    chevrons that the QSS references via ``image: url(...)``.
    The PyQt6 venv ships qsvg.dll, so SVG images work in QSS.
    """
    if direction == "up":
        d = "M2 6.5 L5 3.5 L8 6.5"
    else:
        d = "M2 3.5 L5 6.5 L8 3.5"
    svg = (
        '<svg xmlns="http://www.w3.org/2000/svg" width="10" height="10">'
        f'<path d="{d}" fill="none" stroke="{color}" stroke-width="1.6" '
        'stroke-linecap="round" stroke-linejoin="round"/></svg>'
    )
    return _svg_url(f"chevron_{direction}_{color.lstrip('#')}.svg", svg)


def _refresh_url(color: str, glyph_px: int = 16, canvas: int = 36) -> str:
    """Return a file URL of a refresh (circular arrow) SVG glyph.

    Used by the devices-view toolbar refresh button. A font glyph such as
    U+27F3 renders small, faint and font-dependent, so the arrow is drawn
    as a stroke-based SVG (feather "rotate-cw" path) that the QSS
    references via ``image: url(...)``.

    The transparent canvas is the button size (``canvas`` px) and the arrow
    is centred at ``glyph_px``. Qt then draws the QSS ``image`` 1:1, so the
    glyph appears at exactly ``glyph_px`` instead of being stretched to the
    whole button.
    """
    scale = glyph_px / 24.0
    off = (canvas - glyph_px) / 2.0
    svg = (
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{canvas}" '
        f'height="{canvas}" viewBox="0 0 {canvas} {canvas}" fill="none">'
        f'<g transform="translate({off},{off}) scale({scale})">'
        f'<polyline points="23 4 23 10 17 10" stroke="{color}" '
        'stroke-width="2" stroke-linecap="round" stroke-linejoin="round"/>'
        f'<path d="M20.49 15a9 9 0 1 1-2.12-9.36L23 10" stroke="{color}" '
        'stroke-width="2" stroke-linecap="round" stroke-linejoin="round"/>'
        "</g></svg>"
    )
    return _svg_url(f"refresh_{glyph_px}_{color.lstrip('#')}.svg", svg)


def _glyph_canvas(color: str, paths: str, name: str,
                  glyph_px: int = 16, canvas: int = 36) -> str:
    """Wrap 24x24 feather-style ``paths`` into a centered ``canvas`` SVG.

    Same 1:1 rendering trick as :func:`_refresh_url`: the transparent
    canvas equals the button size so the QSS ``image`` is not stretched.
    """
    scale = glyph_px / 24.0
    off = (canvas - glyph_px) / 2.0
    svg = (
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{canvas}" '
        f'height="{canvas}" viewBox="0 0 {canvas} {canvas}" fill="none">'
        f'<g transform="translate({off},{off}) scale({scale})">'
        f'{paths}</g></svg>'
    )
    return _svg_url(f"{name}_{glyph_px}_{color.lstrip('#')}.svg", svg)


def _list_view_url(color: str, glyph_px: int = 16, canvas: int = 36) -> str:
    """Three horizontal lines (feather "menu") — switch to list view."""
    paths = (
        f'<line x1="3" y1="6" x2="21" y2="6" stroke="{color}" '
        'stroke-width="2" stroke-linecap="round"/>'
        f'<line x1="3" y1="12" x2="21" y2="12" stroke="{color}" '
        'stroke-width="2" stroke-linecap="round"/>'
        f'<line x1="3" y1="18" x2="21" y2="18" stroke="{color}" '
        'stroke-width="2" stroke-linecap="round"/>'
    )
    return _glyph_canvas(color, paths, "list_view", glyph_px, canvas)


def _grid_view_url(color: str, glyph_px: int = 16, canvas: int = 36) -> str:
    """Four tiles (feather "grid") — switch to card/grid view."""
    rects = "".join(
        f'<rect x="{x}" y="{y}" width="7" height="7" rx="1.5" '
        f'stroke="{color}" stroke-width="2"/>'
        for x, y in ((3, 3), (14, 3), (3, 14), (14, 14))
    )
    return _glyph_canvas(color, rects, "grid_view", glyph_px, canvas)


def _bolt_url(color: str, glyph_px: int = 13, canvas: int = 15,
              slash: str = "") -> str:
    """Filled lightning bolt (feather "zap") for the inference badge.

    The devices view shows this glyph inside the status pill (left of the
    online dot) while a watched inference server on the host has requests
    in flight (host protocol v9 ``requests_active``). Filled, not stroked —
    at 13 px a stroke outline reads as noise.

    ``slash`` draws the diagonal "not measurable" strike through the bolt.
    Its knockout stroke uses that colour, which must be the surface the bolt
    sits on (the pill background) so the strike reads as a cut, not as a
    third colour. Amber alone was too close to the llama-orange "active"
    bolt to tell the two states apart at 13 px.
    """
    paths = (
        f'<path d="M13 2 3 14h7l-1 8 11-13h-7l1-7z" fill="{color}" '
        'stroke="none"/>'
    )
    if slash:
        # knockout first, then the strike itself on top of it. The widths are
        # deliberately chunky: the glyph renders at 13 px, so anything below
        # ~1.5 device px disappears.
        paths += (
            f'<path d="M4.5 3.5 19.5 20.5" stroke="{slash}" stroke-width="6" '
            'stroke-linecap="round"/>'
            f'<path d="M4.5 3.5 19.5 20.5" stroke="{color}" stroke-width="2.8" '
            'stroke-linecap="round"/>'
        )
    name = "infer_bolt_slash" if slash else "infer_bolt"
    return _glyph_canvas(color, paths, name, glyph_px, canvas)


def _checkmark_url(color: str) -> str:
    """Return a file URL of a checkmark SVG for checked checkbox indicators."""
    svg = (
        '<svg xmlns="http://www.w3.org/2000/svg" width="12" height="12" '
        'viewBox="0 0 12 12">'
        f'<path d="M2.5 6.5 L5 9 L9.5 3.5" fill="none" stroke="{color}" '
        'stroke-width="2" stroke-linecap="round" stroke-linejoin="round"/>'
        "</svg>"
    )
    return _svg_url(f"checkmark_{color.lstrip('#')}.svg", svg)


def _power_url(color: str, glyph_px: int = 18, canvas: int = 36) -> str:
    """Power symbol (feather "power"): circle broken by a vertical line.

    Used by the list-view wake/shutdown icon button (accent color while
    offline → wake, danger color while online → shutdown).
    """
    paths = (
        f'<path d="M18.36 6.64a9 9 0 1 1-12.73 0" stroke="{color}" '
        'stroke-width="2" stroke-linecap="round" stroke-linejoin="round"/>'
        f'<line x1="12" y1="2" x2="12" y2="12" stroke="{color}" '
        'stroke-width="2" stroke-linecap="round" stroke-linejoin="round"/>'
    )
    return _glyph_canvas(color, paths, "power", glyph_px, canvas)


# ── Dark tokens (prototype) ──────────────────────────────────────────────
DARK = {
    "bg": "#0f1115",
    "surface": "#1a1d24",
    "surface_hover": "#232733",
    "border": "#2c303a",
    "text": "#e6e8ee",
    "text_dim": "#9aa0ab",
    # Faintest text level: subordinate tags such as the "(entladen)" suffix
    # of a model the server lists without loading (still AA on the dark bg).
    "text_faint": "#7c838f",
    "accent": "#00b8a9",
    "accent_dark": "#006b63",
    "accent_text": "#032019",
    "online": "#22c55e",
    "offline": "#ef4444",
    "unknown": "#f59e0b",
    "danger": "#e0485a",
    "blue": "#60a5fa",
    # Dashboard gauges (prototype --cpu/--ram/--gpu/--vram): cpu reuses the
    # accent, ram the blue token; only the violet GPU color is dashboard-only.
    "gauge_cpu": "#00b8a9",
    "gauge_ram": "#60a5fa",
    "gauge_gpu": "#a78bfa",
    "gauge_vram": "#f59e0b",
    # Watched-process chips/rows (prototype --svc, llama-orange)
    "svc": "#f97316",
    "console_bg": "#12141a",
}

# ── Light variant (same structure, light surfaces) ───────────────────────
LIGHT = {
    "bg": "#f3f4f7",
    "surface": "#ffffff",
    "surface_hover": "#eef0f4",
    "border": "#d8dbe2",
    "text": "#1b1e24",
    "text_dim": "#5b6270",
    # Faintest text level: subordinate tags such as the "(entladen)" suffix
    # of a model the server lists without loading (still AA on white).
    "text_faint": "#6e7684",
    "accent": "#009688",
    "accent_dark": "#00695f",
    "accent_text": "#ffffff",
    "online": "#16a34a",
    "offline": "#dc2626",
    "unknown": "#d97706",
    "danger": "#dc2637",
    "blue": "#2563eb",
    "gauge_cpu": "#009688",
    "gauge_ram": "#2563eb",
    "gauge_gpu": "#7c3aed",
    "gauge_vram": "#d97706",
    "svc": "#ea580c",
    "console_bg": "#f7f8fa",
}


def modern_stylesheet(t: dict) -> str:
    """Build the QSS for the modern UI from a token dict."""
    return f"""
/* ── Window base ─────────────────────────────────────────────────────── */
QMainWindow, #modernCentral {{ background: {t['bg']}; }}
QWidget {{ color: {t['text']}; font-family: {_UI_FONT_STACK}; font-size: 13px; }}
/* ── Sidebar ─────────────────────────────────────────────────────────── */
#sidebar {{
    background: {t['surface']};
    border-right: 1px solid {t['border']};
}}
/* Drag handle between sidebar and content (accent on hover — mirrors the
   .resizer in design_prototype/Sidebar.html). */
QSplitter#modernSplitter {{ border: none; }}
QSplitter#modernSplitter::handle {{ background: {t['bg']}; width: 5px; }}
QSplitter#modernSplitter::handle:hover,
QSplitter#modernSplitter::handle:pressed {{ background: {t['accent']}; }}
/* App icon doubles as the collapse toggle (v4: no separate arrow button). */
#logoMark {{
    background: transparent; border: none; border-radius: 12px;
}}
#logoMark:hover {{ background: rgba(0, 184, 169, 0.22); }}
#logoText {{ color: {t['text']}; font-weight: 600; font-size: 15px; }}
#sectionLabel {{
    color: {t['text_dim']}; font-size: 10px; font-weight: 600;
    letter-spacing: 1px; padding: 8px 12px 4px 12px;
}}
#navItem {{
    background: transparent; border: none; text-align: left;
    padding: 10px 12px; border-radius: 10px;
    color: {t['text_dim']}; font-size: 14px;
}}
#navItem:hover {{ background: {t['surface_hover']}; color: {t['text']}; }}
#navItem:checked {{
    background: rgba(0, 184, 169, 0.14); color: {t['accent']}; font-weight: 600;
}}
/* Icon-only mode (sidebar collapsed): center the emoji, drop side padding. */
#navItem[collapsed="true"] {{ text-align: center; padding: 10px 0; }}
#navSeparator {{ background: {t['border']}; max-height: 1px; border: none; }}

/* ── Page header ─────────────────────────────────────────────────────── */
#pageTitle {{ font-size: 21px; font-weight: 600; color: {t['text']}; }}
#pageSubtitle {{ color: {t['text_dim']}; font-size: 12px; }}
#sectionHeading {{
    color: {t['text_dim']}; font-size: 14px; font-weight: 600;
    margin-top: 8px;
}}

/* ── Buttons ─────────────────────────────────────────────────────────── */
QPushButton {{
    background: {t['surface']}; color: {t['text']};
    border: 1px solid {t['border']}; border-radius: 9px;
    padding: 8px 14px; font-size: 13px; font-weight: 600;
}}
QPushButton:hover {{ background: {t['surface_hover']}; }}
QPushButton:disabled {{ color: {t['text_dim']}; }}
QPushButton#primaryButton {{
    background: {t['accent']}; color: {t['accent_text']}; border: none;
}}
QPushButton#primaryButton:hover {{ background: {t['accent_dark']}; color: #ffffff; }}
QPushButton#primaryButton:disabled {{ background: {t['border']}; color: {t['text_dim']}; }}
QPushButton#dangerButton {{
    background: transparent; color: {t['danger']};
    border: 1px solid {t['danger']};
}}
QPushButton#dangerButton:hover {{ background: {t['danger']}; color: #ffffff; }}
QPushButton#wakeButton {{
    background: transparent; color: {t['accent']};
    border: 1px solid {t['accent']}; border-radius: 8px;
    padding: 5px 12px; font-size: 12px;
}}
QPushButton#wakeButton:hover {{ background: {t['accent']}; color: {t['accent_text']}; }}
/* Card action button while the device is online (prototype .btn.danger) */
QPushButton#shutdownButton {{
    background: transparent; color: {t['danger']};
    border: 1px solid {t['danger']}; border-radius: 8px;
    padding: 5px 12px; font-size: 12px;
}}
QPushButton#shutdownButton:hover {{ background: {t['danger']}; color: #ffffff; }}
QPushButton#shutdownButton:disabled {{ color: {t['text_dim']}; border-color: {t['border']}; }}
QPushButton#iconBtn {{
    background: transparent; border: none; padding: 4px 8px;
    font-size: 14px; border-radius: 8px;
}}
QPushButton#iconBtn:hover {{ background: {t['surface_hover']}; }}
/* Refresh button (devices toolbar): visible surface tile + SVG glyph so
   the icon reads clearly instead of a faint font glyph. */
QPushButton#refreshButton {{
    background: {t['surface']}; border: 1px solid {t['border']};
    border-radius: 9px; padding: 0px;
    image: url("{_refresh_url(t['text_dim'])}");
}}
QPushButton#refreshButton:hover {{
    background: {t['surface_hover']}; border-color: {t['accent']};
    image: url("{_refresh_url(t['text'])}");
}}
/* View-mode toggle (devices toolbar): three lines while the card grid is
   active (click → list), four tiles while the list is active (click →
   grid). The objectName swap in DevicesView picks the glyph. */
QPushButton#viewListButton {{
    background: {t['surface']}; border: 1px solid {t['border']};
    border-radius: 9px; padding: 0px;
    image: url("{_list_view_url(t['text_dim'])}");
}}
QPushButton#viewListButton:hover {{
    background: {t['surface_hover']}; border-color: {t['accent']};
    image: url("{_list_view_url(t['text'])}");
}}
QPushButton#viewGridButton {{
    background: {t['surface']}; border: 1px solid {t['border']};
    border-radius: 9px; padding: 0px;
    image: url("{_grid_view_url(t['text_dim'])}");
}}
QPushButton#viewGridButton:hover {{
    background: {t['surface_hover']}; border-color: {t['accent']};
    image: url("{_grid_view_url(t['text'])}");
}}
/* List-row action button: power glyph, wake (accent) ↔ shutdown (danger).
   The objectName swap in DeviceListRow.set_status() picks color + glyph;
   hover fills the tile like #wakeButton / #shutdownButton do for the text
   buttons in the card view. */
QPushButton#wakeIconButton {{
    background: transparent; border: 1px solid {t['accent']};
    border-radius: 10px; padding: 0px;
    image: url("{_power_url(t['accent'])}");
}}
QPushButton#wakeIconButton:hover {{
    background: {t['accent']};
    image: url("{_power_url(t['accent_text'])}");
}}
QPushButton#wakeIconButton:disabled {{
    border-color: {t['border']};
    image: url("{_power_url(t['text_dim'])}");
}}
QPushButton#shutdownIconButton {{
    background: transparent; border: 1px solid {t['danger']};
    border-radius: 10px; padding: 0px;
    image: url("{_power_url(t['danger'])}");
}}
QPushButton#shutdownIconButton:hover {{
    background: {t['danger']};
    image: url("{_power_url('#ffffff')}");
}}
QPushButton#shutdownIconButton:disabled {{
    border-color: {t['border']};
    image: url("{_power_url(t['text_dim'])}");
}}

/* ── Dialogs (QDialog / QMessageBox) ─────────────────────────────────── */
/* Without these rules every QDialog falls back to the native gray system
   palette, which clashes with the control-center look. Dialogs use the
   window background (bg) so they read as a continuation of the main
   window; inputs (surface) stand out against it. */
QDialog {{ background: {t['bg']}; }}
QMessageBox {{ background: {t['bg']}; }}
QMessageBox QLabel {{ color: {t['text']}; background: transparent; }}

/* ── Panels / cards ──────────────────────────────────────────────────── */
#panel {{
    background: {t['surface']};
    border: 1px solid {t['border']}; border-radius: 14px;
}}
#deviceGrid {{ background: transparent; }}
/* Device status cards (prototype .card): surface tile, accent hover border */
#deviceCard {{
    background: {t['surface']};
    border: 1px solid {t['border']}; border-radius: 14px;
}}
#deviceCard:hover {{
    background: {t['surface_hover']}; border-color: {t['accent']};
}}
#scanRow, #deviceRow, #scheduleRow, #logRow {{ background: transparent; }}
#scanRow:hover, #deviceRow:hover, #scheduleRow:hover, #logRow:hover {{ background: {t['surface_hover']}; }}
#rowSeparator {{ background: {t['border']}; max-height: 1px; border: none; }}
#rowTitle {{ color: {t['text']}; font-size: 14px; font-weight: 600; }}
#rowTitleDisabled {{ color: {t['text_dim']}; font-size: 14px; font-weight: 600; }}
#rowMono {{
    color: {t['text_dim']}; font-family: Consolas, monospace; font-size: 12px;
}}
#svcModelUnloaded {{
    color: {t['text_faint']}; font-family: Consolas, monospace;
    font-size: 11px; font-style: italic;
}}

/* ── Config merge / load-from-host wizard ────────────────────────────── */
#stepIdle {{ color: {t['text_dim']}; font-size: 11px; font-weight: 600; }}
#stepActive {{ color: {t['accent']}; font-size: 11px; font-weight: 700; }}
#stepDone {{ color: {t['text']}; font-size: 11px; font-weight: 600; }}
#mergeSource {{ color: {t['text']}; font-size: 13px; font-weight: 600; }}
#mergeSourceMono {{
    color: {t['text_dim']}; font-family: Consolas, monospace; font-size: 12px;
}}
#mergeBanner {{
    background: {t['surface']};
    border: 1px solid {t['border']}; border-radius: 10px;
    color: {t['text_dim']}; padding: 10px 12px;
}}
#mergeBannerError {{
    background: {t['surface']};
    border: 1px solid {t['danger']}; border-radius: 10px;
    color: {t['danger']}; padding: 10px 12px;
}}
#mergeBannerWarn {{
    background: rgba(245, 158, 11, 0.07);
    border: 1px solid rgba(245, 158, 11, 0.45); border-radius: 10px;
    color: {t['text_dim']}; padding: 10px 12px;
}}
#mergeChips {{ color: {t['text_dim']}; font-size: 12px; }}
#mergeColHead {{ color: {t['text_faint']}; font-size: 11px; font-weight: 600; }}
#tagNew {{
    background: rgba(0, 184, 169, 0.14); color: {t['accent']};
    border-radius: 6px; padding: 1px 7px; font-size: 11px; font-weight: 600;
}}
#tagUpdated {{
    background: rgba(245, 158, 11, 0.15); color: {t['unknown']};
    border-radius: 6px; padding: 1px 7px; font-size: 11px; font-weight: 600;
}}
#tagUnchanged {{
    background: {t['surface_hover']}; color: {t['text_dim']};
    border-radius: 6px; padding: 1px 7px; font-size: 11px; font-weight: 600;
}}
#tagInvalid {{
    background: rgba(224, 72, 90, 0.15); color: {t['danger']};
    border-radius: 6px; padding: 1px 7px; font-size: 11px; font-weight: 600;
}}
#tagKeeps {{
    background: {t['surface_hover']}; color: {t['text_faint']};
    border-radius: 6px; padding: 1px 7px; font-size: 11px; font-weight: 600;
}}
/* Push preview: device ticked off — it is never sent to the target */
#tagSkipped {{
    background: transparent; color: {t['text_faint']};
    border: 1px dashed {t['border']};
    border-radius: 6px; padding: 0 6px; font-size: 11px; font-weight: 600;
}}
#mergePwNote {{ color: {t['text_faint']}; font-size: 11px; font-style: italic; }}
#mergeChanges {{ color: {t['text_dim']}; font-size: 12px; }}
#mergeSummary {{ color: {t['text']}; font-size: 13px; font-weight: 600; }}

/* ── Load-from-host: known-device picker ─────────────────────────────── */
#loadTabIdle {{
    background: {t['bg']}; color: {t['text_dim']};
    border: 1px solid {t['border']}; border-radius: 8px;
    padding: 7px 16px; font-size: 13px; font-weight: 600;
}}
#loadTabIdle:hover {{ background: {t['surface_hover']}; color: {t['text']}; }}
#loadTabOn {{
    background: rgba(0, 184, 169, 0.16); color: {t['accent']};
    border: 1px solid rgba(0, 184, 169, 0.45); border-radius: 8px;
    padding: 7px 16px; font-size: 13px; font-weight: 700;
}}
#loadPickList {{
    background: {t['bg']}; border: 1px solid {t['border']}; border-radius: 10px;
    color: {t['text']}; font-size: 13px; padding: 4px; outline: none;
}}
#loadPickList::item {{ padding: 8px 10px; border-radius: 8px; color: {t['text']}; }}
#loadPickList::item:hover {{ background: {t['surface_hover']}; }}
#loadPickList::item:selected {{
    background: rgba(0, 184, 169, 0.12); color: {t['text']};
    border-left: 3px solid {t['accent']};
}}
#loadPickList::item:disabled {{ color: {t['text_faint']}; }}
#loadResetBtn {{
    background: transparent; border: none; color: {t['text_dim']};
    font-size: 12px; text-decoration: underline;
}}
#loadResetBtn:hover {{ color: {t['text']}; }}
QLineEdit[prefilled="1"] {{
    border: 1px solid rgba(0, 184, 169, 0.55);
    background: rgba(0, 184, 169, 0.05);
}}

/* ── Device dashboard (metrics + batches) ────────────────────────────── */
#metricCard {{
    background: {t['surface']};
    border: 1px solid {t['border']}; border-radius: 14px;
}}
#gaugeValue {{
    color: {t['text']}; font-size: 19px; font-weight: 700;
    background: transparent;
}}
#gaugeUnit {{
    color: {t['text_dim']}; font-size: 11px; font-weight: 400;
    background: transparent;
}}
#metricTitle {{
    color: {t['text_dim']}; font-size: 11px; font-weight: 600;
    letter-spacing: 0.6px;
}}
#metricDot {{ border-radius: 4px; max-width: 8px; max-height: 8px; }}
#backButton {{
    background: {t['surface']}; color: {t['text_dim']};
    border: 1px solid {t['border']}; border-radius: 9px;
    padding: 8px 12px; font-size: 13px; font-weight: 600;
}}
#backButton:hover {{ background: {t['surface_hover']}; color: {t['text']}; }}
/* Prev/next device arrows next to the dashboard back button */
#navArrowButton {{
    background: {t['surface']}; color: {t['text_dim']};
    border: 1px solid {t['border']}; border-radius: 9px;
    padding: 8px 0; font-size: 15px; font-weight: 600;
    min-width: 34px;
}}
#navArrowButton:hover {{ background: {t['surface_hover']}; color: {t['text']}; }}
#navArrowButton:disabled {{ color: {t['border']}; background: {t['surface']}; }}
#posBadge {{
    background: {t['surface_hover']}; color: {t['text_dim']};
    border-radius: 10px; padding: 0 8px;
    font-size: 11px; font-weight: 600; font-family: Consolas, monospace;
}}
#codeEdit, #consoleEdit {{
    background: {t['console_bg']}; color: {t['text']};
    border: 1px solid {t['border']}; border-radius: 10px;
    font-family: Consolas, monospace; font-size: 13px;
    selection-background-color: {t['accent']};
}}
#codeEdit:focus {{ border-color: {t['accent']}; }}
#consoleEdit {{ color: {t['text']}; }}
#statusLine {{ color: {t['text_dim']}; font-size: 12px; }}
#batchItem {{ background: transparent; border: none; text-align: left; padding: 0px; border-radius: 10px; }}
#batchItem:hover {{ background: {t['surface_hover']}; }}
#batchItemTitle {{ color: {t['text']}; font-size: 13px; font-weight: 600; }}
#batchItemMeta {{ color: {t['text_dim']}; font-size: 11px; font-family: Consolas, monospace; }}
QListWidget#batchList {{
    background: transparent; border: none; outline: none;
}}
QListWidget#batchList::item {{
    background: transparent; border: none; border-radius: 10px;
    padding: 6px 8px 6px 12px; margin: 1px 4px;
}}
QListWidget#batchList::item:hover {{ background: {t['surface_hover']}; }}
QListWidget#batchList::item:selected {{
    background: rgba(0, 184, 169, 0.14); color: {t['accent']};
}}
/* Batch-copy dialog picker: bordered box with master row + scrollable rows.
   Padding of #batchItem is 0 — insets come from the row layouts so the
   master checkbox and every row checkbox line up vertically. */
#batchListBox {{
    background: {t['surface']}; border: 1px solid {t['border']};
    border-radius: 10px;
}}
#batchMasterRow {{ background: transparent; border: none; }}
#batchListSep {{ background: {t['border']}; max-height: 1px; border: none; }}
QScrollArea#batchScroll {{ background: transparent; border: none; }}
QScrollArea#batchScroll > QWidget {{ background: transparent; }}
#batchListInner {{ background: transparent; }}

/* ── Status tiles (badges) ───────────────────────────────────────────── */
#badgeOnline, #badgeOffline, #badgeUnknown {{
    border-radius: 10px; padding: 0 10px;
    font-size: 12px; font-weight: 600;
}}
#badgeOnline {{ background: rgba(34, 197, 94, 0.15); color: {t['online']}; }}
#badgeOffline {{ background: rgba(239, 68, 68, 0.15); color: {t['offline']}; }}
#badgeUnknown {{ background: rgba(245, 158, 11, 0.15); color: {t['unknown']}; }}

/* ── Watched-process chips + services panel (dashboard) ──────────────── */
/* No box padding here: the chips are hidden at construction and Qt applies
   QSS box-model properties only after the first visible polish, so the
   padding lives in ServiceChip.setContentsMargins (dashboard_view.py). */
#svcChipRunning, #svcChipProbing, #svcChipInactive {{
    border-radius: 10px;
    font-size: 12px; font-weight: 600;
}}
#svcChipRunning {{ background: rgba(34, 197, 94, 0.15); color: {t['online']}; }}
#svcChipProbing {{ background: rgba(245, 158, 11, 0.15); color: {t['unknown']}; }}
#svcChipInactive {{ background: rgba(154, 160, 171, 0.10); color: {t['text_dim']}; }}
#svcRow {{ background: transparent; border: none; }}
#svcIcon {{
    font-size: 19px; background: {t['surface_hover']};
    border: 1px solid {t['border']}; border-radius: 12px;
}}
#svcName {{ color: {t['text']}; font-size: 14px; font-weight: 600; }}
#svcStatusRunning {{ color: {t['online']}; font-size: 12px; }}
#svcStatusWarn {{ color: {t['unknown']}; font-size: 12px; }}
#svcStatusOff {{ color: {t['text_dim']}; font-size: 12px; }}
#svcApiInfo {{
    color: {t['text_dim']}; font-family: Consolas, monospace; font-size: 11px;
}}

/* ── Log level badges (prototype .level) ─────────────────────────────── */
#badgeInfo, #badgeWarn, #badgeError {{
    border-radius: 6px; padding: 0 8px;
    font-size: 11px; font-weight: 700;
}}
#badgeInfo {{ background: rgba(59, 130, 246, 0.15); color: {t['blue']}; }}
#badgeWarn {{ background: rgba(245, 158, 11, 0.15); color: {t['unknown']}; }}
#badgeError {{ background: rgba(239, 68, 68, 0.15); color: {t['offline']}; }}
#logTime {{
    color: {t['text_dim']}; font-family: Consolas, monospace; font-size: 12px;
}}
#logDevice {{ color: {t['text_dim']}; font-size: 13px; }}
#logMsg {{ color: {t['text']}; font-size: 13px; }}

/* ── Action tiles (edit / delete) ────────────────────────────────────── */
QPushButton#tileButton, QPushButton#tileDanger {{
    background: {t['surface_hover']}; color: {t['text_dim']};
    border: 1px solid {t['border']}; border-radius: 10px;
    padding: 0px; font-size: 14px;
}}
QPushButton#tileButton:hover {{
    background: {t['accent']}; color: {t['accent_text']};
    border: 1px solid {t['accent']};
}}
QPushButton#tileDanger:hover {{
    background: {t['danger']}; color: #ffffff;
    border: 1px solid {t['danger']};
}}

/* ── Compact buttons (dashboard batch actions) ──────────────────────── */
QPushButton#smallButton {{
    padding: 4px 12px; font-size: 12px; border-radius: 7px;
    min-height: 18px;
}}
QPushButton#smallDanger {{
    background: {t['surface_hover']}; color: {t['danger']};
    border: 1px solid {t['border']}; border-radius: 7px;
    padding: 4px 12px; font-size: 12px; min-height: 18px;
}}
QPushButton#smallDanger:hover {{
    background: {t['danger']}; color: #ffffff;
    border: 1px solid {t['danger']};
}}

/* ── Status dots ─────────────────────────────────────────────────────── */
#dotOnline {{ background: {t['online']}; border-radius: 5px; max-width: 10px; max-height: 10px; }}
#dotOffline {{ background: {t['offline']}; border-radius: 5px; max-width: 10px; max-height: 10px; }}
#dotUnknown {{ background: {t['unknown']}; border-radius: 5px; max-width: 10px; max-height: 10px; }}

/* Platform pill: status dot + OS label in one chip (device card header and
   list row). Mirrors .pill in design_prototype/Geräte_Plattform_Einstellungen_v2.html */
#statusPill {{
    background: {t['surface_hover']}; border: 1px solid {t['border']};
    border-radius: 11px;
}}
#pillText {{ color: {t['text']}; font-size: 11px; font-weight: 600; }}
#pillDotOnline {{ background: {t['online']}; border-radius: 4px; max-width: 9px; max-height: 9px; }}
#pillDotOffline {{ background: {t['offline']}; border-radius: 4px; max-width: 9px; max-height: 9px; }}
#pillDotUnknown {{ background: {t['unknown']}; border-radius: 4px; max-width: 9px; max-height: 9px; }}
/* Inference badge (host protocol v9): lightning bolt left of the dot —
   llama-orange while a job runs, dimmed while the server idles, amber with a
   diagonal strike when the host answers but the activity is unmeasurable **or**
   when the client-side reachability check found the watched service not started
   on the target, and red with a strike when the host says "API up" while THIS
   machine cannot reach the port. The strike is what separates "warn" from the
   llama-orange "active" bolt — amber and llama-orange are too close in hue to
   tell apart at 15 px; the tooltip carries the difference. Mirrors .infer in
   design_prototype/Inferenz_Kachel.html and .blocked in
   design_prototype/Inferenz_Reichweite_Prototyp.html */
#pillBoltActive {{
    image: url("{_bolt_url(t['svc'])}");
    max-width: 15px; max-height: 15px;
}}
#pillBoltIdle {{
    image: url("{_bolt_url(t['text_dim'])}");
    max-width: 15px; max-height: 15px;
}}
#pillBoltWarn {{
    image: url("{_bolt_url(t['unknown'], slash=t['surface_hover'])}");
    max-width: 15px; max-height: 15px;
}}
#pillBoltBlocked {{
    image: url("{_bolt_url(t['danger'], slash=t['surface_hover'])}");
    max-width: 15px; max-height: 15px;
}}

/* Verdict label of the inference reachability rows (Verwalten → Inferenz-
   Erreichbarkeit). Colour plus the text carries the state: green = all five
   steps clean, amber = works but worth a look (no key / unreadable /metrics /
   key rejected), red = this machine cannot use the endpoint. Mirrors the
   .ok/.warn/.bad result badges in
   design_prototype/Inferenz_Reichweite_Prototyp.html */
#inferOk {{ color: {t['online']}; font-size: 12px; font-weight: 700; }}
#inferNote {{ color: {t['unknown']}; font-size: 12px; font-weight: 700; }}
#inferBad {{ color: {t['danger']}; font-size: 12px; font-weight: 700; }}

/* Settings screen groups (card per section, prototype .settingsGroup) */
#settingsGroup {{
    background: {t['surface']}; border: 1px solid {t['border']}; border-radius: 14px;
}}
/* Uppercase is applied in Python — Qt Style Sheets have no text-transform. */
#settingsGroupTitle {{
    color: {t['text_dim']}; font-size: 11px; font-weight: 700;
}}

/* ── Inputs ──────────────────────────────────────────────────────────── */
#fieldLabel {{
    color: {t['text_dim']}; font-size: 12px;
}}
#fieldHint {{ color: {t['text_dim']}; font-size: 12px; }}
QLineEdit, QComboBox, QSpinBox {{
    background: {t['surface']}; color: {t['text']};
    border: 1px solid {t['border']}; border-radius: 10px;
    padding: 8px 12px; selection-background-color: {t['accent']};
}}
QLineEdit:focus, QComboBox:focus, QSpinBox:focus {{ border-color: {t['accent']}; }}
QLineEdit{{ placeholder-text-color: {t['text_dim']}; }}
/* ComboBox: no visible border around the drop-down zone, chevron on the
   right (Qt6 needs an image for ::down-arrow — border-triangles render as
   rectangles). */
QComboBox::drop-down {{
    subcontrol-origin: padding; subcontrol-position: top right;
    border: none; width: 24px;
}}
QComboBox::down-arrow {{
    width: 10px; height: 10px;
    image: url("{_arrow_url('down', t['text_dim'])}");
}}
QComboBox:focus {{
    border-color: {t['accent']};
}}

/* SpinBox up/down buttons (custom QSS hides the native arrows otherwise).
   Arrows are chevron SVGs referenced via image — the border-triangle trick
   renders as a rectangle under Qt6. */
QSpinBox::up-button {{
    subcontrol-origin: border; subcontrol-position: top right;
    width: 20px; border-left: 1px solid {t['border']};
    border-top-right-radius: 9px; background: transparent;
}}
QSpinBox::down-button {{
    subcontrol-origin: border; subcontrol-position: bottom right;
    width: 20px; border-left: 1px solid {t['border']};
    border-bottom-right-radius: 9px; background: transparent;
}}
QSpinBox::up-button:hover, QSpinBox::down-button:hover {{
    background: {t['surface_hover']};
}}
QSpinBox::up-arrow {{
    width: 10px; height: 10px;
    image: url("{_arrow_url('up', t['text_dim'])}");
}}
QSpinBox::down-arrow {{
    width: 10px; height: 10px;
    image: url("{_arrow_url('down', t['text_dim'])}");
}}
QComboBox QAbstractItemView {{
    background: {t['surface']}; border: 1px solid {t['border']};
    selection-background-color: {t['surface_hover']};
}}
QCheckBox {{ color: {t['text']}; spacing: 8px; background: transparent; }}
QCheckBox::indicator {{
    width: 16px; height: 16px; border-radius: 4px;
    border: 1px solid {t['border']}; background: {t['surface']};
}}
QCheckBox::indicator:checked {{
    background: {t['accent']}; border-color: {t['accent']};
    image: url("{_checkmark_url(t['accent_text'])}");
}}

/* ── Progress bar ────────────────────────────────────────────────────── */
QProgressBar {{
    background: {t['surface']}; border: 1px solid {t['border']};
    border-radius: 8px; height: 10px; text-align: center;
    color: {t['text_dim']};
}}
QProgressBar::chunk {{ background: {t['accent']}; border-radius: 8px; }}

/* ── Scrollbars / scroll areas ───────────────────────────────────────── */
QStackedWidget {{ background: {t['bg']}; }}
QScrollArea {{ border: none; background: transparent; }}
QScrollArea > QWidget {{ background: {t['bg']}; }}
QScrollArea > QWidget > QWidget {{ background: {t['bg']}; }}
#pageContent {{ background: {t['bg']}; }}
/* Dashboard: header row pinned above the scroll area (device name always
   visible) - needs an opaque background + separator for the scrolled body. */
#stickyPageHeader {{
    background: {t['bg']};
    border-bottom: 1px solid {t['border']};
}}
QScrollBar:vertical {{
    background: transparent; width: 10px; margin: 2px;
}}
QScrollBar::handle:vertical {{
    background: {t['border']}; border-radius: 4px; min-height: 30px;
}}
QScrollBar::handle:vertical:hover {{ background: {t['text_dim']}; }}
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{ height: 0; }}
QScrollBar:horizontal {{ background: transparent; height: 10px; margin: 2px; }}
QScrollBar::handle:horizontal {{
    background: {t['border']}; border-radius: 4px; min-width: 30px;
}}
QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal {{ width: 0; }}

/* ── Tooltip / menu ──────────────────────────────────────────────────── */
QToolTip {{
    background: {t['surface_hover']}; color: {t['text']};
    border: 1px solid {t['border']}; border-radius: 6px; padding: 4px 8px;
}}
QMenu {{
    background: {t['surface']}; border: 1px solid {t['border']}; border-radius: 10px;
    padding: 6px;
}}
QMenu::item {{ padding: 8px 24px; border-radius: 8px; }}
QMenu::item:selected {{ background: {t['surface_hover']}; color: {t['accent']}; }}

/* ── Placeholder screens ─────────────────────────────────────────────── */
#placeholderIcon {{ font-size: 42px; }}
#placeholderText {{ color: {t['text_dim']}; font-size: 14px; }}

/* ── About / update screen (prototype .about) ────────────────────────── */
#aboutLogo {{
    background: transparent;
}}
#aboutTitle {{ color: {t['text']}; font-size: 24px; font-weight: 600; }}
#aboutVersion {{ color: {t['text_dim']}; font-size: 14px; }}
#aboutText {{ color: {t['text_dim']}; font-size: 13px; }}
#updateStatus {{ color: {t['text_dim']}; font-size: 13px; }}
"""


def apply_modern_theme(app: QApplication, dark: bool) -> None:
    """Apply the modern control-center stylesheet to the application."""
    global _current_tokens
    _current_tokens = DARK if dark else LIGHT
    app.setStyleSheet(modern_stylesheet(_current_tokens))


# Token set of the most recently applied modern theme; custom-painted
# widgets (e.g. ToggleSwitch) read their colors from here.
_current_tokens: dict = DARK


def current_tokens() -> dict:
    """Return the color tokens of the currently applied modern theme."""
    return _current_tokens
