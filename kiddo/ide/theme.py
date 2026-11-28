"""Modern dark color palette and typography constants for KIDDO Studio IDE."""

from __future__ import annotations

# Catppuccin Mocha / Modern Dark Studio Palette
BG_DARKEST = "#11111b"       # Status bar & deep borders
BG_SIDEBAR = "#181825"       # Explorer, Debugger & Console panels
BG_EDITOR = "#1e1e2e"        # Main code editor canvas
BG_GUTTER = "#181825"        # Line numbers & breakpoint gutter
BG_SURFACE = "#313244"       # Toolbar buttons, inputs, inactive tabs
BG_HOVER = "#45475a"         # Button hover / selection highlight
BG_SELECTION = "#45475a"     # Text selection background

BG_ERROR_LINE = "#3d1f28"    # Highlighted syntax/runtime error line
BG_DEBUG_LINE = "#1e3a2f"    # Highlighted paused debugger line

FG_TEXT = "#cdd6f4"          # Primary code & UI foreground
FG_SUBTEXT = "#a6adc8"       # Secondary labels
FG_MUTED = "#6c7086"         # Line numbers & comments

# Syntax Highlighting Colors
SYN_COMMENT = "#6c7086"      # Muted slate gray
SYN_KEYWORD = "#cba6f7"      # Mauve purple (if, repeat, choose, try...)
SYN_DECL = "#89b4fa"         # Sky blue (define, blueprint)
SYN_FUNC = "#f9e2af"         # Warm gold (function & blueprint names)
SYN_STRING = "#a6e3a1"       # Mint green ("...")
SYN_INTERP = "#94e2d5"       # Teal ({expr} inside strings)
SYN_NUMBER = "#fab387"       # Peach orange (numbers)
SYN_CONSTANT = "#f38ba8"     # Coral pink (true, false, nothing, current, me)
SYN_BUILTIN = "#89dceb"      # Cyan (show, ask, map, filter...)
SYN_TYPE = "#94e2d5"         # Teal (Number, Text, List, Map...)

# Semantic Action Accents
ACCENT_BLUE = "#89b4fa"
ACCENT_GREEN = "#a6e3a1"
ACCENT_RED = "#f38ba8"
ACCENT_YELLOW = "#f9e2af"
ACCENT_PURPLE = "#cba6f7"

FONT_CODE = ("Consolas", 11)
FONT_CODE_BOLD = ("Consolas", 11, "bold")
FONT_CODE_ITALIC = ("Consolas", 11, "italic")
FONT_UI = ("Segoe UI", 10)
FONT_UI_BOLD = ("Segoe UI", 10, "bold")
FONT_UI_SMALL = ("Segoe UI", 9)
