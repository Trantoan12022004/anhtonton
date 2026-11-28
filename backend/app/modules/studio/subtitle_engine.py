from collections.abc import Callable
from dataclasses import dataclass
from functools import lru_cache
import importlib.util
from pathlib import Path
from typing import Any

from app.modules.studio.schemas import SubtitleConfigSchema


@dataclass
class WordTiming:
    word: str
    start: float
    end: float


def is_faster_whisper_available() -> bool:
    return importlib.util.find_spec("faster_whisper") is not None


@lru_cache(maxsize=2)
def _load_whisper_model(model_size: str):
    from faster_whisper import WhisperModel  # type: ignore[import-untyped]

    # CPU int8 on Ryzen 5 5500U (12 threads) is rock-solid on Windows without extra cuDNN DLL setup
    return WhisperModel(model_size, device="cpu", compute_type="int8")


def _hex_to_ass_bgr(hex_color: str, alpha_0_to_1: float = 1.0) -> str:
    """Convert '#RRGGBB' + opacity (0..1, 1=opaque) to ASS '&HAABBGGRR' (00=opaque, FF=transparent)."""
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
    ass_alpha = max(0, min(255, int(round((1.0 - max(0.0, min(1.0, alpha_0_to_1))) * 255))))
    return f"&H{ass_alpha:02X}{b:02X}{g:02X}{r:02X}"


