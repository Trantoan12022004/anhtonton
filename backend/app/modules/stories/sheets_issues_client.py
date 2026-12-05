from typing import Any
import httpx


class IssueSheetError(Exception):
    pass


def normalize_sheet_status(raw: Any) -> tuple[str, str, bool]:
    """Map Google Sheets status value into canonical (status, status_label, is_fixed)."""
    text = str(raw or "").strip().lower()
    if text in ("đã cập nhật", "da cap nhat", "fixed", "done", "true", "1", "yes"):
        return "fixed", "Đã cập nhật", True
    if text in ("đang xử lý", "dang xu ly", "in_progress", "processing", "wip"):
        return "in_progress", "Đang xử lý", False
    return "unfixed", "Chưa cập nhật", False


def _to_optional_int(val: Any) -> int | None:
    if val is None or val == "":
        return None
    try:
        return int(val)
    except (TypeError, ValueError):
        return None


def _to_optional_str(val: Any) -> str | None:
    if val is None:
        return None
    cleaned = str(val).strip()
    return cleaned or None


def normalize_sheet_item(raw: dict[str, Any]) -> dict[str, Any]:
    st_code, st_label, is_fixed = normalize_sheet_status(
        raw.get("status") if raw.get("status") not in (None, "") else raw.get("is_fixed")
    )
    issue_type = str(raw.get("issue_type") or "missing_chapters").strip()
    if issue_type not in ("scrape_error", "cms_publish_error", "missing_chapters"):
        issue_type = "scrape_error"
    source_mode = str(raw.get("source_mode") or "manual").strip()
    if source_mode not in ("manual", "auto"):
        source_mode = "manual"

    last_seen = _to_optional_str(raw.get("last_seen_at")) or _to_optional_str(raw.get("first_seen_at"))
    first_seen = _to_optional_str(raw.get("first_seen_at")) or last_seen

    return {
        "id": str(raw.get("id") or ""),
        "domain": str(raw.get("domain") or "").strip().lower(),
        "cms_target_domain": _to_optional_str(raw.get("cms_target_domain")),
        "sample_url": str(raw.get("sample_url") or raw.get("url") or "").strip(),
        "issue_type": issue_type,
        "source_mode": source_mode,
        "story_id": _to_optional_int(raw.get("story_id")),
        "auto_item_id": _to_optional_int(raw.get("auto_item_id")),
        "story_title": _to_optional_str(raw.get("story_title")),
        "parser_used": _to_optional_str(raw.get("parser_used")),
        "scraped_chapters": _to_optional_int(raw.get("scraped_chapters")),
        "expected_chapters": _to_optional_int(raw.get("expected_chapters")),
        "error_message": _to_optional_str(raw.get("error_message")),
        "user_note": _to_optional_str(raw.get("user_note")),
        "occurrence_count": max(1, _to_optional_int(raw.get("occurrence_count")) or 1),
        "status": st_code,
        "status_label": st_label,
        "is_fixed": is_fixed,
        "fixed_at": _to_optional_str(raw.get("fixed_at")),
        "fix_note": _to_optional_str(raw.get("fix_note")),
        "first_seen_at": first_seen,
        "last_seen_at": last_seen,
        "created_at": first_seen,
        "updated_at": last_seen,
    }


class IssueSheetClient:
    """Async HTTP client talking to Google Apps Script Web App backing the Báo lỗi tab."""

    async def list_issues(self, sheet_url: str, secret: str | None = None) -> list[dict[str, Any]]:
        params = {"secret": secret} if secret else None
        try:
            async with httpx.AsyncClient(timeout=20.0, follow_redirects=True) as client:
                resp = await client.get(sheet_url, params=params)
        except httpx.HTTPError as exc:
            raise IssueSheetError(f"Không kết nối được tới Google Sheets: {exc}") from exc

        if resp.is_error:
            raise IssueSheetError(
                f"Google Sheets trả lỗi HTTP {resp.status_code}: {resp.text[:200]}"
            )
        try:
            data = resp.json()
        except ValueError as exc:
            raise IssueSheetError(
                "Phản hồi từ Google Apps Script không phải JSON hợp lệ (kiểm tra quyền Web App 'Anyone')."
            ) from exc

        if not isinstance(data, dict) or data.get("ok") is False:
            err = data.get("error") if isinstance(data, dict) else "Phản hồi không hợp lệ."
            raise IssueSheetError(str(err or "Lỗi đọc Google Sheets."))

        raw_items = data.get("items") or []
        return [
            normalize_sheet_item(it)
            for it in raw_items
            if isinstance(it, dict) and (it.get("domain") or it.get("sample_url") or it.get("cms_target_domain"))
        ]

    async def submit_issue(
        self,
        sheet_url: str,
        payload: dict[str, Any],
        secret: str | None = None,
    ) -> dict[str, Any]:
        body = {
            "action": "report",
            "secret": secret or "",
            **payload,
        }
        try:
            async with httpx.AsyncClient(timeout=20.0, follow_redirects=True) as client:
                resp = await client.post(sheet_url, json=body)
        except httpx.HTTPError as exc:
            raise IssueSheetError(f"Không gửi được báo cáo tới Google Sheets: {exc}") from exc

        if resp.is_error:
            raise IssueSheetError(
                f"Google Sheets trả lỗi HTTP {resp.status_code}: {resp.text[:200]}"
            )
        try:
            data = resp.json()
        except ValueError as exc:
            raise IssueSheetError(
                "Phản hồi từ Google Apps Script không phải JSON hợp lệ (kiểm tra lại Web App URL)."
            ) from exc

        if not isinstance(data, dict) or data.get("ok") is not True:
            err = data.get("error") if isinstance(data, dict) else "Gửi báo cáo thất bại."
            raise IssueSheetError(str(err or "Gửi báo cáo lên Google Sheets thất bại."))

        item_raw = data.get("item")
        if isinstance(item_raw, dict):
            return normalize_sheet_item(item_raw)
        return normalize_sheet_item(payload)


def get_issue_sheet_client() -> IssueSheetClient:
    return IssueSheetClient()
