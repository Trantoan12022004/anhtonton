from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict, dataclass
from datetime import datetime
import hashlib
import json
import math
import os
from pathlib import Path
import re
import secrets
import subprocess
import threading
from typing import Any

VIDEO_EXTENSIONS = {".mp4", ".mov", ".mkv", ".webm", ".m4v", ".avi"}

VIDEO_MIME_TYPES = {
    ".mp4": "video/mp4",
    ".m4v": "video/mp4",
    ".mov": "video/quicktime",
    ".webm": "video/webm",
    ".mkv": "video/x-matroska",
    ".avi": "video/x-msvideo",
}

INVALID_FILENAME_CHARS = re.compile(r'[<>:"/\\|?*\x00-\x1f]')


@dataclass
class VideoMetadata:
    duration_seconds: float | None = None
    width: int | None = None
    height: int | None = None
    aspect_ratio: str | None = None
    fps: float | None = None
    codec: str | None = None
    size_bytes: int = 0


_probe_cache: dict[tuple[str, int, int], VideoMetadata] = {}
_probe_cache_lock = threading.Lock()
_disk_cache_loaded_path: Path | None = None
_disk_cache_entries: dict[str, dict[str, Any]] = {}
_MAX_DISK_CACHE_ENTRIES = 20000

_bg_probe_executor: ThreadPoolExecutor | None = None
_bg_probe_lock = threading.Lock()
_bg_probe_inflight: set[str] = set()

_THUMB_SEMAPHORE = threading.BoundedSemaphore(3)
_thumb_locks_guard = threading.Lock()
_thumb_file_locks: dict[str, threading.Lock] = {}

_WIN_NO_WINDOW: int = getattr(subprocess, "CREATE_NO_WINDOW", 0)
_DURATION_HMS_RE = re.compile(r"(\d+):(\d{1,2}):(\d{1,2}(?:\.\d+)?)")
_FFMPEG_DURATION_RE = re.compile(r"Duration:\s*(\d+:\d{1,2}:\d{1,2}(?:\.\d+)?)")
_FFMPEG_VIDEO_STREAM_RE = re.compile(r"Stream\s+#\d+:\d+[^\n]*?:\s*Video:\s*([^\n]+)")
_FFMPEG_RES_RE = re.compile(r"(?:^|,\s*)(\d{2,5})x(\d{2,5})(?:\s|\[|,|$)")
_FFMPEG_FPS_RE = re.compile(r"(\d+(?:\.\d+)?)\s*fps")
_FFMPEG_ROTATE_RE = re.compile(r"(?:rotation of\s*(-?\d+(?:\.\d+)?)\s*degrees|rotate\s*:\s*(-?\d+))", re.IGNORECASE)


def is_video_file(path: Path) -> bool:
    return path.is_file() and path.suffix.lower() in VIDEO_EXTENSIONS


def guess_video_mime(path: Path) -> str:
    return VIDEO_MIME_TYPES.get(path.suffix.lower(), "application/octet-stream")


def natural_sort_key(name: str) -> list[Any]:
    parts = re.split(r"(\d+)", name.lower())
    return [int(p) if p.isdigit() else p for p in parts]


def is_path_within_roots(target: Path, allowed_roots: list[Path]) -> bool:
    try:
        resolved_target = target.resolve()
    except OSError:
        return False

    for root in allowed_roots:
        try:
            resolved_root = root.resolve()
            if resolved_target == resolved_root or resolved_target.is_relative_to(resolved_root):
                return True
        except OSError:
            continue
    return False


def format_aspect_ratio(width: int | None, height: int | None) -> str | None:
    if not width or not height or width <= 0 or height <= 0:
        return None
    g = math.gcd(width, height)
    rw, rh = width // g, height // g
    # Map common slightly off aspect ratios to human-friendly labels
    ratio = width / height
    if abs(ratio - 9 / 16) < 0.03:
        return "9:16"
    if abs(ratio - 16 / 9) < 0.03:
        return "16:9"
    if abs(ratio - 1.0) < 0.03:
        return "1:1"
    if abs(ratio - 4 / 5) < 0.03:
        return "4:5"
    if abs(ratio - 3 / 4) < 0.03:
        return "3:4"
    return f"{rw}:{rh}"


