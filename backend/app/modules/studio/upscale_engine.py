from collections.abc import Callable
import io
from pathlib import Path
import shutil
import subprocess
import tempfile
import threading
import time
from typing import Any
import zipfile
import httpx

from app.core.config import get_settings


class RenderCancelledError(Exception):
    """Raised when a studio render/upscale job is cancelled by the user."""


def terminate_subprocess_safely(proc: subprocess.Popen[Any] | None) -> None:
    if proc is None:
        return
    try:
        if proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(timeout=2.0)
            except subprocess.TimeoutExpired:
                proc.kill()
                try:
                    proc.wait(timeout=2.0)
                except Exception:
                    pass
    except Exception:
        try:
            proc.kill()
        except Exception:
            pass

REALESRGAN_WIN_RELEASE_URL = (
    "https://github.com/xinntao/Real-ESRGAN/releases/download/v0.2.5.0/"
    "realesrgan-ncnn-vulkan-20220424-windows.zip"
)


def find_realesrgan_binary(configured_path: str | None = None) -> Path | None:
    if configured_path and configured_path.strip():
        p = Path(configured_path.strip())
        if p.is_file():
            return p.resolve()

    tools_dir = get_settings().resolved_studio_tools_dir / "realesrgan"
    for cand in (
        tools_dir / "realesrgan-ncnn-vulkan.exe",
        *tools_dir.glob("*/realesrgan-ncnn-vulkan.exe"),
    ):
        if cand.is_file():
            return cand.resolve()

    found = shutil.which("realesrgan-ncnn-vulkan")
    if found:
        return Path(found).resolve()
    return None


def install_realesrgan_windows() -> Path:
    """Download & unpack official portable realesrgan-ncnn-vulkan (GPU Vulkan) into backend/tools/realesrgan."""
    dest_dir = get_settings().resolved_studio_tools_dir / "realesrgan"
    dest_dir.mkdir(parents=True, exist_ok=True)

    existing = find_realesrgan_binary()
    if existing is not None:
        return existing

    try:
        with httpx.Client(timeout=180.0, follow_redirects=True) as client:
            resp = client.get(REALESRGAN_WIN_RELEASE_URL)
            resp.raise_for_status()
            archive_bytes = resp.content
    except httpx.HTTPError as exc:
        raise RuntimeError(f"Không thể tải Real-ESRGAN-ncnn-vulkan từ GitHub: {exc}") from exc

    with zipfile.ZipFile(io.BytesIO(archive_bytes)) as zf:
        zf.extractall(dest_dir)

    installed = find_realesrgan_binary()
    if installed is None:
        raise RuntimeError("Giải nén xong nhưng không tìm thấy file realesrgan-ncnn-vulkan.exe.")
    return installed


def build_hd_fast_ffmpeg_filters(strength_0_to_100: float = 55.0) -> list[str]:
    """Fast local HD sharpening filter chain (similar to CapCut PC HD Image Enhancement).

    Uses hqdn3d (light compression denoise) + AMD FidelityFX CAS + subtle unsharp.
    """
    s = max(0.0, min(100.0, float(strength_0_to_100))) / 100.0
    if s <= 0.01:
        return []
    cas_strength = round(0.18 + 0.62 * s, 3)
    unsharp_amount = round(0.25 + 0.55 * s, 3)
    return [
        "hqdn3d=1.2:1.2:4.5:4.5",
        f"cas=strength={cas_strength}",
        f"unsharp=5:5:{unsharp_amount}:5:5:0.0",
    ]


