import hashlib
import math
from pathlib import Path
import re
import subprocess
from typing import Callable
import unicodedata
from PIL import Image, ImageDraw


def slugify_filter(text: str, max_len: int = 80) -> str:
    norm = unicodedata.normalize("NFKD", text or "").encode("ascii", "ignore").decode("ascii").lower()
    cleaned = re.sub(r"[^a-z0-9]+", "-", norm).strip("-")
    return (cleaned[:max_len].strip("-")) or "filter"


def escape_ffmpeg_filter_path(path: Path | str) -> str:
    """Escape a Windows/POSIX path for FFmpeg filtergraph options like lut3d=file='...'."""
    posix = Path(path).resolve().as_posix()
    return posix.replace("\\", "/").replace(":", "\\:").replace("'", "\\'")


def is_valid_capcut_lut_png(png_path: Path) -> tuple[bool, int]:
    """Check whether a PNG is a valid 512x512 (8x8x64) or 256x256 (4x4x16) RGB LUT image.

    Returns (is_valid, grid_dim) where grid_dim is 64 (for 512x512) or 16 (for 256x256).
    Also verifies basic corner monotonicity so face masks / makeup overlays are rejected.
    """
    try:
        with Image.open(png_path) as im:
            w, h = im.size
            if (w, h) == (512, 512):
                grid_dim = 64
                tiles = 8
            elif (w, h) == (256, 256):
                grid_dim = 16
                tiles = 4
            else:
                return False, 0

            rgb = im.convert("RGB")
            # Sample dark corner (r=0,g=0,b=0), bright red (r=max,g=0,b=0),
            # bright green (r=0,g=max,b=0), and white corner (r=max,g=max,b=max)
            p_black = rgb.getpixel((0, 0))
            p_red = rgb.getpixel((grid_dim - 1, 0))
            p_green = rgb.getpixel((0, grid_dim - 1))
            p_white = rgb.getpixel((w - 1, h - 1))

            # Reject solid images, flat overlays, or non-LUT masks:
            # Red channel must increase across X in tile (0,0); Green must increase across Y;
            # White corner must be brighter than black corner.
            if p_red[0] <= p_black[0] + 40:
                return False, 0
            if p_green[1] <= p_black[1] + 40:
                return False, 0
            if sum(p_white) <= sum(p_black) + 120:
                return False, 0
            # Blue corner (tile (tiles-1, tiles-1), r=0, g=0) must have noticeably more blue than black
            bx = (tiles - 1) * grid_dim
            by = (tiles - 1) * grid_dim
            p_blue = rgb.getpixel((bx, by))
            if p_blue[2] <= p_black[2] + 40:
                return False, 0

            return True, grid_dim
    except Exception:
        return False, 0


def _sample_tile_bilinear(
    pixels,
    tile_x: int,
    tile_y: int,
    tile_size: int,
    rf: float,
    gf: float,
) -> tuple[float, float, float]:
    """Bilinear sample inside one (tile_x, tile_y) slice of a GPUImage/CapCut square LUT."""
    x_pos = tile_x * tile_size + rf * (tile_size - 1)
    y_pos = tile_y * tile_size + gf * (tile_size - 1)

    x0 = max(tile_x * tile_size, min((tile_x + 1) * tile_size - 1, int(math.floor(x_pos))))
    x1 = max(tile_x * tile_size, min((tile_x + 1) * tile_size - 1, int(math.ceil(x_pos))))
    y0 = max(tile_y * tile_size, min((tile_y + 1) * tile_size - 1, int(math.floor(y_pos))))
    y1 = max(tile_y * tile_size, min((tile_y + 1) * tile_size - 1, int(math.ceil(y_pos))))

    fx = x_pos - math.floor(x_pos)
    fy = y_pos - math.floor(y_pos)

    c00 = pixels[x0, y0]
    c10 = pixels[x1, y0]
    c01 = pixels[x0, y1]
    c11 = pixels[x1, y1]

    out = []
    for ch in range(3):
        top = c00[ch] * (1.0 - fx) + c10[ch] * fx
        bot = c01[ch] * (1.0 - fx) + c11[ch] * fx
        val = (top * (1.0 - fy) + bot * fy) / 255.0
        out.append(max(0.0, min(1.0, val)))
    return out[0], out[1], out[2]