def _parse_fps(raw: str | None) -> float | None:
    if not raw or raw in ("0/0", "N/A"):
        return None
    if "/" in raw:
        num, den = raw.split("/", 1)
        try:
            d = float(den)
            return round(float(num) / d, 2) if d > 0 else None
        except ValueError:
            return None
    try:
        return round(float(raw), 2)
    except ValueError:
        return None


def _parse_duration_hms(raw: str | None) -> float | None:
    if not raw:
        return None
    m = _DURATION_HMS_RE.search(str(raw).strip())
    if not m:
        return None
    try:
        hours = int(m.group(1))
        minutes = int(m.group(2))
        seconds = float(m.group(3))
        total = hours * 3600.0 + minutes * 60.0 + seconds
        return round(total, 2) if total > 0 else None
    except ValueError:
        return None


def _derive_sibling_ffmpeg(ffprobe_path: str) -> str:
    raw = (ffprobe_path or "").strip()
    if raw and ("/" in raw or "\\" in raw):
        p = Path(raw)
        cand_name = "ffmpeg.exe" if p.suffix.lower() == ".exe" else "ffmpeg"
        sibling = p.with_name(cand_name)
        if sibling.is_file():
            return str(sibling)
    return "ffmpeg"


def _probe_via_ffmpeg_fallback(video_path: Path, ffmpeg_path: str, meta: VideoMetadata) -> None:
    """Fallback metadata probe using `ffmpeg -i` when ffprobe fails, is blocked, or lacks container fields."""
    try:
        proc = subprocess.run(
            [ffmpeg_path, "-hide_banner", "-i", str(video_path)],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=25,
            check=False,
            creationflags=_WIN_NO_WINDOW,
        )
    except (FileNotFoundError, OSError, subprocess.SubprocessError):
        return

    text = f"{proc.stdout or ''}\n{proc.stderr or ''}"
    if meta.duration_seconds is None:
        dm = _FFMPEG_DURATION_RE.search(text)
        if dm:
            meta.duration_seconds = _parse_duration_hms(dm.group(1))

    vm = _FFMPEG_VIDEO_STREAM_RE.search(text)
    if vm:
        line = vm.group(1)
        codec_token = line.split(",", 1)[0].strip().split(" ", 1)[0].strip()
        if codec_token and not meta.codec:
            meta.codec = codec_token
        rm = _FFMPEG_RES_RE.search(line)
        if rm:
            w = int(rm.group(1))
            h = int(rm.group(2))
            rot_m = _FFMPEG_ROTATE_RE.search(text)
            rotation = 0
            if rot_m:
                rot_val = rot_m.group(1) or rot_m.group(2)
                try:
                    rotation = abs(int(round(float(rot_val)))) % 360
                except (TypeError, ValueError):
                    rotation = 0
            if rotation in (90, 270) and w and h:
                w, h = h, w
            meta.width = w
            meta.height = h
            meta.aspect_ratio = format_aspect_ratio(w, h)
        if meta.fps is None:
            fm = _FFMPEG_FPS_RE.search(line)
            if fm:
                try:
                    meta.fps = round(float(fm.group(1)), 2)
                except ValueError:
                    pass


def _default_probe_cache_file(cache_dir: Path | None = None) -> Path | None:
    try:
        if cache_dir is not None:
            cache_dir.mkdir(parents=True, exist_ok=True)
            return cache_dir / "video_probe_cache.json"
        from app.core.config import get_settings

        thumbs = get_settings().resolved_thumbs_dir
        return thumbs / "video_probe_cache.json"
    except Exception:
        return None


def _disk_key(resolved_path: str, mtime_ns: int, size: int) -> str:
    return f"{resolved_path}|{mtime_ns}|{size}"


