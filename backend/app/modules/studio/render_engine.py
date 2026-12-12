from collections.abc import Callable
from dataclasses import dataclass
from functools import lru_cache
import os
from pathlib import Path
import re
import subprocess
import tempfile
import threading
from typing import Any
from PIL import Image, ImageDraw, ImageFont, ImageOps

from app.core.error_guidance import format_user_actionable_error
from app.modules.media.video_utils import probe_video_metadata

LOW_MEM_ENCODE_LOCK = threading.Lock()
_FFMPEG_OOM_RE = re.compile(
    r"(malloc\s+of\s+size\s+\d+\s+failed|cannot\s+allocate\s+memory|out\s+of\s+memory|memory\s+allocation\s+failed)",
    re.IGNORECASE,
)


def _is_ffmpeg_oom_error(err_msg: str | None) -> bool:
    return bool(_FFMPEG_OOM_RE.search(err_msg or ""))


def _default_x264_threads(requested: int | None) -> int:
    if requested is not None and requested > 0:
        return max(1, min(int(requested), 8))
    cpus = os.cpu_count() or 4
    return max(2, min(6, cpus // 2))
from app.modules.studio.ai_queue import acquire_heavy_ai_slot
from app.modules.studio.lut_utils import escape_ffmpeg_filter_path
from app.modules.studio.schemas import CanvasOverlayItem, SubtitleConfigSchema
from app.modules.studio.subtitle_engine import WordTiming, generate_ass_subtitles_for_video
from app.modules.studio.upscale_engine import (
    RenderCancelledError,
    build_hd_fast_ffmpeg_filters,
    find_realesrgan_binary,
    terminate_subprocess_safely,
    upscale_video_realesrgan_vulkan,
)


@dataclass
class RenderPresetSpec:
    filter_cube_path: Path | None = None
    filter_intensity: float = 100.0
    zoom_percent: float = 100.0
    offset_x_percent: float = 0.0
    offset_y_percent: float = 0.0
    background_mode: str = "blur"  # "blur" | "black"
    speed: float = 1.0
    enhance_mode: str = "none"  # "none" | "hd_fast" | "ai_realesrgan"
    enhance_strength: float = 55.0
    subtitle_enabled: bool = False
    subtitle_model: str = "small.en"
    subtitle_config: SubtitleConfigSchema | None = None
    overlays: list[CanvasOverlayItem] | None = None
    icon_paths_by_id: dict[int, Path] | None = None
    story_cover_path: Path | None = None
    outro_video_path: Path | None = None
    realesrgan_bin_path: str | None = None
    use_nvenc: bool = True
    max_duration_seconds: float | None = None
    x264_threads: int | None = None


@dataclass
class RenderVideoResult:
    output_path: Path
    subtitle_segments_count: int
    encoder_used: str


@lru_cache(maxsize=1)
def is_nvenc_available(ffmpeg_path: str = "ffmpeg") -> bool:
    try:
        res = subprocess.run(
            [ffmpeg_path, "-hide_banner", "-encoders"],
            capture_output=True,
            text=True,
            timeout=10,
        )
        return "h264_nvenc" in (res.stdout or "")
    except Exception:
        return False


def _has_audio_stream(ffprobe_path: str, video_path: Path) -> bool:
    try:
        res = subprocess.run(
            [
                ffprobe_path,
                "-v",
                "error",
                "-select_streams",
                "a:0",
                "-show_entries",
                "stream=codec_type",
                "-of",
                "default=noprint_wrappers=1:nokey=1",
                str(video_path),
            ],
            capture_output=True,
            text=True,
            timeout=10,
        )
        return "audio" in (res.stdout or "").lower()
    except Exception:
        return False


def _hex_to_rgba(hex_color: str | None, opacity: float = 1.0) -> tuple[int, int, int, int]:
    s = (hex_color or "#FFFFFF").strip().lstrip("#")
    if len(s) == 3:
        s = "".join(c * 2 for c in s)
    if len(s) != 6:
        s = "FFFFFF"
    try:
        r = int(s[0:2], 16)
        g = int(s[2:4], 16)
        b = int(s[4:6], 16)
    except ValueError:
        r, g, b = 255, 255, 255
    a = max(0, min(255, int(round(max(0.0, min(1.0, opacity)) * 255))))
    return (r, g, b, a)


def extract_video_frame_at_percent(
    ffmpeg_path: str,
    video_path: Path,
    duration_seconds: float,
    time_percent: float,
    out_path: Path,
) -> Path | None:
    """Extract a single frame JPEG/PNG from a video at a percentage of its duration."""
    if not video_path.is_file():
        return None
    out_path.parent.mkdir(parents=True, exist_ok=True)
    pct = max(0.0, min(100.0, float(time_percent)))
    dur = max(0.0, float(duration_seconds or 0.0))
    ts = max(0.0, min(max(0.0, dur - 0.15), dur * (pct / 100.0))) if dur > 0.2 else 0.0

    for seek_ts in (ts, 0.0):
        try:
            cmd = [
                ffmpeg_path,
                "-y",
                "-hide_banner",
                "-loglevel",
                "error",
                "-ss",
                f"{seek_ts:.3f}",
                "-i",
                str(video_path),
                "-frames:v",
                "1",
                "-q:v",
                "2",
                str(out_path),
            ]
            subprocess.run(cmd, capture_output=True, text=True, timeout=20)
            if out_path.is_file() and out_path.stat().st_size > 200:
                return out_path
        except Exception:
            continue
    return None


def _resolve_windows_font(
    font_name: str,
    bold: bool,
    size_px: int,
    *,
    italic: bool = False,
) -> tuple[ImageFont.FreeTypeFont | ImageFont.ImageFont, bool]:
    """Return (font, needs_synthetic_italic)."""
    win_fonts = Path(os.environ.get("WINDIR", "C:\\Windows")) / "Fonts"
    lname = (font_name or "arial").strip().lower()

    # Each candidate is (filename, is_natively_italic)
    candidates: list[tuple[str, bool]] = []
    if "arial black" in lname or "ariblk" in lname:
        candidates = [("ariblk.ttf", False), ("impact.ttf", False), ("arialbd.ttf", False)]
    elif "impact" in lname:
        candidates = [("impact.ttf", False), ("ariblk.ttf", False), ("arialbd.ttf", False)]
    elif "segoe" in lname:
        if bold and italic:
            candidates = [("segoeuiz.ttf", True), ("segoeuii.ttf", True), ("segoeuib.ttf", False)]
        elif italic:
            candidates = [("segoeuii.ttf", True), ("segoeui.ttf", False)]
        else:
            candidates = [("segoeuib.ttf" if bold else "segoeui.ttf", False), ("arialbd.ttf", False)]
    elif "georgia" in lname or "serif" in lname:
        if bold and italic:
            candidates = [("georgiaz.ttf", True), ("georgiai.ttf", True), ("georgiab.ttf", False)]
        elif italic:
            candidates = [("georgiai.ttf", True), ("georgia.ttf", False)]
        else:
            candidates = [("georgiab.ttf" if bold else "georgia.ttf", False), ("timesbd.ttf", False)]
    elif "tahoma" in lname:
        candidates = [("tahomabd.ttf" if bold else "tahoma.ttf", False)]
    elif "trebuchet" in lname:
        if bold and italic:
            candidates = [("trebucbi.ttf", True), ("trebucit.ttf", True), ("trebucbd.ttf", False)]
        elif italic:
            candidates = [("trebucit.ttf", True), ("trebuc.ttf", False)]
        else:
            candidates = [("trebucbd.ttf" if bold else "trebuc.ttf", False)]
    elif "verdana" in lname:
        if bold and italic:
            candidates = [("verdanaz.ttf", True), ("verdanai.ttf", True), ("verdanab.ttf", False)]
        elif italic:
            candidates = [("verdanai.ttf", True), ("verdana.ttf", False)]
        else:
            candidates = [("verdanab.ttf" if bold else "verdana.ttf", False)]
    else:
        if bold and italic:
            candidates = [("arialbi.ttf", True), ("ariali.ttf", True), ("arialbd.ttf", False)]
        elif italic:
            candidates = [("ariali.ttf", True), ("arial.ttf", False)]
        else:
            candidates = [("arialbd.ttf" if bold else "arial.ttf", False), ("segoeuib.ttf", False)]

    for fname, is_native_italic in candidates:
        p = win_fonts / fname
        if p.is_file():
            try:
                return ImageFont.truetype(str(p), size=max(12, size_px)), (italic and not is_native_italic)
            except Exception:
                continue
    return ImageFont.load_default(), italic


def _apply_rounded_corners(img: Image.Image, radius: int) -> Image.Image:
    if radius <= 0:
        return img
    w, h = img.size
    rad = min(radius, w // 2, h // 2)
    if rad <= 0:
        return img
    mask = Image.new("L", (w, h), 0)
    mdraw = ImageDraw.Draw(mask)
    mdraw.rounded_rectangle([0, 0, w, h], radius=rad, fill=255)
    out = img.copy()
    alpha = out.getchannel("A")
    combined = Image.composite(alpha, Image.new("L", (w, h), 0), mask)
    out.putalpha(combined)
    return out


def _wrap_text_lines(draw: ImageDraw.ImageDraw, text: str, font, max_px: int) -> list[str]:
    lines: list[str] = []
    for raw_para in text.splitlines():
        words = raw_para.split()
        if not words:
            lines.append("")
            continue
        cur = words[0]
        for w in words[1:]:
            test = f"{cur} {w}"
            bbox = draw.textbbox((0, 0), test, font=font)
            if (bbox[2] - bbox[0]) <= max_px:
                cur = test
            else:
                lines.append(cur)
                cur = w
        lines.append(cur)
    return lines or [text]


def render_overlays_rgba_png(
    canvas_w: int,
    canvas_h: int,
    overlays: list[CanvasOverlayItem],
    icon_paths_by_id: dict[int, Path],
    out_png_path: Path,
    *,
    overlay_image_paths_by_id: dict[str, Path] | None = None,
) -> Path | None:
    """Composite all Text boxes, Banner images, and Icon stickers onto one RGBA PNG matching the Frontend Canvas."""
    if not overlays:
        return None

    scale_factor = canvas_w / 1080.0
    canvas = Image.new("RGBA", (canvas_w, canvas_h), (0, 0, 0, 0))
    draw = ImageDraw.Draw(canvas, "RGBA")

    ordered = sorted(overlays, key=lambda item: item.z_index)
    drew_anything = False
    dyn_img_map = overlay_image_paths_by_id or {}

    for item in ordered:
        cx = int(round(canvas_w * (item.x_percent / 100.0)))
        cy = int(round(canvas_h * (item.y_percent / 100.0)))

        if item.kind == "icon":
            icon_file = dyn_img_map.get(item.id) or (
                icon_paths_by_id.get(item.icon_id) if item.icon_id is not None else None
            )
            if not icon_file or not icon_file.is_file():
                continue
            try:
                with Image.open(icon_file) as src_icon:
                    ico = src_icon.convert("RGBA")
                target_w = max(16, int(round(canvas_w * (item.width_percent / 100.0))))
                if item.height_percent is not None:
                    target_h = max(16, int(round(canvas_h * (item.height_percent / 100.0))))
                    fit_mode = getattr(item, "fit_mode", "contain") or "contain"
                    if fit_mode == "cover":
                        crop_x = max(0.0, min(1.0, float(getattr(item, "crop_x_percent", 50.0)) / 100.0))
                        crop_y = max(0.0, min(1.0, float(getattr(item, "crop_y_percent", 50.0)) / 100.0))
                        ico = ImageOps.fit(
                            ico,
                            (target_w, target_h),
                            method=Image.Resampling.LANCZOS,
                            centering=(crop_x, crop_y),
                        )
                    elif fit_mode == "contain":
                        contained = ImageOps.contain(ico, (target_w, target_h), method=Image.Resampling.LANCZOS)
                        box_img = Image.new("RGBA", (target_w, target_h), (0, 0, 0, 0))
                        ox = (target_w - contained.width) // 2
                        oy = (target_h - contained.height) // 2
                        box_img.alpha_composite(contained, (ox, oy))
                        ico = box_img
                    else:
                        ico = ico.resize((target_w, target_h), Image.Resampling.LANCZOS)
                else:
                    ratio = ico.height / max(1, ico.width)
                    target_h = max(16, int(round(target_w * ratio)))
                    ico = ico.resize((target_w, target_h), Image.Resampling.LANCZOS)

                rad = max(0, int(round(getattr(item, "border_radius", 0) * scale_factor)))
                if rad > 0:
                    ico = _apply_rounded_corners(ico, rad)

                if item.opacity < 0.99:
                    alpha = ico.getchannel("A").point(lambda v: int(v * item.opacity))
                    ico.putalpha(alpha)
                paste_x = int(round(cx - target_w / 2.0))
                paste_y = int(round(cy - target_h / 2.0))
                canvas.alpha_composite(ico, (paste_x, paste_y))
                drew_anything = True
            except Exception:
                continue

        elif item.kind == "text" and item.text and item.text.strip():
            raw_text = item.text.strip()
            if getattr(item, "uppercase", False):
                raw_text = raw_text.upper()
            font_px = max(14, int(round(item.font_size * scale_factor)))
            is_italic = bool(getattr(item, "italic", False))
            font, synthetic_italic = _resolve_windows_font(
                item.font_name, item.bold, font_px, italic=is_italic
            )
            pad_x = int(round(item.padding_x * scale_factor))
            pad_y = int(round(item.padding_y * scale_factor))
            max_box_outer_w = max(96, int(round(canvas_w * (item.max_width_percent / 100.0))))
            max_inner_w = max(48, max_box_outer_w - pad_x * 2)
            lines = _wrap_text_lines(draw, raw_text, font, max_inner_w)

            line_heights: list[int] = []
            line_widths: list[int] = []
            stroke_w = max(0, int(round(item.stroke_width * scale_factor)))
            for ln in lines:
                bbox = draw.textbbox((0, 0), ln or " ", font=font, stroke_width=stroke_w)
                line_widths.append(bbox[2] - bbox[0])
                line_heights.append(max(font_px, bbox[3] - bbox[1]))

            lh_mult = float(getattr(item, "line_height", 1.18) or 1.18)
            line_gap = max(2, int(round(font_px * max(0.0, lh_mult - 0.96))))
            total_text_w = max(line_widths) if line_widths else 0
            total_text_h = sum(line_heights) + line_gap * max(0, len(lines) - 1)

            auto_box_w = total_text_w + pad_x * 2
            box_w = max(auto_box_w, max_box_outer_w) if item.fixed_width else auto_box_w
            box_h = total_text_h + pad_y * 2
            left = int(round(cx - box_w / 2.0))
            top = int(round(cy - box_h / 2.0))

            if item.bg_color and item.bg_opacity > 0.01:
                bg_rgba = _hex_to_rgba(item.bg_color, item.bg_opacity * item.opacity)
                radius = max(0, int(round(item.border_radius * scale_factor)))
                draw.rounded_rectangle(
                    [left, top, left + box_w, top + box_h],
                    radius=radius,
                    fill=bg_rgba,
                )

            text_rgba = _hex_to_rgba(item.text_color, item.opacity)
            stroke_rgba = (
                _hex_to_rgba(item.stroke_color, item.opacity)
                if item.stroke_color and stroke_w > 0
                else None
            )
            shadow_on = bool(getattr(item, "shadow_enabled", False))
            shadow_rgba = (0, 0, 0, max(0, min(255, int(round(200 * item.opacity)))))
            shadow_dx = max(2, int(round(4 * scale_factor)))
            shadow_dy = max(3, int(round(5 * scale_factor)))

            if synthetic_italic:
                # Render text into an offscreen buffer and apply clean CapCut-style italic shear
                margin = max(24, stroke_w * 2 + int(round(total_text_h * 0.28)) + 16)
                buf_w = max(16, total_text_w + margin * 2)
                buf_h = max(16, total_text_h + margin * 2)
                txt_layer = Image.new("RGBA", (buf_w, buf_h), (0, 0, 0, 0))
                tdraw = ImageDraw.Draw(txt_layer, "RGBA")
                cur_y = margin
                for ln, lw, lh in zip(lines, line_widths, line_heights):
                    tx = int(round(buf_w / 2.0 - lw / 2.0))
                    if shadow_on:
                        tdraw.text(
                            (tx + shadow_dx, cur_y + shadow_dy),
                            ln,
                            font=font,
                            fill=shadow_rgba,
                            stroke_width=stroke_w if stroke_rgba else 0,
                            stroke_fill=shadow_rgba if stroke_rgba else None,
                        )
                    tdraw.text(
                        (tx, cur_y),
                        ln,
                        font=font,
                        fill=text_rgba,
                        stroke_width=stroke_w if stroke_rgba else 0,
                        stroke_fill=stroke_rgba,
                    )
                    cur_y += lh + line_gap

                shear = 0.20
                x_shift = -shear * (buf_h / 2.0)
                slanted = txt_layer.transform(
                    (buf_w, buf_h),
                    Image.Transform.AFFINE,
                    (1.0, shear, x_shift, 0.0, 1.0, 0.0),
                    resample=Image.Resampling.BICUBIC,
                )
                paste_x = int(round(cx - buf_w / 2.0))
                paste_y = int(round(cy - buf_h / 2.0))
                canvas.alpha_composite(slanted, (paste_x, paste_y))
            else:
                cur_y = top + pad_y
                for ln, lw, lh in zip(lines, line_widths, line_heights):
                    tx = int(round(cx - lw / 2.0))
                    if shadow_on:
                        draw.text(
                            (tx + shadow_dx, cur_y + shadow_dy),
                            ln,
                            font=font,
                            fill=shadow_rgba,
                            stroke_width=stroke_w if stroke_rgba else 0,
                            stroke_fill=shadow_rgba if stroke_rgba else None,
                        )
                    draw.text(
                        (tx, cur_y),
                        ln,
                        font=font,
                        fill=text_rgba,
                        stroke_width=stroke_w if stroke_rgba else 0,
                        stroke_fill=stroke_rgba,
                    )
                    cur_y += lh + line_gap
            drew_anything = True

    if not drew_anything:
        return None

    out_png_path.parent.mkdir(parents=True, exist_ok=True)
    canvas.save(out_png_path, format="PNG")
    return out_png_path


def _build_atempo_chain(speed: float) -> str:
    """Build FFmpeg atempo chain valid for any speed in [0.25, 4.0]."""
    spd = max(0.25, min(4.0, float(speed)))
    filters: list[str] = []
    while spd > 2.0:
        filters.append("atempo=2.0")
        spd /= 2.0
    while spd < 0.5:
        filters.append("atempo=0.5")
        spd /= 0.5
    filters.append(f"atempo={spd:.5f}")
    return ",".join(filters)


def render_video_with_preset(
    *,
    ffmpeg_path: str,
    ffprobe_path: str,
    input_video: Path,
    output_video: Path,
    spec: RenderPresetSpec,
    precomputed_words: list[WordTiming] | None = None,
    on_progress: Callable[[float, str], None] | None = None,
    cancel_event: threading.Event | None = None,
    on_process_change: Callable[[subprocess.Popen[Any] | None], None] | None = None,
) -> RenderVideoResult:
    """Execute the full local video render pipeline from a StudioPreset specification."""
    def _check_cancelled() -> None:
        if cancel_event is not None and cancel_event.is_set():
            raise RenderCancelledError("Tiến trình render đã bị hủy bởi người dùng.")

    _check_cancelled()
    if not input_video.is_file():
        raise RuntimeError(f"Không tìm thấy video nguồn: {input_video}")

    def _emit(pct: float, msg: str) -> None:
        if on_progress:
            on_progress(round(max(0.0, min(100.0, pct)), 1), msg)

    _emit(2.0, "Đang phân tích thông số video nguồn...")
    meta = probe_video_metadata(input_video, ffprobe_path)
    src_w = meta.width or 1080
    src_h = meta.height or 1920
    src_fps = meta.fps or 30.0
    src_duration = float(meta.duration_seconds or 0.0)

    # Allocate progress budget cleanly across active stages
    has_ai = spec.enhance_mode == "ai_realesrgan"
    has_sub = bool(spec.subtitle_enabled)
    has_outro = bool(spec.outro_video_path and spec.outro_video_path.is_file())
    ai_start, ai_span = 4.0, (38.0 if has_ai else 0.0)
    sub_start = ai_start + ai_span
    sub_span = 24.0 if has_sub else 0.0
    outro_span = 16.0 if has_outro else 0.0
    enc_start = sub_start + sub_span
    enc_span = max(18.0, 98.0 - outro_span - enc_start)
    outro_start = enc_start + enc_span

    # Keep even dimensions; if hd_fast is enabled on low-res vertical source (<1080w), upscale cleanly to 1080w
    target_w = src_w - (src_w % 2)
    target_h = src_h - (src_h % 2)
    if spec.enhance_mode == "hd_fast" and target_h >= target_w and target_w < 1080:
        scale_ratio = 1080.0 / float(target_w)
        target_w = 1080
        target_h = int(round(target_h * scale_ratio))
        target_h -= target_h % 2

    output_video.parent.mkdir(parents=True, exist_ok=True)
    subtitle_count = 0

    with tempfile.TemporaryDirectory(prefix="anhtonton_render_") as tmp_str:
        tmp_dir = Path(tmp_str)
        working_video = input_video

        # Step 1: Optional AI Upscale via Real-ESRGAN Vulkan GPU
        if has_ai:
            realesrgan_bin = find_realesrgan_binary(spec.realesrgan_bin_path)
            if realesrgan_bin is None:
                raise RuntimeError(
                    "Chưa cài gói AI Upscale (realesrgan-ncnn-vulkan.exe). "
                    "Hãy bấm nút 'Cài AI Upscale (GPU)' trong tab Làm nét hoặc chọn chế độ 'HD Nhanh'."
                )
            upscaled_path = tmp_dir / "upscaled_ai.mp4"
            with acquire_heavy_ai_slot(
                on_wait=lambda: _emit(ai_start, "Đang chờ lượt GPU AI (Real-ESRGAN)...")
            ):
                _check_cancelled()
                _emit(ai_start, "Đang làm nét AI 2x bằng GPU Real-ESRGAN...")
                working_video = upscale_video_realesrgan_vulkan(
                    ffmpeg_path,
                    input_video,
                    upscaled_path,
                    fps=src_fps,
                    realesrgan_bin=realesrgan_bin,
                    use_nvenc=spec.use_nvenc and is_nvenc_available(ffmpeg_path),
                    on_progress=lambda frac: _emit(
                        ai_start + ai_span * frac,
                        f"Đang làm nét AI GPU Real-ESRGAN ({int(round(frac * 100))}%)...",
                    ),
                    cancel_event=cancel_event,
                    on_process_change=on_process_change,
                )
            up_meta = probe_video_metadata(working_video, ffprobe_path)
            if up_meta.width and up_meta.height:
                if up_meta.height >= up_meta.width and up_meta.width > 1080:
                    target_w = 1080
                    target_h = int(round(up_meta.height * (1080.0 / up_meta.width)))
                    target_h -= target_h % 2
                else:
                    target_w = up_meta.width - (up_meta.width % 2)
                    target_h = up_meta.height - (up_meta.height % 2)

        # Step 2: Optional Offline English Subtitles (.ass) via faster-whisper
        _check_cancelled()
        ass_path: Path | None = None
        if has_sub:
            sub_cfg = spec.subtitle_config or SubtitleConfigSchema()
            cand_ass = tmp_dir / "subtitles.ass"
            if precomputed_words is None:
                with acquire_heavy_ai_slot(
                    on_wait=lambda: _emit(sub_start, "Đang chờ lượt tạo phụ đề AI (Whisper)...")
                ):
                    _check_cancelled()
                    _emit(sub_start, f"Đang nhận diện thoại tiếng Anh offline ({spec.subtitle_model})...")
                    subtitle_count = generate_ass_subtitles_for_video(
                        working_video,
                        cand_ass,
                        config=sub_cfg,
                        model_size=spec.subtitle_model,
                        speed=spec.speed,
                        play_res=(target_w, target_h),
                        precomputed_words=None,
                        on_progress=lambda frac: _emit(
                            sub_start + sub_span * frac,
                            f"Đang tạo phụ đề offline ({int(round(frac * 100))}%)...",
                        ),
                    )
            else:
                _emit(sub_start, "Đang ghép phụ đề đã nhận diện...")
                subtitle_count = generate_ass_subtitles_for_video(
                    working_video,
                    cand_ass,
                    config=sub_cfg,
                    model_size=spec.subtitle_model,
                    speed=spec.speed,
                    play_res=(target_w, target_h),
                    precomputed_words=precomputed_words,
                    on_progress=lambda frac: _emit(
                        sub_start + sub_span * frac,
                        f"Đang tạo phụ đề offline ({int(round(frac * 100))}%)...",
                    ),
                )
            if subtitle_count > 0 and cand_ass.is_file():
                ass_path = cand_ass

        # Step 3: Resolve dynamic Banner/Frame images & composite all Text + Image/Icon overlays into one RGBA PNG
        overlay_png: Path | None = None
        if spec.overlays:
            _emit(enc_start, "Đang tổng hợp lớp Ảnh/Banner & Text...")
            dyn_overlay_paths: dict[str, Path] = {}
            frame_cache: dict[float, Path] = {}
            for ov in spec.overlays:
                if ov.kind != "icon":
                    continue
                img_src = getattr(ov, "image_source", "icon") or "icon"
                if img_src == "story_cover":
                    if spec.story_cover_path is not None and spec.story_cover_path.is_file():
                        dyn_overlay_paths[ov.id] = spec.story_cover_path
                        continue
                    # Graceful fallback when running outside Option 2 Auto Pipeline: static icon -> video frame
                    if ov.icon_id is not None and (spec.icon_paths_by_id or {}).get(ov.icon_id):
                        continue
                    img_src = "video_frame"

                if img_src == "video_frame":
                    t_pct = round(max(0.0, min(100.0, float(getattr(ov, "frame_time_percent", 5.0)))), 1)
                    if t_pct not in frame_cache:
                        extracted = extract_video_frame_at_percent(
                            ffmpeg_path,
                            working_video,
                            src_duration,
                            t_pct,
                            tmp_dir / f"vframe_{int(round(t_pct * 10))}.jpg",
                        )
                        if extracted is not None:
                            frame_cache[t_pct] = extracted
                    if t_pct in frame_cache:
                        dyn_overlay_paths[ov.id] = frame_cache[t_pct]

            overlay_png = render_overlays_rgba_png(
                target_w,
                target_h,
                spec.overlays,
                spec.icon_paths_by_id or {},
                tmp_dir / "overlays.png",
                overlay_image_paths_by_id=dyn_overlay_paths,
            )

        # Step 4: Build FFmpeg filter_complex graph
        has_audio = _has_audio_stream(ffprobe_path, working_video)
        inputs: list[str] = ["-i", str(working_video)]
        overlay_input_idx: int | None = None
        if overlay_png is not None:
            overlay_input_idx = 1
            inputs.extend(["-i", str(overlay_png)])

        graph_parts: list[str] = []
        v_cur = "[0:v]"

        # 4a. Speed (video PTS)
        spd = max(0.5, min(2.0, float(spec.speed or 1.0)))
        if abs(spd - 1.0) > 0.005:
            graph_parts.append(f"{v_cur}setpts=PTS/{spd:.5f}[v_spd]")
            v_cur = "[v_spd]"

        # 4b. Normalize base frame size & Zoom (30..300%) + Offset X/Y + Blur/Black background
        zoom = max(30.0, min(300.0, float(spec.zoom_percent or 100.0)))
        offset_x = max(-100.0, min(100.0, float(spec.offset_x_percent or 0.0)))
        offset_y = max(-100.0, min(100.0, float(spec.offset_y_percent or 0.0)))

        graph_parts.append(
            f"{v_cur}scale={target_w}:{target_h}:flags=lanczos:force_original_aspect_ratio=decrease,"
            f"pad={target_w}:{target_h}:(ow-iw)/2:(oh-ih)/2:color=black,setsar=1[v_base]"
        )
        v_cur = "[v_base]"

        if abs(zoom - 100.0) > 0.1 or abs(offset_x) > 0.1 or abs(offset_y) > 0.1:
            fg_w = max(16, int(round(target_w * zoom / 100.0)))
            fg_h = max(16, int(round(target_h * zoom / 100.0)))
            fg_w -= fg_w % 2
            fg_h -= fg_h % 2
            shift_x_px = int(round(target_w * (offset_x / 100.0)))
            shift_y_px = int(round(target_h * (offset_y / 100.0)))

            if spec.background_mode == "blur":
                graph_parts.append(f"{v_cur}split[v_bg_src][v_fg_src]")
                graph_parts.append(
                    f"[v_bg_src]scale={target_w}:{target_h}:flags=fast_bilinear,boxblur=24:6[v_bg]"
                )
            else:
                graph_parts.append(f"{v_cur}split[v_bg_src][v_fg_src]")
                graph_parts.append(
                    f"[v_bg_src]drawbox=x=0:y=0:w=iw:h=ih:color=black@1:t=fill[v_bg]"
                )

            graph_parts.append(f"[v_fg_src]scale={fg_w}:{fg_h}:flags=lanczos[v_fg]")
            graph_parts.append(
                f"[v_bg][v_fg]overlay=(W-w)/2+({shift_x_px}):(H-h)/2+({shift_y_px}):shortest=1[v_pos]"
            )
            v_cur = "[v_pos]"

        # 4c. CapCut / Custom .cube 3D LUT + Intensity (0..100%)
        if (
            spec.filter_cube_path is not None
            and spec.filter_cube_path.is_file()
            and spec.filter_intensity > 0.5
        ):
            alpha = max(0.0, min(1.0, spec.filter_intensity / 100.0))
            escaped_lut = escape_ffmpeg_filter_path(spec.filter_cube_path)
            if alpha >= 0.995:
                graph_parts.append(f"{v_cur}lut3d=file='{escaped_lut}'[v_lut]")
            else:
                graph_parts.append(f"{v_cur}split[v_lut_orig][v_lut_src]")
                graph_parts.append(
                    f"[v_lut_src]lut3d=file='{escaped_lut}',format=rgba,"
                    f"colorchannelmixer=aa={alpha:.3f}[v_lut_fg]"
                )
                graph_parts.append("[v_lut_orig]format=rgba[v_lut_bg]")
                graph_parts.append("[v_lut_bg][v_lut_fg]overlay=shortest=1,format=yuv420p[v_lut]")
            v_cur = "[v_lut]"

        # 4d. Fast HD Sharpening (hqdn3d + CAS + unsharp)
        if spec.enhance_mode == "hd_fast":
            hd_filters = build_hd_fast_ffmpeg_filters(spec.enhance_strength)
            if hd_filters:
                graph_parts.append(f"{v_cur}{','.join(hd_filters)}[v_hd]")
                v_cur = "[v_hd]"

        # 4e. Burn ASS Subtitles
        if ass_path is not None:
            escaped_ass = escape_ffmpeg_filter_path(ass_path)
            graph_parts.append(f"{v_cur}ass=filename='{escaped_ass}'[v_sub]")
            v_cur = "[v_sub]"

        # 4f. Overlay composite PNG (Text boxes + Icons)
        if overlay_input_idx is not None:
            graph_parts.append(f"{v_cur}[{overlay_input_idx}:v]overlay=0:0:format=auto[v_ovl]")
            v_cur = "[v_ovl]"

        # Final pixel format
        graph_parts.append(f"{v_cur}format=yuv420p[v_out]")

        # Audio filter chain
        audio_map: list[str] = []
        if has_audio:
            if abs(spd - 1.0) > 0.005:
                graph_parts.append(f"[0:a]{_build_atempo_chain(spd)}[a_out]")
                audio_map = ["-map", "[a_out]", "-c:a", "aac", "-b:a", "192k"]
            else:
                audio_map = ["-map", "0:a?", "-c:a", "aac", "-b:a", "192k"]

        filter_complex = ";".join(graph_parts)
        duration_args = ["-t", f"{spec.max_duration_seconds:.2f}"] if spec.max_duration_seconds else []
        expected_out_dur = (src_duration / spd) if src_duration > 0 else 0.0
        if spec.max_duration_seconds and (expected_out_dur <= 0 or spec.max_duration_seconds < expected_out_dur):
            expected_out_dur = spec.max_duration_seconds

        main_target_path = (tmp_dir / "main_rendered.mp4") if has_outro else output_video

        x264_threads_val = _default_x264_threads(spec.x264_threads)

        def _run_encode_with_progress(codec: str, *, low_mem: bool = False) -> tuple[int, str]:
            if codec == "h264_nvenc":
                v_args = ["-c:v", "h264_nvenc", "-preset", "p4", "-cq", "22", "-b:v", "0"]
            elif low_mem:
                v_args = [
                    "-c:v",
                    "libx264",
                    "-preset",
                    "superfast",
                    "-crf",
                    "20",
                    "-threads",
                    "2",
                    "-x264-params",
                    "rc-lookahead=10:ref=1:bframes=2:sync-lookahead=4",
                ]
            else:
                v_args = [
                    "-c:v",
                    "libx264",
                    "-preset",
                    "fast",
                    "-crf",
                    "20",
                    "-threads",
                    str(x264_threads_val),
                ]
            cmd = [
                ffmpeg_path,
                "-y",
                "-hide_banner",
                "-loglevel",
                "error",
                "-progress",
                "pipe:1",
                "-nostats",
                *inputs,
                "-filter_complex",
                filter_complex,
                "-map",
                "[v_out]",
                *audio_map,
                *v_args,
                *duration_args,
                "-movflags",
                "+faststart",
                str(main_target_path),
            ]
            _check_cancelled()
            mode_label = f"{codec} · tiết kiệm RAM" if low_mem else codec
            _emit(enc_start, f"Đang xuất video chính ({mode_label})...")
            proc = subprocess.Popen(
                cmd,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                encoding="utf-8",
                errors="ignore",
            )
            if on_process_change:
                on_process_change(proc)
            last_pct = enc_start
            try:
                if proc.stdout is not None:
                    for raw_line in proc.stdout:
                        if cancel_event is not None and cancel_event.is_set():
                            terminate_subprocess_safely(proc)
                            raise RenderCancelledError("Tiến trình render đã bị hủy bởi người dùng.")
                        line = raw_line.strip()
                        if line.startswith("out_time_us=") and expected_out_dur > 0.05:
                            val_str = line.split("=", 1)[1].strip()
                            if val_str.isdigit():
                                cur_sec = int(val_str) / 1_000_000.0
                                frac = min(1.0, max(0.0, cur_sec / expected_out_dur))
                                pct = enc_start + enc_span * frac
                                if pct - last_pct >= 1.0 or frac >= 0.99:
                                    last_pct = pct
                                    _emit(pct, f"Đang xuất video ({mode_label}) — {int(round(pct))}%")
                        elif line == "progress=end":
                            _emit(enc_start + enc_span, "Hoàn tất video chính...")
                _, stderr_txt = proc.communicate(timeout=120)
                _check_cancelled()
                return proc.returncode, (stderr_txt or "").strip()
            finally:
                if on_process_change:
                    on_process_change(None)

        encoder_used = "libx264"
        if spec.use_nvenc and is_nvenc_available(ffmpeg_path):
            rc, err_msg = _run_encode_with_progress("h264_nvenc")
            if rc == 0 and main_target_path.is_file() and main_target_path.stat().st_size > 1000:
                encoder_used = "h264_nvenc"
            else:
                rc, err_msg = _run_encode_with_progress("libx264")
        else:
            rc, err_msg = _run_encode_with_progress("libx264")

        if (rc != 0 or not main_target_path.is_file()) and _is_ffmpeg_oom_error(err_msg):
            with LOW_MEM_ENCODE_LOCK:
                _check_cancelled()
                _emit(enc_start, "RAM hệ thống đang đầy — thử xuất lại ở chế độ tiết kiệm bộ nhớ...")
                rc, err_msg = _run_encode_with_progress("libx264", low_mem=True)
                if rc == 0:
                    encoder_used = "libx264"

        if rc != 0 or not main_target_path.is_file():
            if _is_ffmpeg_oom_error(err_msg):
                raise RuntimeError(
                    format_user_actionable_error(
                        "Máy tính không đủ RAM trống để xuất video (lỗi bộ nhớ x264)",
                        "Giảm số luồng song song xuống 1–2 luồng, đóng bớt các ứng dụng tốn RAM (Chrome, CapCut...) rồi bấm Chạy lại.",
                    )
                )
            raise RuntimeError(f"FFmpeg render video thất bại: {err_msg or 'lỗi không xác định'}")

        # Step 5: Append Outro video to the end (normalizing resolution, fps, and audio tracks)
        if has_outro and spec.outro_video_path is not None:
            _emit(outro_start, "Đang ghép video Outro vào cuối...")
            main_meta = probe_video_metadata(main_target_path, ffprobe_path)
            outro_meta = probe_video_metadata(spec.outro_video_path, ffprobe_path)
            main_dur = max(0.1, float(main_meta.duration_seconds or expected_out_dur or 1.0))
            outro_dur = max(0.1, float(outro_meta.duration_seconds or 1.0))
            total_concat_dur = main_dur + outro_dur
            out_fps = round(float(main_meta.fps or src_fps or 30.0), 3)

            main_has_audio = _has_audio_stream(ffprobe_path, main_target_path)
            outro_has_audio = _has_audio_stream(ffprobe_path, spec.outro_video_path)

            concat_parts: list[str] = [
                f"[0:v]scale={target_w}:{target_h}:flags=lanczos:force_original_aspect_ratio=decrease,"
                f"pad={target_w}:{target_h}:(ow-iw)/2:(oh-ih)/2:color=black,setsar=1,fps={out_fps},format=yuv420p[v0]",
                f"[1:v]scale={target_w}:{target_h}:flags=lanczos:force_original_aspect_ratio=decrease,"
                f"pad={target_w}:{target_h}:(ow-iw)/2:(oh-ih)/2:color=black,setsar=1,fps={out_fps},format=yuv420p[v1]",
            ]
            if main_has_audio:
                concat_parts.append("[0:a]aresample=44100,aformat=sample_fmts=fltp:channel_layouts=stereo[a0]")
            else:
                concat_parts.append(f"anullsrc=r=44100:cl=stereo:d={main_dur:.3f}[a0]")

            if outro_has_audio:
                concat_parts.append("[1:a]aresample=44100,aformat=sample_fmts=fltp:channel_layouts=stereo[a1]")
            else:
                concat_parts.append(f"anullsrc=r=44100:cl=stereo:d={outro_dur:.3f}[a1]")

            concat_parts.append("[v0][a0][v1][a1]concat=n=2:v=1:a=1[vc][ac]")
            concat_graph = ";".join(concat_parts)

            def _run_concat(codec: str, *, low_mem: bool = False) -> tuple[int, str]:
                if codec == "h264_nvenc":
                    v_args = ["-c:v", "h264_nvenc", "-preset", "p4", "-cq", "22", "-b:v", "0"]
                elif low_mem:
                    v_args = [
                        "-c:v",
                        "libx264",
                        "-preset",
                        "superfast",
                        "-crf",
                        "20",
                        "-threads",
                        "2",
                        "-x264-params",
                        "rc-lookahead=10:ref=1:bframes=2:sync-lookahead=4",
                    ]
                else:
                    v_args = [
                        "-c:v",
                        "libx264",
                        "-preset",
                        "fast",
                        "-crf",
                        "20",
                        "-threads",
                        str(x264_threads_val),
                    ]
                c_cmd = [
                    ffmpeg_path,
                    "-y",
                    "-hide_banner",
                    "-loglevel",
                    "error",
                    "-progress",
                    "pipe:1",
                    "-nostats",
                    "-i",
                    str(main_target_path),
                    "-i",
                    str(spec.outro_video_path),
                    "-filter_complex",
                    concat_graph,
                    "-map",
                    "[vc]",
                    "-map",
                    "[ac]",
                    *v_args,
                    "-pix_fmt",
                    "yuv420p",
                    "-c:a",
                    "aac",
                    "-b:a",
                    "192k",
                    "-movflags",
                    "+faststart",
                    str(output_video),
                ]
                _check_cancelled()
                proc = subprocess.Popen(
                    c_cmd,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.PIPE,
                    text=True,
                    encoding="utf-8",
                    errors="ignore",
                )
                if on_process_change:
                    on_process_change(proc)
                last_pct = outro_start
                try:
                    if proc.stdout is not None:
                        for raw_line in proc.stdout:
                            if cancel_event is not None and cancel_event.is_set():
                                terminate_subprocess_safely(proc)
                                raise RenderCancelledError("Tiến trình render đã bị hủy bởi người dùng.")
                            line = raw_line.strip()
                            if line.startswith("out_time_us=") and total_concat_dur > 0.1:
                                val_str = line.split("=", 1)[1].strip()
                                if val_str.isdigit():
                                    frac = min(1.0, max(0.0, (int(val_str) / 1_000_000.0) / total_concat_dur))
                                    pct = outro_start + outro_span * frac
                                    if pct - last_pct >= 1.0 or frac >= 0.99:
                                        last_pct = pct
                                        _emit(pct, f"Đang ghép Outro — {int(round(pct))}%")
                    _, stderr_txt = proc.communicate(timeout=180)
                    _check_cancelled()
                    return proc.returncode, (stderr_txt or "").strip()
                finally:
                    if on_process_change:
                        on_process_change(None)

            c_rc, c_err = _run_concat(encoder_used)
            if (c_rc != 0 or not output_video.is_file()) and encoder_used == "h264_nvenc":
                c_rc, c_err = _run_concat("libx264")
                if c_rc == 0:
                    encoder_used = "libx264"
            if (c_rc != 0 or not output_video.is_file()) and _is_ffmpeg_oom_error(c_err):
                with LOW_MEM_ENCODE_LOCK:
                    _check_cancelled()
                    _emit(outro_start, "RAM hệ thống đang đầy — thử ghép Outro ở chế độ tiết kiệm bộ nhớ...")
                    c_rc, c_err = _run_concat("libx264", low_mem=True)
                    if c_rc == 0:
                        encoder_used = "libx264"
            if c_rc != 0 or not output_video.is_file():
                if _is_ffmpeg_oom_error(c_err):
                    raise RuntimeError(
                        format_user_actionable_error(
                            "Máy tính không đủ RAM trống để ghép video Outro (lỗi bộ nhớ x264)",
                            "Giảm số luồng song song xuống 1–2 luồng, đóng bớt các ứng dụng tốn RAM rồi bấm Chạy lại.",
                        )
                    )
                raise RuntimeError(f"FFmpeg ghép video Outro thất bại: {c_err or 'lỗi không xác định'}")

    _emit(100.0, "Render hoàn tất!")
    return RenderVideoResult(
        output_path=output_video.resolve(),
        subtitle_segments_count=subtitle_count,
        encoder_used=encoder_used,
    )