def convert_capcut_png_lut_to_cube(
    png_path: Path,
    out_cube_path: Path,
    *,
    title: str = "CapCut LUT",
    lut_size: int = 33,
) -> int:
    """Convert a CapCut/GPUImage 512x512 (or 256x256) square LUT PNG into an Adobe .cube file.

    Matches CapCut's exact GLSL shader formula (lm_take_effect_filter):
      blueColor = b * (grid_dim - 1)
      quad.y = floor(slice / tiles), quad.x = slice % tiles
      texPos.x = quad.x * tile_size + r * (tile_size - 1)
      texPos.y = quad.y * tile_size + g * (tile_size - 1)
    """
    valid, grid_dim = is_valid_capcut_lut_png(png_path)
    if not valid:
        raise ValueError(f"File ảnh '{png_path.name}' không phải LUT màu hợp lệ (512x512 hoặc 256x256).")

    tiles = 8 if grid_dim == 64 else 4

    with Image.open(png_path) as im:
        rgb = im.convert("RGB")
        pixels = rgb.load()

        lines: list[str] = [
            f'TITLE "{title.replace(chr(34), "")}"',
            f"LUT_3D_SIZE {lut_size}",
            "DOMAIN_MIN 0.0 0.0 0.0",
            "DOMAIN_MAX 1.0 1.0 1.0",
        ]

        denom = float(lut_size - 1)
        # Adobe .cube ordering: B outer, G middle, R inner
        for bi in range(lut_size):
            bf = bi / denom
            blue_val = bf * (grid_dim - 1)
            b0 = int(math.floor(blue_val))
            b1 = min(grid_dim - 1, int(math.ceil(blue_val)))
            fb = blue_val - b0

            q0y, q0x = divmod(b0, tiles)
            q1y, q1x = divmod(b1, tiles)

            for gi in range(lut_size):
                gf = gi / denom
                for ri in range(lut_size):
                    rf = ri / denom
                    c0 = _sample_tile_bilinear(pixels, q0x, q0y, grid_dim, rf, gf)
                    if b0 == b1 or fb == 0.0:
                        r_out, g_out, b_out = c0
                    else:
                        c1 = _sample_tile_bilinear(pixels, q1x, q1y, grid_dim, rf, gf)
                        r_out = c0[0] * (1.0 - fb) + c1[0] * fb
                        g_out = c0[1] * (1.0 - fb) + c1[1] * fb
                        b_out = c0[2] * (1.0 - fb) + c1[2] * fb
                    lines.append(f"{r_out:.6f} {g_out:.6f} {b_out:.6f}")

    out_cube_path.parent.mkdir(parents=True, exist_ok=True)
    out_cube_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return lut_size


def validate_and_save_cube_bytes(raw_bytes: bytes, out_cube_path: Path) -> int:
    """Validate an uploaded .cube LUT file and write it cleanly."""
    try:
        text = raw_bytes.decode("utf-8", errors="strict")
    except UnicodeDecodeError as exc:
        raise ValueError("File .cube phải là văn bản UTF-8 hợp lệ.") from exc

    lut_size: int | None = None
    data_lines = 0
    for line in text.splitlines():
        s = line.strip()
        if not s or s.startswith("#"):
            continue
        if s.upper().startswith("LUT_3D_SIZE"):
            parts = s.split()
            if len(parts) >= 2 and parts[1].isdigit():
                lut_size = int(parts[1])
            continue
        if s[0].isdigit() or s[0] in ("-", "."):
            nums = s.split()
            if len(nums) == 3:
                data_lines += 1

    if lut_size is None or lut_size < 2 or lut_size > 128:
        raise ValueError("File .cube thiếu hoặc sai trường LUT_3D_SIZE (2..128).")
    expected = lut_size ** 3
    if data_lines < expected:
        raise ValueError(f"File .cube không đủ dữ liệu màu ({data_lines}/{expected} dòng).")

    out_cube_path.parent.mkdir(parents=True, exist_ok=True)
    out_cube_path.write_text(text, encoding="utf-8")
    return lut_size