def _ensure_disk_cache_loaded(cache_file: Path | None) -> None:
    global _disk_cache_loaded_path, _disk_cache_entries
    if cache_file is None:
        return
    if _disk_cache_loaded_path == cache_file:
        return
    entries: dict[str, dict[str, Any]] = {}
    if cache_file.is_file():
        try:
            raw = json.loads(cache_file.read_text(encoding="utf-8"))
            if isinstance(raw, dict):
                entries = {
                    str(k): v for k, v in raw.items() if isinstance(v, dict)
                }
        except (OSError, json.JSONDecodeError, ValueError):
            entries = {}
    _disk_cache_entries = entries
    _disk_cache_loaded_path = cache_file


def _flush_disk_cache_locked(cache_file: Path | None) -> None:
    if cache_file is None:
        return
    try:
        if len(_disk_cache_entries) > _MAX_DISK_CACHE_ENTRIES:
            excess = len(_disk_cache_entries) - _MAX_DISK_CACHE_ENTRIES
            for old_key in list(_disk_cache_entries.keys())[:excess]:
                _disk_cache_entries.pop(old_key, None)
        cache_file.parent.mkdir(parents=True, exist_ok=True)
        tmp = cache_file.with_suffix(f".{secrets.token_hex(4)}.tmp")
        tmp.write_text(
            json.dumps(_disk_cache_entries, ensure_ascii=False, separators=(",", ":")),
            encoding="utf-8",
        )
        os.replace(tmp, cache_file)
    except OSError:
        pass


def _meta_from_dict(data: dict[str, Any], size_bytes: int) -> VideoMetadata:
    return VideoMetadata(
        duration_seconds=data.get("duration_seconds"),
        width=data.get("width"),
        height=data.get("height"),
        aspect_ratio=data.get("aspect_ratio"),
        fps=data.get("fps"),
        codec=data.get("codec"),
        size_bytes=size_bytes,
    )


def get_cached_video_metadata(
    video_path: Path,
    *,
    cache_dir: Path | None = None,
) -> VideoMetadata | None:
    """Fast non-blocking lookup from RAM / persistent disk cache. Never spawns subprocess."""
    try:
        resolved = str(video_path.resolve())
        st = video_path.stat()
    except OSError:
        return None

    ram_key = (resolved, st.st_mtime_ns, st.st_size)
    cache_file = _default_probe_cache_file(cache_dir)
    with _probe_cache_lock:
        cached = _probe_cache.get(ram_key)
        if cached is not None:
            return cached
        _ensure_disk_cache_loaded(cache_file)
        d_entry = _disk_cache_entries.get(_disk_key(resolved, st.st_mtime_ns, st.st_size))
        if d_entry is not None:
            meta = _meta_from_dict(d_entry, st.st_size)
            _probe_cache[ram_key] = meta
            return meta
    return None


def _store_cached_video_metadata(
    resolved_path: str,
    mtime_ns: int,
    size: int,
    meta: VideoMetadata,
    *,
    cache_dir: Path | None = None,
) -> None:
    ram_key = (resolved_path, mtime_ns, size)
    cache_file = _default_probe_cache_file(cache_dir)
    with _probe_cache_lock:
        _probe_cache[ram_key] = meta
        _ensure_disk_cache_loaded(cache_file)
        _disk_cache_entries[_disk_key(resolved_path, mtime_ns, size)] = asdict(meta)
        _flush_disk_cache_locked(cache_file)


