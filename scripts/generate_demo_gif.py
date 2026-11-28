"""
Generates a crisp 15-second VS Code Dark Modern animated showcase GIF (`assets/kiddo-demo.gif`)
demonstrating KIDDO Studio IDE, live `.kid` code editing, Stack Bytecode VM execution,
Bytecode Disassembly, and standalone `.exe` compilation.
"""

from __future__ import annotations

import re
import sys
from pathlib import Path
from typing import Optional

from PIL import Image, ImageDraw, ImageFont

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT))

W, H = 1040, 600

# Authentic VS Code Dark Modern palette (matches kiddo/ide/web/studio.css)
BG_TITLE = (24, 24, 24)
BG_ACTIVITY = (24, 24, 24)
BG_SIDEBAR = (24, 24, 24)
BG_EDITOR = (31, 31, 31)
BG_TABS = (24, 24, 24)
BG_PANEL = (24, 24, 24)
BG_STATUS = (0, 120, 212)
BG_LINE_ACTIVE = (40, 44, 52)
BORDER = (43, 43, 43)

FG_TEXT = (204, 204, 204)
FG_MUTED = (133, 133, 133)
FG_WHITE = (245, 245, 245)

# VS Code Dark+ Syntax Colors
SYN_COMMENT = (106, 153, 85)
SYN_DECL = (86, 156, 214)      # blueprint, define
SYN_KW = (197, 134, 192)       # repeat, times, return, if, else
SYN_FN = (220, 220, 170)       # function / blueprint names & calls
SYN_STR = (206, 145, 120)      # strings
SYN_INTERP = (79, 193, 255)    # {expr}
SYN_NUM = (181, 206, 168)      # numbers
SYN_CONST = (86, 156, 214)     # me, current, true, false
SYN_GREEN = (115, 201, 145)
ACCENT_PURPLE = (124, 58, 237)
ACCENT_BLUE = (0, 120, 212)

DEMO_LINES = [
    "# KIDDO — Read it like English. Run anything for real.",
    "blueprint Hero:",
    "    define setup(name, power = 95):",
    "        me.name = name",
    "        me.power = power",
    "",
    "    define status():",
    '        return "{me.name} (Power: {me.power ^ 2})"',
    "",
    'hero = Hero("Alex")',
    "repeat 3 times:",
    '    show("#{current} -> {hero.status()} | rev: {hero.name.reverse()}")',
]

OUTPUT_LINES = [
    ("▶ Running showcase.kid (Optimizing Bytecode VM)...", FG_MUTED),
    ("#1 -> Alex (Power: 9025) | rev: xelA", FG_WHITE),
    ("#2 -> Alex (Power: 9025) | rev: xelA", FG_WHITE),
    ("#3 -> Alex (Power: 9025) | rev: xelA", FG_WHITE),
    ("[Finished in 1.2 ms — KIDDO Stack VM | 0 errors]", SYN_GREEN),
]

BYTECODE_LINES = [
    "=== KIDDO BYTECODE (.kidc | -O1 Optimized) ===",
    "0000  MAKE_BLUEPRINT   'Hero' (2 methods)",
    "0004  STORE_NAME       hero = Hero('Alex')",
    "0008  LOAD_CONST       3",
    "0011  REPEAT_TIMES     L0028 (current = 1..3)",
    "0015  CALL_METHOD      hero.status() -> Text",
    "0019  CALL_METHOD      hero.name.reverse()",
    "0023  FORMAT_INTERP    3 segments",
    "0026  CALL_BUILTIN     show(1)",
    "0028  HALT             ✓ dist/showcase.exe ready",
]

DECL_WORDS = {"blueprint", "define"}
KW_WORDS = {"repeat", "times", "to", "step", "return", "if", "else", "choose", "when", "otherwise"}
CONST_WORDS = {"me", "current", "true", "false", "nothing"}
BUILTIN_WORDS = {"show", "ask", "ask_text", "reverse"}

TOKEN_RE = re.compile(
    r'(#.*$)|("(?:\\.|[^"\\])*")|\b(\d+)\b|\b([a-zA-Z_][a-zA-Z0-9_]*)\b'
)


def _load_font(candidates: list[str], size: int) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    fonts_dir = Path(r"C:\Windows\Fonts")
    for name in candidates:
        p = fonts_dir / name
        if p.exists():
            return ImageFont.truetype(str(p), size)
    return ImageFont.load_default()