def upscale_video_realesrgan_vulkan(
    ffmpeg_path: str,
    src_video: Path,
    out_video: Path,
    *,
    fps: float,
    realesrgan_bin: Path,
    model_name: str = "realesr-animevideov3",
    scale: int = 2,
    use_nvenc: bool = True,
    on_progress: Callable[[float], None] | None = None,
    cancel_event: threading.Event | None = None,
    on_process_change: Callable[[subprocess.Popen[Any] | None], None] | None = None,
) -> Path:
    """Upscale video frames 2x locally on Vulkan GPU (e.g. GTX 1650) and remux with original audio."""
    if cancel_event is not None and cancel_event.is_set():
        raise RenderCancelledError("Tiến trình render đã bị hủy.")
    if not realesrgan_bin.is_file():
        raise RuntimeError(
            "Chưa cài gói AI Upscale (realesrgan-ncnn-vulkan.exe). "
            "Hãy bấm nút 'Cài AI Upscale GPU' trong bảng Làm nét."
        )

    def _run_cancellable_cmd(
        cmd: list[str],
        *,
        cwd: str | None = None,
        timeout_sec: float = 600.0,
    ) -> tuple[int, str, str]:
        if cancel_event is not None and cancel_event.is_set():
            raise RenderCancelledError("Tiến trình render đã bị hủy.")
        p = subprocess.Popen(
            cmd,
            cwd=cwd,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            encoding="utf-8",
            errors="ignore",
        )
        if on_process_change:
            on_process_change(p)
        started = time.monotonic()
        try:
            while p.poll() is None:
                if cancel_event is not None and cancel_event.is_set():
                    terminate_subprocess_safely(p)
                    raise RenderCancelledError("Tiến trình render đã bị hủy.")
                if time.monotonic() - started > timeout_sec:
                    terminate_subprocess_safely(p)
                    raise RuntimeError("Tiến trình phụ AI Upscale quá thời gian cho phép (timeout).")
                time.sleep(0.2)
            out_s, err_s = p.communicate(timeout=15)
            return p.returncode, out_s or "", err_s or ""
        finally:
            if on_process_change:
                on_process_change(None)

    out_video.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="anhtonton_esrgan_") as tmp_str:
        tmp_dir = Path(tmp_str)
        in_frames = tmp_dir / "in"
        out_frames = tmp_dir / "out"
        in_frames.mkdir()
        out_frames.mkdir()

        # 1. Extract frames
        ext_cmd = [
            ffmpeg_path,
            "-y",
            "-hide_banner",
            "-loglevel",
            "error",
            "-i",
            str(src_video),
            "-qscale:v",
            "2",
            str(in_frames / "frame_%06d.jpg"),
        ]
        r1_rc, _r1_out, r1_err = _run_cancellable_cmd(ext_cmd, timeout_sec=300.0)
        if r1_rc != 0:
            raise RuntimeError(f"Lỗi tách frame để AI Upscale: {r1_err.strip()}")

        total_frames = max(1, sum(1 for _ in in_frames.glob("frame_*.jpg")))
        if on_progress:
            on_progress(0.1)

        # 2. Run Real-ESRGAN-ncnn-vulkan on GPU with live frame progress polling
        if cancel_event is not None and cancel_event.is_set():
            raise RenderCancelledError("Tiến trình render đã bị hủy.")
        esr_cmd = [
            str(realesrgan_bin),
            "-i",
            str(in_frames),
            "-o",
            str(out_frames),
            "-n",
            model_name,
            "-s",
            str(scale),
            "-f",
            "jpg",
        ]
        proc = subprocess.Popen(
            esr_cmd,
            cwd=str(realesrgan_bin.parent),
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        )
        if on_process_change:
            on_process_change(proc)
        try:
            while proc.poll() is None:
                if cancel_event is not None and cancel_event.is_set():
                    terminate_subprocess_safely(proc)
                    raise RenderCancelledError("Tiến trình render đã bị hủy.")
                if on_progress:
                    done_frames = sum(1 for _ in out_frames.glob("frame_*.jpg"))
                    frac = 0.1 + 0.8 * min(1.0, done_frames / float(total_frames))
                    on_progress(frac)
                time.sleep(0.35)
            stdout_txt, stderr_txt = proc.communicate(timeout=30)
        finally:
            if on_process_change:
                on_process_change(None)
        if cancel_event is not None and cancel_event.is_set():
            raise RenderCancelledError("Tiến trình render đã bị hủy.")
        if proc.returncode != 0:
            raise RuntimeError(f"Real-ESRGAN Vulkan lỗi: {stderr_txt.strip() or stdout_txt.strip()}")
        if on_progress:
            on_progress(0.92)

        # 3. Re-assemble upscaled frames + original audio
        fps_str = f"{max(1.0, fps):.4f}"
        encoder_args = (
            ["-c:v", "h264_nvenc", "-preset", "p4", "-cq", "20"]
            if use_nvenc
            else ["-c:v", "libx264", "-preset", "fast", "-crf", "18"]
        )
        mux_cmd = [
            ffmpeg_path,
            "-y",
            "-hide_banner",
            "-loglevel",
            "error",
            "-framerate",
            fps_str,
            "-i",
            str(out_frames / "frame_%06d.jpg"),
            "-i",
            str(src_video),
            "-map",
            "0:v:0",
            "-map",
            "1:a?",
            *encoder_args,
            "-pix_fmt",
            "yuv420p",
            "-c:a",
            "copy",
            "-shortest",
            str(out_video),
        ]
        r3_rc, _r3_out, r3_err = _run_cancellable_cmd(mux_cmd, timeout_sec=600.0)
        if r3_rc != 0 and use_nvenc:
            # Fallback to libx264 if NVENC failed
            mux_cmd = [
                ffmpeg_path,
                "-y",
                "-hide_banner",
                "-loglevel",
                "error",
                "-framerate",
                fps_str,
                "-i",
                str(out_frames / "frame_%06d.jpg"),
                "-i",
                str(src_video),
                "-map",
                "0:v:0",
                "-map",
                "1:a?",
                "-c:v",
                "libx264",
                "-preset",
                "fast",
                "-crf",
                "18",
                "-pix_fmt",
                "yuv420p",
                "-c:a",
                "copy",
                "-shortest",
                str(out_video),
            ]
            r3_rc, _r3_out, r3_err = _run_cancellable_cmd(mux_cmd, timeout_sec=600.0)
        if r3_rc != 0 or not out_video.is_file():
            raise RuntimeError(f"Lỗi ghép video sau AI Upscale: {r3_err.strip()}")

    return out_video