def schedule_background_probe(
    paths: list[Path],
    ffprobe_path: str = "ffprobe",
    *,
    ffmpeg_path: str | None = None,
    cache_dir: Path | None = None,
) -> None:
    """Warm up persistent metadata cache in background without blocking HTTP list responses."""
    global _bg_probe_executor
    if not paths:
        return
    to_run: list[Path] = []
    with _bg_probe_lock:
        if _bg_probe_executor is None:
            _bg_probe_executor = ThreadPoolExecutor(
                max_workers=2, thread_name_prefix="video-probe"
            )
        for p in paths:
            try:
                key = str(p.resolve())
            except OSError:
                continue
            if key in _bg_probe_inflight:
                continue
            _bg_probe_inflight.add(key)
            to_run.append(p)
        executor = _bg_probe_executor

    def _worker(target: Path) -> None:
        key = ""
        try:
            key = str(target.resolve())
            probe_video_metadata(
                target,
                ffprobe_path=ffprobe_path,
                ffmpeg_path=ffmpeg_path,
                cache_dir=cache_dir,
            )
        except Exception:
            pass
        finally:
            if key:
                with _bg_probe_lock:
                    _bg_probe_inflight.discard(key)

    for target_path in to_run:
        try:
            executor.submit(_worker, target_path)
        except RuntimeError:
            with _bg_probe_lock:
                _bg_probe_inflight.discard(str(target_path))


def evict_video_caches(
    video_path: Path,
    thumbs_dir: Path,
    *,
    cache_dir: Path | None = None,
) -> bool:
    """Remove cached thumbnail file (if present) and evict probe cache entries for this video path.

    Call BEFORE deleting the physical video file so stat() can compute the exact thumbnail digest.
    Returns True if a thumbnail file was deleted.
    """
    deleted_thumb = False
    try:
        resolved = str(video_path.resolve())
    except OSError:
        resolved = str(video_path)

    if video_path.is_file():
        try:
            thumb_file = thumbnail_cache_path(video_path, thumbs_dir)
            if thumb_file.is_file():
                thumb_file.unlink()
                deleted_thumb = True
        except OSError:
            pass

    cache_file = _default_probe_cache_file(cache_dir)
    prefix = f"{resolved}|"
    with _probe_cache_lock:
        for k in [rk for rk in _probe_cache if rk[0] == resolved]:
            _probe_cache.pop(k, None)
        _ensure_disk_cache_loaded(cache_file)
        removed_any = False
        for dk in [k for k in _disk_cache_entries if k.startswith(prefix)]:
            _disk_cache_entries.pop(dk, None)
            removed_any = True
        if removed_any:
            _flush_disk_cache_locked(cache_file)

    return deleted_thumb


