from collections import deque
import io
from pathlib import Path
from PIL import Image


def is_rembg_available() -> bool:
    try:
        import rembg  # noqa: F401
        return True
    except Exception:
        return False


def _fallback_remove_solid_bg(img: Image.Image, tolerance: int = 38) -> Image.Image:
    """Flood-fill background removal from image corners when rembg/model is unavailable."""
    rgba = img.convert("RGBA")
    w, h = rgba.size
    if w == 0 or h == 0:
        return rgba
    px = rgba.load()

    corners = [(0, 0), (w - 1, 0), (0, h - 1), (w - 1, h - 1)]
    visited = [[False] * w for _ in range(h)]
    q: deque[tuple[int, int, tuple[int, int, int]]] = deque()

    for cx, cy in corners:
        r, g, b, a = px[cx, cy]
        if a > 0:
            visited[cy][cx] = True
            q.append((cx, cy, (r, g, b)))

    def _dist(c1: tuple[int, int, int], c2: tuple[int, int, int]) -> int:
        return abs(c1[0] - c2[0]) + abs(c1[1] - c2[1]) + abs(c1[2] - c2[2])

    max_dist = tolerance * 3
    while q:
        x, y, ref = q.popleft()
        px[x, y] = (0, 0, 0, 0)
        for nx, ny in ((x + 1, y), (x - 1, y), (x, y + 1), (x, y - 1)):
            if 0 <= nx < w and 0 <= ny < h and not visited[ny][nx]:
                r, g, b, a = px[nx, ny]
                if a == 0 or _dist((r, g, b), ref) <= max_dist:
                    visited[ny][nx] = True
                    q.append((nx, ny, ref))
    return rgba


def _trim_transparent_padding(rgba: Image.Image) -> Image.Image:
    bbox = rgba.getbbox()
    if bbox:
        return rgba.crop(bbox)
    return rgba


def process_and_save_icon(
    raw_bytes: bytes,
    dest_path: Path,
    *,
    remove_bg: bool = False,
    max_dim: int = 1024,
) -> tuple[int, int, bool]:
    """Decode uploaded image, optionally remove background offline, resize cleanly, and save RGBA PNG."""
    with Image.open(io.BytesIO(raw_bytes)) as src:
        img = src.convert("RGBA")

    if max(img.size) > max_dim:
        img.thumbnail((max_dim, max_dim), Image.Resampling.LANCZOS)

    bg_removed = False
    if remove_bg:
        try:
            from rembg import new_session, remove  # type: ignore[import-untyped]

            buf = io.BytesIO()
            img.save(buf, format="PNG")
            session = new_session("u2netp")
            out_bytes = remove(buf.getvalue(), session=session)
            with Image.open(io.BytesIO(out_bytes)) as cut:
                img = _trim_transparent_padding(cut.convert("RGBA"))
            bg_removed = True
        except Exception:
            # Offline fallback when model download/rembg is unavailable
            img = _trim_transparent_padding(_fallback_remove_solid_bg(img))
            bg_removed = True

    dest_path.parent.mkdir(parents=True, exist_ok=True)
    img.save(dest_path, format="PNG", optimize=True)
    return img.width, img.height, bg_removed
