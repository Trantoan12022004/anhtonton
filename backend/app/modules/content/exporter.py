from dataclasses import dataclass, replace
from io import BytesIO
from pathlib import Path
import re
import shutil

from openpyxl import Workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter

URL_RE = re.compile(
    r"(?i)\b(?:https?://[^\s<>'\"()\[\]]+|www\.[a-z0-9.-]+\.[a-z]{2,}(?:/[^\s<>'\"()\[\]]*)?)"
)

STATUS_LABELS: dict[str, str] = {
    "ready": "Sẵn sàng",
    "queued": "Đang chờ đăng",
    "used": "Đã dùng",
    "archived": "Lưu trữ",
    "waiting_video": "Chưa có video",
    "completed": "Hoàn thành",
    "paused": "Tạm dừng",
    "failed": "Lỗi",
    "cancelled": "Đã hủy",
}

EXCEL_COLUMNS: list[tuple[str, int]] = [
    ("STT", 7),
    ("Tên file video", 28),
    ("Mã file (không đuôi)", 22),
    ("Tiêu đề / Tên truyện", 34),
    ("Caption (đã bỏ link cũ)", 48),
    ("Link Chương 1 (CMS)", 42),
    ("Caption đầy đủ (Caption + Link)", 52),
    ("Link truyện gốc", 36),
    ("Link Reels gốc", 36),
    ("Số chap", 10),
    ("Preset", 20),
    ("Dự án", 20),
    ("Trạng thái", 15),
    ("Đường dẫn file video", 46),
]


@dataclass
class ExportContentRow:
    index_number: int
    video_path: str | None
    video_filename: str
    video_stem: str
    title: str
    clean_caption: str
    first_chapter_url: str
    full_caption: str
    source_story_url: str
    source_reels_url: str
    total_chapters: int | None
    preset_name: str
    project_name: str
    status_label: str


@dataclass
class BundleExportResult:
    target_dir: str
    excel_path: str
    total_rows: int
    exported_videos_count: int
    skipped_no_video_count: int
    missing_files: list[str]
    message: str


def extract_clean_caption(caption: str | None, first_chapter_url: str | None = None) -> str:
    """Return caption text with URLs removed (especially first_chapter_url)."""
    if not caption:
        return ""
    raw = caption
    if first_chapter_url and first_chapter_url.strip():
        raw = raw.replace(first_chapter_url.strip(), "")
    cleaned_lines: list[str] = []
    for line in raw.splitlines():
        no_urls = URL_RE.sub("", line).strip()
        if not no_urls:
            if cleaned_lines and cleaned_lines[-1] != "":
                cleaned_lines.append("")
            continue
        if re.fullmatch(r"[\s:;\-–—|👉👇🔗➡️]+", no_urls):
            continue
        cleaned_lines.append(no_urls)
    while cleaned_lines and cleaned_lines[0] == "":
        cleaned_lines.pop(0)
    while cleaned_lines and cleaned_lines[-1] == "":
        cleaned_lines.pop()
    return "\n".join(cleaned_lines).strip()


def status_to_vietnamese_label(raw_status: str | None) -> str:
    return STATUS_LABELS.get((raw_status or "").strip().lower(), raw_status or "")


def _safe_excel_filename(raw_name: str | None, default_stem: str = "content_export") -> str:
    cleaned = re.sub(r'[<>:"/\\|?*\x00-\x1f]+', "_", (raw_name or "").strip()).strip(". ")
    if not cleaned:
        cleaned = default_stem
    if not cleaned.lower().endswith(".xlsx"):
        cleaned = f"{cleaned}.xlsx"
    return cleaned


def build_content_excel_workbook(
    rows: list[ExportContentRow],
    *,
    sheet_title: str = "Content Export",
) -> bytes:
    wb = Workbook()
    ws = wb.active
    assert ws is not None
    ws.title = sheet_title[:31]

    header_fill = PatternFill(start_color="1E1B4B", end_color="1E1B4B", fill_type="solid")
    header_font = Font(name="Calibri", size=11, bold=True, color="FFFFFF")
    body_font = Font(name="Calibri", size=10, color="111827")
    link_font = Font(name="Calibri", size=10, color="1D4ED8", underline="single")
    zebra_fill = PatternFill(start_color="F8FAFC", end_color="F8FAFC", fill_type="solid")
    thin_side = Side(style="thin", color="E2E8F0")
    border = Border(left=thin_side, right=thin_side, top=thin_side, bottom=thin_side)

    # Header row
    ws.append([col_name for col_name, _ in EXCEL_COLUMNS])
    ws.row_dimensions[1].height = 26
    for col_idx, (_, col_width) in enumerate(EXCEL_COLUMNS, start=1):
        cell = ws.cell(row=1, column=col_idx)
        cell.fill = header_fill
        cell.font = header_font
        cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
        cell.border = border
        ws.column_dimensions[get_column_letter(col_idx)].width = col_width

    # Data rows
    url_cols = {6, 8, 9}
    wrap_cols = {4, 5, 7, 14}
    center_cols = {1, 10, 13}

    for r_offset, row in enumerate(rows, start=2):
        values = [
            row.index_number,
            row.video_filename,
            row.video_stem,
            row.title,
            row.clean_caption,
            row.first_chapter_url,
            row.full_caption,
            row.source_story_url,
            row.source_reels_url,
            row.total_chapters if row.total_chapters is not None else "",
            row.preset_name,
            row.project_name,
            row.status_label,
            row.video_path or "",
        ]
        ws.append(values)
        is_even = r_offset % 2 == 1
        for col_idx, val in enumerate(values, start=1):
            cell = ws.cell(row=r_offset, column=col_idx)
            cell.border = border
            if is_even:
                cell.fill = zebra_fill

            if col_idx in url_cols and isinstance(val, str) and val.startswith(("http://", "https://")):
                cell.hyperlink = val
                cell.font = link_font
                cell.alignment = Alignment(horizontal="left", vertical="top", wrap_text=False)
            else:
                cell.font = body_font
                horiz = "center" if col_idx in center_cols else "left"
                cell.alignment = Alignment(
                    horizontal=horiz,
                    vertical="top",
                    wrap_text=(col_idx in wrap_cols),
                )

        # Estimate comfortable row height for multiline captions
        max_lines = max(
            1,
            len((row.full_caption or "").splitlines()),
            len((row.clean_caption or "").splitlines()),
        )
        ws.row_dimensions[r_offset].height = min(140, max(22, max_lines * 15 + 6))

    ws.freeze_panes = "A2"
    if rows:
        ws.auto_filter.ref = f"A1:{get_column_letter(len(EXCEL_COLUMNS))}{len(rows) + 1}"

    buf = BytesIO()
    wb.save(buf)
    return buf.getvalue()