def probe_video_metadata(
    video_path: Path,
    ffprobe_path: str = "ffprobe",
    *,
    ffmpeg_path: str | None = None,
    cache_dir: Path | None = None,
) -> VideoMetadata:
    try:
        resolved = str(video_path.resolve())
        st = video_path.stat()
    except OSError:
        return VideoMetadata()

    cached = get_cached_video_metadata(video_path, cache_dir=cache_dir)
    if cached is not None:
        return cached

    meta = VideoMetadata(size_bytes=st.st_size)
    try:
        proc = subprocess.run(
            [
                ffprobe_path,
                "-v",
                "quiet",
                "-print_format",
                "json",
                "-show_format",
                "-show_streams",
                str(video_path),
            ],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=25,
            check=False,
            creationflags=_WIN_NO_WINDOW,
        )
        if proc.returncode == 0 and proc.stdout:
            data = json.loads(proc.stdout)
            fmt = data.get("format") or {}
            if fmt.get("duration") is not None:
                try:
                    meta.duration_seconds = round(float(fmt["duration"]), 2)
                except (TypeError, ValueError):
                    pass
            if meta.duration_seconds is None:
                fmt_tags = fmt.get("tags") or {}
                if isinstance(fmt_tags, dict):
                    meta.duration_seconds = _parse_duration_hms(
                        fmt_tags.get("DURATION") or fmt_tags.get("duration")
                    )

            streams = data.get("streams") or []
            video_stream = next(
                (s for s in streams if isinstance(s, dict) and s.get("codec_type") == "video"),
                None,
            )
            if video_stream:
                w = video_stream.get("width") or video_stream.get("coded_width")
                h = video_stream.get("height") or video_stream.get("coded_height")
                # Respect display rotation metadata (e.g., 90/270 deg vertical phone video)
                side_data = video_stream.get("side_data_list") or []
                rotation = 0
                for sd in side_data:
                    if isinstance(sd, dict) and "rotation" in sd:
                        try:
                            rotation = abs(int(round(float(sd["rotation"])))) % 360
                        except (TypeError, ValueError):
                            pass
                if rotation == 0:
                    st_tags = video_stream.get("tags") or {}
                    if isinstance(st_tags, dict) and st_tags.get("rotate") is not None:
                        try:
                            rotation = abs(int(round(float(st_tags["rotate"])))) % 360
                        except (TypeError, ValueError):
                            pass
                if rotation in (90, 270) and w and h:
                    w, h = h, w

                meta.width = int(w) if w else None
                meta.height = int(h) if h else None
                meta.aspect_ratio = format_aspect_ratio(meta.width, meta.height)
                meta.fps = _parse_fps(
                    video_stream.get("avg_frame_rate") or video_stream.get("r_frame_rate")
                )
                meta.codec = video_stream.get("codec_name")
                if meta.duration_seconds is None and video_stream.get("duration") is not None:
                    try:
                        meta.duration_seconds = round(float(video_stream["duration"]), 2)
                    except (TypeError, ValueError):
                        pass
                if meta.duration_seconds is None:
                    st_tags = video_stream.get("tags") or {}
                    if isinstance(st_tags, dict):
                        meta.duration_seconds = _parse_duration_hms(
                            st_tags.get("DURATION") or st_tags.get("duration")
                        )
    except (FileNotFoundError, OSError, subprocess.SubprocessError, json.JSONDecodeError, ValueError):
        pass

    # Fallback to `ffmpeg -i` whenever ffprobe couldn't read video info (missing/blocked/unusual container)
    if meta.duration_seconds is None and meta.width is None:
        fallback_ffmpeg = (ffmpeg_path or "").strip() or _derive_sibling_ffmpeg(ffprobe_path)
        _probe_via_ffmpeg_fallback(video_path, fallback_ffmpeg, meta)

    # Only cache valid probe results so transient locks/timeouts never poison the cache
    if meta.duration_seconds is not None or meta.width is not None:
        _store_cached_video_metadata(
            resolved, st.st_mtime_ns, st.st_size, meta, cache_dir=cache_dir
        )
    return meta


def _get_thumb_lock(key: str) -> threading.Lock:
    with _thumb_locks_guard:
        lock = _thumb_file_locks.get(key)
        if lock is None:
            if len(_thumb_file_locks) > 4096:
                _thumb_file_locks.clear()
            lock = threading.Lock()
            _thumb_file_locks[key] = lock
        return lock


def thumbnail_cache_path(video_path: Path, thumbs_dir: Path) -> Path:
    st = video_path.stat()
    digest = hashlib.sha256(
        f"{video_path.resolve()}|{st.st_mtime_ns}|{st.st_size}".encode("utf-8")
    ).hexdigest()[:24]
    thumbs_dir.mkdir(parents=True, exist_ok=True)
    return thumbs_dir / f"{digest}.jpg"


def ensure_first_frame_thumbnail(
    video_path: Path, thumbs_dir: Path, ffmpeg_path: str = "ffmpeg"
) -> Path | None:
    try:
        out_path = thumbnail_cache_path(video_path, thumbs_dir)
    except OSError:
        return None

    if out_path.is_file() and out_path.stat().st_size > 0:
        return out_path

    file_lock = _get_thumb_lock(str(out_path))
    with file_lock:
        if out_path.is_file() and out_path.stat().st_size > 0:
            return out_path
        with _THUMB_SEMAPHORE:
            if out_path.is_file() and out_path.stat().st_size > 0:
                return out_path
            try:
                proc = subprocess.run(
                    [
                        ffmpeg_path,
                        "-y",
                        "-hide_banner",
                        "-loglevel",
                        "error",
                        "-i",
                        str(video_path),
                        "-frames:v",
                        "1",
                        "-q:v",
                        "3",
                        "-vf",
                        "scale='min(480,iw)':-2",
                        str(out_path),
                    ],
                    capture_output=True,
                    text=True,
                    encoding="utf-8",
                    errors="replace",
                    timeout=20,
                    check=False,
                    creationflags=_WIN_NO_WINDOW,
                )
                if proc.returncode == 0 and out_path.is_file() and out_path.stat().st_size > 0:
                    return out_path
            except (FileNotFoundError, OSError, subprocess.SubprocessError):
                pass

    return None