FONT_UI = _load_font(["segoeui.ttf", "arial.ttf"], 13)
FONT_UI_BOLD = _load_font(["segoeuib.ttf", "arialbd.ttf"], 13)
FONT_UI_SM = _load_font(["segoeui.ttf", "arial.ttf"], 11)
FONT_CODE = _load_font(["consola.ttf", "cour.ttf"], 14)
FONT_CODE_SM = _load_font(["consola.ttf", "cour.ttf"], 12)


def _load_logo(size: int) -> Optional[Image.Image]:
    p = REPO_ROOT / "assets" / "kiddo-128.png"
    if not p.exists():
        return None
    return Image.open(p).convert("RGBA").resize((size, size), Image.Resampling.LANCZOS)


LOGO_18 = _load_logo(18)
LOGO_14 = _load_logo(14)


def _draw_highlighted_line(draw: ImageDraw.ImageDraw, x: int, y: int, line: str) -> int:
    """Render a line of `.kid` code with VS Code Dark+ syntax colors; returns end X."""
    if not line:
        return x
    cur_x = x
    last = 0
    prev_ident = ""

    def put(seg: str, color: tuple[int, int, int]) -> None:
        nonlocal cur_x
        if not seg:
            return
        draw.text((cur_x, y), seg, font=FONT_CODE, fill=color)
        cur_x += int(draw.textlength(seg, font=FONT_CODE))

    for m in TOKEN_RE.finditer(line):
        if m.start() > last:
            put(line[last : m.start()], FG_TEXT)
        tok = m.group(0)
        if m.group(1) is not None:
            put(tok, SYN_COMMENT)
            prev_ident = ""
        elif m.group(2) is not None:
            # Highlight `{...}` interpolations inside double-quoted strings
            s_last = 0
            for im in re.finditer(r"\{[^{}]*\}", tok):
                if im.start() > s_last:
                    put(tok[s_last : im.start()], SYN_STR)
                put(im.group(0), SYN_INTERP)
                s_last = im.end()
            if s_last < len(tok):
                put(tok[s_last:], SYN_STR)
            prev_ident = ""
        elif m.group(3) is not None:
            put(tok, SYN_NUM)
            prev_ident = ""
        elif m.group(4) is not None:
            if prev_ident in ("define", "blueprint"):
                col = SYN_FN
            elif tok in DECL_WORDS:
                col = SYN_DECL
            elif tok in KW_WORDS:
                col = SYN_KW
            elif tok in CONST_WORDS:
                col = SYN_CONST
            elif tok in BUILTIN_WORDS:
                col = SYN_FN
            else:
                # Check if followed by `(`
                after = line[m.end() :].lstrip()
                col = SYN_FN if after.startswith("(") else FG_TEXT
            put(tok, col)
            prev_ident = tok
        last = m.end()

    if last < len(line):
        put(line[last:], FG_TEXT)
    return cur_x