def _format_ass_time(seconds: float) -> str:
    sec = max(0.0, float(seconds))
    hours = int(sec // 3600)
    minutes = int((sec % 3600) // 60)
    rem = int(sec % 60)
    cs = int(round((sec - int(sec)) * 100))
    if cs >= 100:
        cs = 99
    return f"{hours}:{minutes:02d}:{rem:02d}.{cs:02d}"


def _escape_ass_text(text: str) -> str:
    return (
        text.replace("\\", r"\\")
        .replace("{", r"\{")
        .replace("}", r"\}")
        .replace("\n", " ")
        .strip()
    )


def group_words_into_lines(
    words: list[WordTiming],
    *,
    max_words_per_line: int = 4,
    max_gap_seconds: float = 0.75,
) -> list[list[WordTiming]]:
    """Group word timings into punchy CapCut-style short subtitle chunks."""
    if not words:
        return []
    groups: list[list[WordTiming]] = []
    cur: list[WordTiming] = []

    for w in words:
        text = w.word.strip()
        if not text:
            continue
        if cur:
            gap = w.start - cur[-1].end
            prev_ends_sentence = cur[-1].word.strip().endswith((".", "!", "?"))
            if len(cur) >= max_words_per_line or gap >= max_gap_seconds or prev_ends_sentence:
                groups.append(cur)
                cur = []
        cur.append(WordTiming(word=text, start=w.start, end=max(w.end, w.start + 0.06)))

    if cur:
        groups.append(cur)
    return groups


def build_ass_content(
    word_groups: list[list[WordTiming]],
    *,
    config: SubtitleConfigSchema,
    play_res: tuple[int, int] = (1080, 1920),
) -> str:
    """Generate an Advanced SubStation Alpha (.ass) subtitle file positioned precisely at pos_y_percent."""
    play_w, play_h = play_res
    pos_x = int(round(play_w / 2.0))
    pos_y = int(round(play_h * (config.pos_y_percent / 100.0)))

    primary_col = _hex_to_ass_bgr(config.text_color, 1.0)
    highlight_col = _hex_to_ass_bgr(config.highlight_color, 1.0)
    outline_col = _hex_to_ass_bgr(config.outline_color, 1.0)
    back_col = _hex_to_ass_bgr(config.bg_color, config.bg_opacity)
    border_style = 3 if config.bg_opacity >= 0.08 else 1
    outline_w = max(1, config.outline_width) if border_style == 1 else max(6, config.outline_width + 4)

    header = (
        "[Script Info]\n"
        "Title: Anhtonton Studio Auto Subtitles\n"
        "ScriptType: v4.00+\n"
        "WrapStyle: 0\n"
        "ScaledBorderAndShadow: yes\n"
        f"PlayResX: {play_w}\n"
        f"PlayResY: {play_h}\n"
        "\n"
        "[V4+ Styles]\n"
        "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, "
        "Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, "
        "Shadow, Alignment, MarginL, MarginR, MarginV, Encoding\n"
        f"Style: Default,{config.font_name},{config.font_size},{primary_col},{highlight_col},"
        f"{outline_col},{back_col},-1,0,0,0,100,100,0,0,{border_style},{outline_w},0,5,40,40,40,1\n"
        "\n"
        "[Events]\n"
        "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text\n"
    )

    events: list[str] = []
    pos_tag = f"{{\\an5\\pos({pos_x},{pos_y})}}"

    for grp in word_groups:
        if not grp:
            continue
        if config.highlight_active_word and len(grp) >= 2:
            # Emit one clean dialogue slice per active word so the spoken word pops in highlight_color
            for idx, active_w in enumerate(grp):
                w_start = active_w.start
                w_end = grp[idx + 1].start if idx + 1 < len(grp) else active_w.end
                if w_end <= w_start:
                    w_end = w_start + 0.08
                tokens: list[str] = []
                for j, tok in enumerate(grp):
                    safe = _escape_ass_text(tok.word)
                    if j == idx:
                        tokens.append(f"{{\\c{highlight_col}}}{safe}{{\\c{primary_col}}}")
                    else:
                        tokens.append(safe)
                line_text = f"{pos_tag}" + " ".join(tokens)
                events.append(
                    f"Dialogue: 0,{_format_ass_time(w_start)},{_format_ass_time(w_end)},Default,,0,0,0,,{line_text}"
                )
        else:
            start_s = grp[0].start
            end_s = grp[-1].end
            line_text = f"{pos_tag}" + " ".join(_escape_ass_text(w.word) for w in grp)
            events.append(
                f"Dialogue: 0,{_format_ass_time(start_s)},{_format_ass_time(end_s)},Default,,0,0,0,,{line_text}"
            )

    return header + "\n".join(events) + "\n"


def transcribe_video_to_words(
    video_path: Path,
    *,
    model_size: str = "small.en",
    language: str = "en",
    speed: float = 1.0,
    on_progress: Callable[[float], None] | None = None,
) -> list[WordTiming]:
    """Run offline faster-whisper with Silero VAD to detect speech regions and word timestamps."""
    if not is_faster_whisper_available():
        raise RuntimeError(
            "Chưa cài thư viện faster-whisper trong backend/.venv. Hãy chạy: pip install faster-whisper"
        )

    model = _load_whisper_model(model_size)
    segments, info = model.transcribe(
        str(video_path),
        language=language,
        word_timestamps=True,
        vad_filter=True,
        vad_parameters={"min_silence_duration_ms": 350},
        beam_size=3,
    )

    total_dur = float(getattr(info, "duration", 0.0) or 0.0)
    spd = max(0.25, float(speed or 1.0))
    words: list[WordTiming] = []
    for seg in segments:
        if on_progress and total_dur > 0.1:
            on_progress(min(1.0, max(0.0, float(seg.end) / total_dur)))
        if seg.words:
            for w in seg.words:
                txt = (w.word or "").strip()
                if not txt:
                    continue
                words.append(
                    WordTiming(
                        word=txt,
                        start=float(w.start) / spd,
                        end=float(w.end) / spd,
                    )
                )
        elif seg.text and seg.text.strip():
            # Fallback if word timestamps absent on a short segment
            words.append(
                WordTiming(
                    word=seg.text.strip(),
                    start=float(seg.start) / spd,
                    end=float(seg.end) / spd,
                )
            )
    if on_progress:
        on_progress(1.0)
    return words


def generate_ass_subtitles_for_video(
    video_path: Path,
    out_ass_path: Path,
    *,
    config: SubtitleConfigSchema,
    model_size: str = "small.en",
    speed: float = 1.0,
    play_res: tuple[int, int] = (1080, 1920),
    precomputed_words: list[WordTiming] | None = None,
    on_progress: Callable[[float], None] | None = None,
) -> int:
    """Transcribe speech (or use precomputed_words) and write an .ass file. Returns number of subtitle lines."""
    words = (
        precomputed_words
        if precomputed_words is not None
        else transcribe_video_to_words(
            video_path, model_size=model_size, speed=speed, on_progress=on_progress
        )
    )
    groups = group_words_into_lines(words, max_words_per_line=config.max_words_per_line)
    if not groups:
        return 0
    ass_text = build_ass_content(groups, config=config, play_res=play_res)
    out_ass_path.parent.mkdir(parents=True, exist_ok=True)
    out_ass_path.write_text(ass_text, encoding="utf-8-sig")
    return len(groups)