def extract_video_avatar_frame(
    video_path: Path,
    output_dir: Path,
    ffmpeg_path: str = "ffmpeg",
    *,
    crop_mode: str = "square_center",
    size: int = 720,
) -> Path:
    """Extract the first video preview frame as a crisp JPEG suitable for a Facebook Page avatar.

    crop_mode:
      - "square_center": center-crop 1:1 and scale to `size x size` (avoids top/bottom 9:16 banners)
      - "original_frame": keep original preview frame aspect ratio, scaling width up to `size`
    """
    if not video_path.is_file():
        raise RuntimeError(f"Không tìm thấy file video để cắt ảnh Avatar: {video_path}")

    output_dir.mkdir(parents=True, exist_ok=True)
    out_path = (output_dir / f"page_avatar_{secrets.token_hex(6)}.jpg").resolve()

    if crop_mode == "original_frame":
        vf = f"scale='max(320,min({size},iw))':-2:flags=lanczos"
    else:
        vf = f"crop='min(iw,ih)':'min(iw,ih)',scale={size}:{size}:flags=lanczos"

    proc = subprocess.run(
        [
            ffmpeg_path,
            "-y",
            "-hide_banner",
            "-loglevel",
            "error",
            "-i",
            str(video_path),
            "-frames:v",
            "1",
            "-vf",
            vf,
            "-q:v",
            "2",
            str(out_path),
        ],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=25,
        check=False,
        creationflags=_WIN_NO_WINDOW,
    )
    if proc.returncode != 0 or not out_path.is_file() or out_path.stat().st_size <= 0:
        err = (proc.stderr or "").strip() or f"FFmpeg exit code {proc.returncode}"
        out_path.unlink(missing_ok=True)
        raise RuntimeError(f"Không cắt được frame preview làm Avatar từ video: {err}")
    return out_path


def sanitize_filename(new_name: str, fallback_ext: str) -> str:
    cleaned = new_name.strip()
    if not cleaned or cleaned in (".", ".."):
        raise ValueError("Tên file không hợp lệ.")
    if INVALID_FILENAME_CHARS.search(cleaned):
        raise ValueError("Tên file chứa ký tự không hợp lệ trên Windows.")
    if not Path(cleaned).suffix:
        cleaned = f"{cleaned}{fallback_ext}"
    return cleaned


def generate_dated_random_video_stem(
    target_dir: Path,
    *,
    ext: str = ".mp4",
    reserved: set[str] | None = None,
) -> str:
    """Generate a collision-free video filename stem formatted as YYYYMMDD_<6 random digits>."""
    date_part = datetime.now().strftime("%Y%m%d")
    normalized_ext = ext if ext.startswith(".") else f".{ext}"
    for _ in range(100):
        rand_num = secrets.randbelow(900000) + 100000
        stem = f"{date_part}_{rand_num}"
        cand = (target_dir / f"{stem}{normalized_ext}").resolve()
        cand_key = str(cand).lower()
        if reserved is not None and cand_key in reserved:
            continue
        if not cand.exists():
            if reserved is not None:
                reserved.add(cand_key)
            return stem
    fallback_stem = f"{date_part}_{secrets.randbelow(90000000) + 10000000}"
    if reserved is not None:
        reserved.add(str((target_dir / f"{fallback_stem}{normalized_ext}").resolve()).lower())
    return fallback_stem