def write_content_excel_to_path(
    rows: list[ExportContentRow],
    output_path: Path,
    *,
    sheet_title: str = "Content Export",
) -> Path:
    output_path.parent.mkdir(parents=True, exist_ok=True)
    data = build_content_excel_workbook(rows, sheet_title=sheet_title)
    output_path.write_bytes(data)
    return output_path.resolve()


def _unique_dest_file(target_dir: Path, filename: str, used_names: set[str]) -> Path:
    base = Path(filename)
    stem = base.stem or "video"
    ext = base.suffix or ".mp4"
    cand_name = f"{stem}{ext}"
    idx = 2
    while cand_name.lower() in used_names or (target_dir / cand_name).exists():
        cand_name = f"{stem}_{idx}{ext}"
        idx += 1
    used_names.add(cand_name.lower())
    return (target_dir / cand_name).resolve()


def export_content_bundle_to_directory(
    rows: list[ExportContentRow],
    target_dir: Path,
    *,
    prefix_sequence: bool = True,
    excel_filename: str | None = None,
    sheet_title: str = "Content Export",
) -> BundleExportResult:
    resolved_dir = target_dir.resolve()
    resolved_dir.mkdir(parents=True, exist_ok=True)

    used_names: set[str] = set()
    exported_rows: list[ExportContentRow] = []
    exported_videos = 0
    skipped_no_video = 0
    missing_files: list[str] = []

    pad_width = max(3, len(str(max(1, len(rows)))))

    for seq_idx, row in enumerate(rows, start=1):
        raw_vp = (row.video_path or "").strip()
        if not raw_vp:
            skipped_no_video += 1
            exported_rows.append(
                replace(
                    row,
                    index_number=seq_idx,
                    video_path="",
                    video_filename="",
                    video_stem="",
                )
            )
            continue

        src_path = Path(raw_vp)
        if not src_path.is_file():
            missing_files.append(raw_vp)
            exported_rows.append(
                replace(
                    row,
                    index_number=seq_idx,
                )
            )
            continue

        desired_name = (
            f"{seq_idx:0{pad_width}d}_{src_path.name}" if prefix_sequence else src_path.name
        )
        # If target_dir is the same folder as src_path and filename already matches, don't overwrite itself
        cand_same = (resolved_dir / desired_name).resolve()
        if cand_same == src_path.resolve():
            dest_path = cand_same
            used_names.add(dest_path.name.lower())
        else:
            dest_path = _unique_dest_file(resolved_dir, desired_name, used_names)
            shutil.copy2(src_path, dest_path)

        exported_videos += 1
        exported_rows.append(
            replace(
                row,
                index_number=seq_idx,
                video_path=str(dest_path),
                video_filename=dest_path.name,
                video_stem=dest_path.stem,
            )
        )

    safe_xlsx = _safe_excel_filename(excel_filename, default_stem="content_export")
    excel_path = write_content_excel_to_path(
        exported_rows,
        resolved_dir / safe_xlsx,
        sheet_title=sheet_title,
    )

    msg = f"Đã xuất trọn gói {exported_videos} video + file Excel '{excel_path.name}' vào thư mục đích."
    if skipped_no_video:
        msg += f" ({skipped_no_video} dòng chưa có video vẫn được ghi vào Excel.)"
    if missing_files:
        msg += f" ({len(missing_files)} file video gốc không tìm thấy trên ổ cứng.)"

    return BundleExportResult(
        target_dir=str(resolved_dir),
        excel_path=str(excel_path),
        total_rows=len(exported_rows),
        exported_videos_count=exported_videos,
        skipped_no_video_count=skipped_no_video,
        missing_files=missing_files,
        message=msg,
    )