def render_studio_frame(
    typed_lines: list[str],
    show_cursor: bool,
    vm_btn_active: bool,
    bc_btn_active: bool,
    output_count: int,
    show_bytecode_pane: bool,
    bc_line_count: int,
) -> Image.Image:
    img = Image.new("RGBA", (W, H), (*BG_EDITOR, 255))
    d = ImageDraw.Draw(img)

    # 1. Top Title Bar (36px)
    d.rectangle([0, 0, W, 36], fill=BG_TITLE)
    d.line([0, 36, W, 36], fill=BORDER)
    if LOGO_18:
        img.paste(LOGO_18, (12, 9), LOGO_18)
    d.text((38, 9), "KIDDO Studio", font=FONT_UI_BOLD, fill=FG_WHITE)
    d.text((132, 10), "File   Edit   Run   Compiler   Packages", font=FONT_UI_SM, fill=FG_MUTED)

    # Command Center pill
    d.rounded_rectangle([395, 6, 650, 30], radius=5, fill=(36, 36, 36), outline=(58, 58, 58))
    d.text((435, 10), "KIDDO — showcase.kid", font=FONT_UI_SM, fill=FG_TEXT)

    # Action Toolbar Buttons (top-right)
    # Run
    d.rounded_rectangle([680, 6, 756, 30], radius=4, fill=(38, 79, 54))
    d.text((692, 9), "▷ Run (F5)", font=FONT_UI_SM, fill=FG_WHITE)
    # Run VM
    vm_bg = ACCENT_PURPLE if vm_btn_active else (45, 45, 58)
    d.rounded_rectangle([762, 6, 842, 30], radius=4, fill=vm_bg, outline=ACCENT_PURPLE)
    d.text((773, 9), "⚡ Run VM", font=FONT_UI_SM, fill=FG_WHITE)
    # Bytecode
    bc_bg = ACCENT_BLUE if bc_btn_active else (42, 42, 46)
    d.rounded_rectangle([848, 6, 936, 30], radius=4, fill=bc_bg, outline=(65, 65, 72))
    d.text((858, 9), "⚙ Bytecode", font=FONT_UI_SM, fill=FG_WHITE)
    # Build .exe
    d.rounded_rectangle([942, 6, 1026, 30], radius=4, fill=(42, 42, 46), outline=(65, 65, 72))
    d.text((952, 9), "📦 .exe", font=FONT_UI_SM, fill=FG_WHITE)

    # 2. Left Explorer Sidebar (0..210)
    d.rectangle([0, 37, 210, H - 24], fill=BG_SIDEBAR)
    d.line([210, 37, 210, H - 24], fill=BORDER)
    d.text((16, 48), "EXPLORER: KIDDO", font=FONT_UI_SM, fill=FG_MUTED)

    files = [
        ("showcase.kid", True),
        ("blueprints_oop.kid", False),
        ("factorial.kid", False),
        ("loops.kid", False),
        ("web_and_graphics.kid", False),
    ]
    fy = 74
    for fname, active in files:
        if active:
            d.rectangle([0, fy - 3, 209, fy + 20], fill=(42, 45, 46))
            d.rectangle([0, fy - 3, 3, fy + 20], fill=ACCENT_PURPLE)
        if LOGO_14:
            img.paste(LOGO_14, (16, fy), LOGO_14)
        d.text((36, fy - 1), fname, font=FONT_UI_SM, fill=FG_WHITE if active else FG_TEXT)
        fy += 25

    # 3. Editor Tab Strip (211..W, y=37..70)
    editor_right = 685 if show_bytecode_pane else W
    d.rectangle([211, 37, editor_right, 70], fill=BG_TABS)
    d.line([211, 70, editor_right, 70], fill=BORDER)
    # Active Tab
    d.rectangle([211, 37, 355, 70], fill=BG_EDITOR)
    d.rectangle([211, 37, 355, 39], fill=ACCENT_PURPLE)
    d.line([355, 37, 355, 70], fill=BORDER)
    if LOGO_14:
        img.paste(LOGO_14, (223, 47), LOGO_14)
    d.text((243, 46), "showcase.kid", font=FONT_UI_SM, fill=FG_WHITE)

    # 4. Code Editor Area (y=71..415)
    panel_top = 416
    active_ln_idx = max(0, len(typed_lines) - 1)
    ey = 82
    for idx, line in enumerate(typed_lines):
        if idx == active_ln_idx and not vm_btn_active and not show_bytecode_pane:
            d.rectangle([211, ey - 2, editor_right - 1, ey + 20], fill=BG_LINE_ACTIVE)
        ln_str = str(idx + 1).rjust(2)
        d.text((224, ey), ln_str, font=FONT_CODE, fill=FG_WHITE if idx == active_ln_idx else FG_MUTED)
        end_x = _draw_highlighted_line(d, 258, ey, line)
        if idx == active_ln_idx and show_cursor:
            d.rectangle([end_x + 1, ey + 1, end_x + 3, ey + 17], fill=FG_WHITE)
        ey += 23

    # 5. Optional Right Bytecode & Compiler Inspector Pane
    if show_bytecode_pane:
        d.rectangle([686, 37, W, panel_top], fill=(22, 22, 26))
        d.line([686, 37, 686, panel_top], fill=BORDER)
        d.rectangle([686, 37, W, 70], fill=BG_TABS)
        d.rectangle([686, 37, W, 39], fill=ACCENT_BLUE)
        d.line([686, 70, W, 70], fill=BORDER)
        d.text((700, 46), "COMPILER INSPECTOR  •  Bytecode / IR / .exe", font=FONT_UI_SM, fill=FG_WHITE)

        by = 82
        for b_idx in range(min(bc_line_count, len(BYTECODE_LINES))):
            bline = BYTECODE_LINES[b_idx]
            col = SYN_INTERP if b_idx == 0 else (SYN_GREEN if "✓" in bline else FG_TEXT)
            d.text((698, by), bline, font=FONT_CODE_SM, fill=col)
            by += 22

    # 6. Bottom Terminal / Output Panel (y=416..H-24)
    d.rectangle([211, panel_top, W, H - 24], fill=BG_PANEL)
    d.line([211, panel_top, W, panel_top], fill=BORDER)
    d.text((226, panel_top + 8), "OUTPUT & TERMINAL", font=FONT_UI_SM, fill=FG_WHITE)
    d.rectangle([226, panel_top + 25, 344, panel_top + 27], fill=ACCENT_PURPLE)
    d.text((366, panel_top + 8), "PROBLEMS (0)", font=FONT_UI_SM, fill=FG_MUTED)
    d.text((466, panel_top + 8), "DEBUG CONSOLE", font=FONT_UI_SM, fill=FG_MUTED)

    oy = panel_top + 36
    if output_count == 0:
        d.text((226, oy), "PS E:\\Kiddo> kiddo showcase.kid   # Ready", font=FONT_CODE_SM, fill=FG_MUTED)
    else:
        for o_idx in range(min(output_count, len(OUTPUT_LINES))):
            txt, col = OUTPUT_LINES[o_idx]
            d.text((226, oy), txt, font=FONT_CODE, fill=col)
            oy += 22

    # 7. VS Code Bottom Status Bar (height 24px)
    d.rectangle([0, H - 24, W, H], fill=BG_STATUS)
    d.text((14, H - 20), "✓ Syntax OK   •   KIDDO v1.0.1", font=FONT_UI_SM, fill=FG_WHITE)
    status_right = f"Ln {len(typed_lines)}, Col {len(typed_lines[-1]) + 1 if typed_lines else 1}    Spaces: 4    UTF-8    {{ }} KIDDO (.kid)"
    d.text((W - 350, H - 20), status_right, font=FONT_UI_SM, fill=FG_WHITE)

    return img.convert("RGB")