def _clamp01(v: float) -> float:
    return max(0.0, min(1.0, v))


def write_parametric_cube(
    out_cube_path: Path,
    title: str,
    transform: Callable[[float, float, float], tuple[float, float, float]],
    lut_size: int = 17,
) -> int:
    lines: list[str] = [
        f'TITLE "{title}"',
        f"LUT_3D_SIZE {lut_size}",
        "DOMAIN_MIN 0.0 0.0 0.0",
        "DOMAIN_MAX 1.0 1.0 1.0",
    ]
    denom = float(lut_size - 1)
    for bi in range(lut_size):
        b = bi / denom
        for gi in range(lut_size):
            g = gi / denom
            for ri in range(lut_size):
                r = ri / denom
                ro, go, bo = transform(r, g, b)
                lines.append(f"{_clamp01(ro):.6f} {_clamp01(go):.6f} {_clamp01(bo):.6f}")
    out_cube_path.parent.mkdir(parents=True, exist_ok=True)
    out_cube_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return lut_size


def _s_curve(x: float, strength: float = 0.25) -> float:
    return _clamp01(x + strength * x * (1.0 - x) * (x - 0.5) * 4.0)


def _sat_shift(r: float, g: float, b: float, factor: float) -> tuple[float, float, float]:
    luma = 0.299 * r + 0.587 * g + 0.114 * b
    return (
        _clamp01(luma + (r - luma) * factor),
        _clamp01(luma + (g - luma) * factor),
        _clamp01(luma + (b - luma) * factor),
    )


BUILTIN_FILTER_SPECS: list[tuple[str, str, str, Callable[[float, float, float], tuple[float, float, float]]]] = [
    (
        "warm-film",
        "Warm Film",
        "Cinematic",
        lambda r, g, b: (
            _clamp01(_s_curve(r, 0.22) * 1.06 + 0.02),
            _clamp01(_s_curve(g, 0.18) * 1.01 + 0.01),
            _clamp01(_s_curve(b, 0.18) * 0.90 + 0.03),
        ),
    ),
    (
        "cool-cinema",
        "Cool Cinema",
        "Cinematic",
        lambda r, g, b: (
            _clamp01(_s_curve(r, 0.24) * 0.93),
            _clamp01(_s_curve(g, 0.20) * 1.01 + 0.01),
            _clamp01(_s_curve(b, 0.22) * 1.10 + 0.03),
        ),
    ),
    (
        "teal-orange",
        "Teal & Orange",
        "Cinematic",
        lambda r, g, b: (
            _clamp01(_s_curve(r, 0.28) * 1.08 - 0.02 * (1.0 - r)),
            _clamp01(_s_curve(g, 0.22) * 1.01 + 0.02 * (1.0 - r)),
            _clamp01(_s_curve(b, 0.22) * 0.92 + 0.07 * (1.0 - r)),
        ),
    ),
    (
        "vibrant-pop",
        "Vibrant Pop",
        "Vivid",
        lambda r, g, b: _sat_shift(_s_curve(r, 0.25), _s_curve(g, 0.25), _s_curve(b, 0.25), 1.32),
    ),
    (
        "soft-pastel",
        "Soft Pastel",
        "Portrait",
        lambda r, g, b: (
            _clamp01(r * 0.90 + 0.08),
            _clamp01(g * 0.89 + 0.08),
            _clamp01(b * 0.92 + 0.07),
        ),
    ),
    (
        "noir-bw",
        "Noir B&W",
        "Mono",
        lambda r, g, b: (
            _s_curve(0.299 * r + 0.587 * g + 0.114 * b, 0.42),
            _s_curve(0.299 * r + 0.587 * g + 0.114 * b, 0.42),
            _s_curve(0.299 * r + 0.587 * g + 0.114 * b, 0.42),
        ),
    ),
]


