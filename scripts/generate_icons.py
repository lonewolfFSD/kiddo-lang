"""
Processes the official KIDDO purple ribbon 'K' master logo (`assets/kiddo-source.png`)
into halo-free transparent PNGs, multi-size Windows `.ico`, KIDDO Studio web icons,
and VS Code extension / `.kid` Explorer file icons using Pillow LANCZOS resampling.
"""

from __future__ import annotations

import base64
import io
import shutil
from pathlib import Path

from PIL import Image


def _unmatte_white_background(img: Image.Image) -> Image.Image:
    """
    Convert pure-white background to transparent and unmatte anti-aliased edge pixels
    so ZERO white halo appears when rendered on dark VS Code / dark Windows taskbars.
    """
    rgba = img.convert("RGBA")
    pixels = rgba.load()
    w, h = rgba.size

    for y in range(h):
        for x in range(w):
            r, g, b, a = pixels[x, y]
            if a == 0:
                continue
            # Distance from pure white (255, 255, 255). Inside the purple/violet K,
            # the green channel drops sharply (G < 180) while white bg has R,G,B >= 250.
            dist = max(255 - r, 255 - g, 255 - b)
            if dist <= 6:
                pixels[x, y] = (0, 0, 0, 0)
            elif dist < 58:
                # Smooth ramp + color unmatting: C = alpha * F + (1 - alpha) * 255
                alpha_f = (dist - 6) / 52.0
                inv_white = 255.0 * (1.0 - alpha_f)
                fr = int(max(0.0, min(255.0, (r - inv_white) / alpha_f)))
                fg = int(max(0.0, min(255.0, (g - inv_white) / alpha_f)))
                fb = int(max(0.0, min(255.0, (b - inv_white) / alpha_f)))
                pixels[x, y] = (fr, fg, fb, int(round(alpha_f * 255)))
            else:
                pixels[x, y] = (r, g, b, 255)

    return rgba


def _make_centered_square(fg_rgba: Image.Image, target_size: int, pad_ratio: float = 0.08) -> Image.Image:
    bbox = fg_rgba.getbbox()
    cropped = fg_rgba.crop(bbox) if bbox else fg_rgba
    cw, ch = cropped.size

    inner_max = max(1, int(round(target_size * (1.0 - 2.0 * pad_ratio))))
    scale = min(inner_max / cw, inner_max / ch)
    nw = max(1, int(round(cw * scale)))
    nh = max(1, int(round(ch * scale)))

    resized = cropped.resize((nw, nh), Image.Resampling.LANCZOS)
    canvas = Image.new("RGBA", (target_size, target_size), (0, 0, 0, 0))
    canvas.paste(resized, ((target_size - nw) // 2, (target_size - nh) // 2), resized)
    return canvas


def _png_data_svg(square_img: Image.Image, view_size: int = 64) -> str:
    buf = io.BytesIO()
    square_img.save(buf, format="PNG", optimize=True)
    b64 = base64.b64encode(buf.getvalue()).decode("ascii")
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {view_size} {view_size}" '
        f'width="{view_size}" height="{view_size}">'
        f'<image width="{view_size}" height="{view_size}" href="data:image/png;base64,{b64}"/>'
        f"</svg>\n"
    )


def generate_all_icons(uploaded_source: Path | None = None) -> dict[str, Path]:
    repo_root = Path(__file__).resolve().parent.parent
    assets_dir = repo_root / "assets"
    vs_icons_dir = repo_root / "vscode-kiddo" / "icons"
    web_dir = repo_root / "kiddo" / "ide" / "web"

    assets_dir.mkdir(parents=True, exist_ok=True)
    vs_icons_dir.mkdir(parents=True, exist_ok=True)
    web_dir.mkdir(parents=True, exist_ok=True)

    master_src = assets_dir / "kiddo-source.png"
    if uploaded_source and uploaded_source.exists():
        shutil.copy2(uploaded_source, master_src)
    if not master_src.exists():
        raise FileNotFoundError(f"Master logo not found at {master_src}")

    raw_img = Image.open(master_src)
    clean_rgba = _unmatte_white_background(raw_img)

    # 1. Master transparent square PNGs
    png_512 = _make_centered_square(clean_rgba, 512, pad_ratio=0.07)
    png_256 = _make_centered_square(clean_rgba, 256, pad_ratio=0.07)
    png_128 = _make_centered_square(clean_rgba, 128, pad_ratio=0.07)
    png_64_tight = _make_centered_square(clean_rgba, 64, pad_ratio=0.03)

    png_path = assets_dir / "kiddo.png"
    png_128_path = assets_dir / "kiddo-128.png"
    svg_path = assets_dir / "kiddo.svg"
    ico_path = assets_dir / "kiddo.ico"

    png_256.save(png_path, format="PNG", optimize=True)
    png_128.save(png_128_path, format="PNG", optimize=True)
    svg_path.write_text(_png_data_svg(png_256, 256), encoding="utf-8")

    # 2. Multi-resolution Windows `.ico` (16, 24, 32, 48, 64, 128, 256)
    png_512.save(
        ico_path,
        format="ICO",
        sizes=[(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)],
    )

    # 3. KIDDO Studio IDE Web Assets
    png_64_tight.save(web_dir / "logo.png", format="PNG", optimize=True)

    # 4. VS Code Marketplace Logo (128x128) & `.kid` File Tree Icons
    png_128.save(vs_icons_dir / "kiddo-logo.png", format="PNG", optimize=True)
    png_64_tight.save(vs_icons_dir / "kiddo-file.png", format="PNG", optimize=True)
    file_svg = _png_data_svg(png_64_tight, 64)
    (vs_icons_dir / "kiddo-file-dark.svg").write_text(file_svg, encoding="utf-8")
    (vs_icons_dir / "kiddo-file-light.svg").write_text(file_svg, encoding="utf-8")

    print(f"Generated halo-free KIDDO purple 'K' icons -> {ico_path}, {png_path}, {vs_icons_dir}")
    return {"ico": ico_path, "png": png_path, "png128": png_128_path, "svg": svg_path}


if __name__ == "__main__":
    default_upload = Path(
        r"C:\Users\PC\.gemini\antigravity\brain\1f0d6f1f-5547-41d3-8bdf-f5be4db271f6\.user_uploaded\media_1795846899567_f2f96443.png"
    )
    generate_all_icons(default_upload if default_upload.exists() else None)