def build_demo_gif() -> Path:
    frames: list[Image.Image] = []
    durations: list[int] = []

    # Phase 1 (~6.0s): Smooth typing across DEMO_LINES
    partial: list[str] = []
    step_counter = 0
    for full_line in DEMO_LINES:
        if not full_line:
            partial.append("")
            frames.append(render_studio_frame(list(partial), True, False, False, 0, False, 0))
            durations.append(120)
            continue

        # Sample ~3-4 intermediate typing snapshots per line so GIF stays crisp & under 600 KB
        cuts = sorted({max(1, len(full_line) // 3), max(1, (2 * len(full_line)) // 3), len(full_line)})
        partial.append("")
        for c in cuts:
            partial[-1] = full_line[:c]
            step_counter += 1
            frames.append(
                render_studio_frame(
                    list(partial),
                    show_cursor=(step_counter % 2 == 0),
                    vm_btn_active=False,
                    bc_btn_active=False,
                    output_count=0,
                    show_bytecode_pane=False,
                    bc_line_count=0,
                )
            )
            durations.append(160)

    # Brief pause after typing finishes (0.7s)
    frames.append(render_studio_frame(DEMO_LINES, True, False, False, 0, False, 0))
    durations.append(700)

    # Phase 2 (~4.2s): Click `⚡ Run VM` & stream output lines
    frames.append(render_studio_frame(DEMO_LINES, False, True, False, 1, False, 0))
    durations.append(450)
    for count in range(2, len(OUTPUT_LINES) + 1):
        frames.append(render_studio_frame(DEMO_LINES, False, count < len(OUTPUT_LINES), False, count, False, 0))
        durations.append(450 if count < len(OUTPUT_LINES) else 1600)

    # Phase 3 (~4.6s): Open Compiler Bytecode & `.exe` Inspector
    for bc_cnt in (3, 6, len(BYTECODE_LINES)):
        frames.append(render_studio_frame(DEMO_LINES, False, False, True, len(OUTPUT_LINES), True, bc_cnt))
        durations.append(450 if bc_cnt < len(BYTECODE_LINES) else 3200)

    out_path = REPO_ROOT / "assets" / "kiddo-demo.gif"
    quantized = [f.quantize(colors=128, method=Image.Quantize.FASTOCTREE, dither=Image.Dither.NONE) for f in frames]
    quantized[0].save(
        out_path,
        save_all=True,
        append_images=quantized[1:],
        duration=durations,
        loop=0,
        optimize=True,
    )
    total_sec = sum(durations) / 1000.0
    size_kb = out_path.stat().st_size / 1024.0
    print(f"Generated {out_path} ({len(frames)} frames, {total_sec:.1f}s loop, {size_kb:.1f} KB)")
    return out_path


if __name__ == "__main__":
    build_demo_gif()