def ensure_sample_reference_image(previews_dir: Path) -> Path:
    """Create or copy the photorealistic studio portrait reference photo for cover & preview fallback."""
    ref_path = previews_dir / "_studio_reference.jpg"
    if ref_path.is_file() and ref_path.stat().st_size > 1000:
        return ref_path

    previews_dir.mkdir(parents=True, exist_ok=True)
    bundled_ref = Path(__file__).resolve().parent / "bundled_assets" / "reference_photo.jpg"
    if bundled_ref.is_file() and bundled_ref.stat().st_size > 1000:
        ref_path.write_bytes(bundled_ref.read_bytes())
        return ref_path

    w, h = 480, 640
    img = Image.new("RGB", (w, h))
    px = img.load()
    # Sky-to-sunset gradient + warm skin-tone circle + green foliage + cool water band
    for y in range(h):
        ty = y / float(h - 1)
        for x in range(w):
            tx = x / float(w - 1)
            if ty < 0.55:
                k = ty / 0.55
                r = int(52 + 195 * k + 15 * tx)
                g = int(115 + 75 * k - 20 * tx)
                b = int(205 - 110 * k + 25 * (1.0 - tx))
            elif ty < 0.78:
                k = (ty - 0.55) / 0.23
                r = int(42 + 40 * tx)
                g = int(122 - 35 * k + 30 * (1.0 - tx))
                b = int(68 + 20 * k)
            else:
                k = (ty - 0.78) / 0.22
                r = int(32 + 25 * k)
                g = int(78 + 45 * (1.0 - k))
                b = int(138 + 65 * (1.0 - k))
            px[x, y] = (max(0, min(255, r)), max(0, min(255, g)), max(0, min(255, b)))

    draw = ImageDraw.Draw(img)
    # Warm sun glow
    draw.ellipse((290, 95, 415, 220), fill=(255, 226, 152))
    # Portrait silhouette / warm skin sample + jacket sample
    draw.ellipse((150, 210, 310, 380), fill=(224, 178, 146))
    draw.rounded_rectangle((110, 385, 350, 610), radius=48, fill=(58, 66, 94))
    draw.ellipse((195, 275, 215, 295), fill=(48, 38, 36))
    draw.ellipse((250, 275, 270, 295), fill=(48, 38, 36))
    img.save(ref_path, format="JPEG", quality=92)
    return ref_path


def apply_lut_to_image_ffmpeg(
    ffmpeg_path: str,
    src_image: Path,
    cube_path: Path,
    out_image: Path,
    *,
    intensity: float = 100.0,
) -> Path:
    """Apply a .cube 3D LUT onto an image via FFmpeg with intensity blending (0..100%)."""
    out_image.parent.mkdir(parents=True, exist_ok=True)
    alpha = max(0.0, min(1.0, float(intensity) / 100.0))

    if alpha <= 0.001:
        with Image.open(src_image) as im:
            im.convert("RGB").save(out_image, format="JPEG", quality=90)
        return out_image

    escaped = escape_ffmpeg_filter_path(cube_path)
    if alpha >= 0.999:
        vf = f"lut3d=file='{escaped}'"
    else:
        # Blend original and LUT-graded frame with exact opacity = alpha
        vf = (
            f"split[orig][graded];"
            f"[graded]lut3d=file='{escaped}',format=rgba,colorchannelmixer=aa={alpha:.3f}[fg];"
            f"[orig]format=rgba[bg];"
            f"[bg][fg]overlay=shortest=1,format=rgb24"
        )

    cmd = [
        ffmpeg_path,
        "-y",
        "-hide_banner",
        "-loglevel",
        "error",
        "-i",
        str(src_image),
        "-vf",
        vf,
        "-frames:v",
        "1",
        "-q:v",
        "3",
        str(out_image),
    ]
    res = subprocess.run(cmd, capture_output=True, text=True, timeout=25)
    if res.returncode != 0 or not out_image.is_file():
        raise RuntimeError(f"FFmpeg áp filter lỗi: {res.stderr.strip() or 'không rõ nguyên nhân'}")
    return out_image


def build_preview_cache_key(src_image: Path, cube_path: Path, intensity: float) -> str:
    st_src = src_image.stat()
    st_lut = cube_path.stat()
    raw = f"{src_image}|{st_src.st_mtime_ns}|{st_src.st_size}|{cube_path}|{st_lut.st_mtime_ns}|{round(intensity, 1)}"
    return hashlib.sha1(raw.encode("utf-8")).hexdigest()[:20]
