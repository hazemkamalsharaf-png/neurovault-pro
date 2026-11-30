"""Colour palette and typography used across the interface."""

from __future__ import annotations

# -- Surfaces ---------------------------------------------------------------
BG_BASE = "#0a0e17"        # deep navy-black (main background)
BG_SURFACE = "#111827"     # card / surface layer
BG_ELEVATED = "#1a2332"    # inputs, hover surfaces
BG_HOVER = "#1f2b3d"       # hover state for interactive items

# -- Accents ----------------------------------------------------------------
ACCENT_START = "#06d6a0"   # primary green-cyan
ACCENT_END = "#118ab2"     # blue accent
ACCENT = ACCENT_START

# -- Text -------------------------------------------------------------------
TEXT_PRIMARY = "#e8edf5"
TEXT_SECONDARY = "#8b9bb4"
TEXT_MUTED = "#5a6a82"

# -- Status -----------------------------------------------------------------
STATUS_OK = "#06d6a0"
STATUS_WARN = "#ffd166"
STATUS_ERR = "#ef476f"
INFO_BLUE = "#118ab2"

# -- Lines ------------------------------------------------------------------
BORDER_SUBTLE = "#1e2a3a"
DIVIDER = "#1a2535"

# -- Solid tints (CustomTkinter has no alpha) -------------------------------
ACCENT_TINT_1 = "#0d2f26"
ACCENT_TINT_2 = "#114035"
ACCENT_BORDER = "#0a5c48"

ERR_TINT = "#2d1419"
ERR_TINT_HOVER = "#3d1c23"
ERR_BORDER = "#6b2a37"

OK_TINT = "#0d2f26"
OK_TINT_HOVER = "#114035"
OK_BORDER = "#0a5c48"

# -- Fonts ------------------------------------------------------------------
FONT_FAMILY = "Segoe UI"
FONT_SEMIBOLD = "Segoe UI Semibold"
MONO_FAMILY = "Cascadia Code"
EMOJI_FAMILY = "Segoe UI Emoji"

SIDEBAR_WIDTH = 240
WINDOW_MIN_SIZE = (1100, 700)
WINDOW_DEFAULT_SIZE = "1320x800"
