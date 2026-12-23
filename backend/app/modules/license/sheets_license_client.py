import hashlib
import hmac
from typing import Any
import httpx


class LicenseSheetError(Exception):
    pass


def compute_license_hmac(
    secret: str,
    machine_id: str,
    status: str,
    plan_code: str | None,
    activated_at: str | None,
    expires_at: str | None,
    revoked_at: str | None,
    server_time: str | None,
) -> str:
    if not secret:
        return ""
    canonical = "|".join(
        [
            str(machine_id or "").strip(),
            str(status or "").strip(),
            str(plan_code or "").strip(),
            str(activated_at or "").strip(),
            str(expires_at or "").strip(),
            str(revoked_at or "").strip(),
            str(server_time or "").strip(),
        ]
    )
    return hmac.new(
        secret.encode("utf-8"),
        canonical.encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()


def compute_license_hmac_v2(
    secret: str,
    machine_id: str,
    status: str,
    plan_code: str | None,
    tier: str | None,
    entitlements_canonical: str | None,
    activated_at: str | None,
    expires_at: str | None,
    revoked_at: str | None,
    server_time: str | None,
) -> str:
    if not secret:
        return ""
    canonical = "|".join(
        [
            str(machine_id or "").strip(),
            str(status or "").strip(),
            str(plan_code or "").strip(),
            str(tier or "").strip(),
            str(entitlements_canonical or "").strip(),
            str(activated_at or "").strip(),
            str(expires_at or "").strip(),
            str(revoked_at or "").strip(),
            str(server_time or "").strip(),
        ]
    )
    return hmac.new(
        secret.encode("utf-8"),
        canonical.encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()


def verify_license_hmac(
    secret: str,
    signature: str | None,
    machine_id: str,
    status: str,
    plan_code: str | None,
    activated_at: str | None,
    expires_at: str | None,
    revoked_at: str | None,
    server_time: str | None,
    *,
    tier: str | None = None,
    entitlements_canonical: str | None = None,
    sig_version: int = 1,
) -> bool:
    if not secret:
        return True
    if not signature:
        return False
    if sig_version >= 2:
        expected = compute_license_hmac_v2(
            secret=secret,
            machine_id=machine_id,
            status=status,
            plan_code=plan_code,
            tier=tier,
            entitlements_canonical=entitlements_canonical,
            activated_at=activated_at,
            expires_at=expires_at,
            revoked_at=revoked_at,
            server_time=server_time,
        )
    else:
        expected = compute_license_hmac(
            secret=secret,
            machine_id=machine_id,
            status=status,
            plan_code=plan_code,
            activated_at=activated_at,
            expires_at=expires_at,
            revoked_at=revoked_at,
            server_time=server_time,
        )
    return hmac.compare_digest(expected, str(signature).strip().lower())


def compute_usage_report_hmac(
    secret: str,
    machine_id: str,
    date_vn: str,
    auto_reels_links: int,
    auto_reels_jobs: int,
    stories_scraped: int,
    videos_rendered: int,
) -> str:
    if not secret:
        return ""
    canonical = "|".join(
        [
            str(machine_id or "").strip().upper(),
            str(date_vn or "").strip(),
            str(max(0, int(auto_reels_links))),
            str(max(0, int(auto_reels_jobs))),
            str(max(0, int(stories_scraped))),
            str(max(0, int(videos_rendered))),
        ]
    )
    return hmac.new(
        secret.encode("utf-8"),
        canonical.encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()


def compute_autoreels_log_hmac(
    secret: str,
    machine_id: str,
    job_id: str,
    pipeline_mode: str,
    reels_urls: list[str],
) -> str:
    if not secret:
        return ""
    first_url = str(reels_urls[0]).strip() if reels_urls else ""
    canonical = "|".join(
        [
            str(machine_id or "").strip().upper(),
            str(job_id or "").strip(),
            str(pipeline_mode or "").strip(),
            str(len(reels_urls)),
            first_url,
        ]
    )
    return hmac.new(
        secret.encode("utf-8"),
        canonical.encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()


def compute_posting_config_hmac(
    secret: str,
    machine_id: str,
    cms_provider: str,
    api_base_url: str,
    website_domain: str,
    config_hash: str,
    event_source: str,
) -> str:
    if not secret:
        return ""
    canonical = "|".join(
        [
            str(machine_id or "").strip().upper(),
            str(cms_provider or "").strip(),
            str(api_base_url or "").strip(),
            str(website_domain or "").strip(),
            str(config_hash or "").strip(),
            str(event_source or "").strip(),
        ]
    )
    return hmac.new(
        secret.encode("utf-8"),
        canonical.encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()


class LicenseSheetClient:
    """Async HTTP client communicating with Google Apps Script backing the License system."""

    async def fetch_plans(self, sheet_url: str) -> list[dict[str, Any]]:
        try:
            async with httpx.AsyncClient(timeout=15.0, follow_redirects=True) as client:
                resp = await client.get(sheet_url, params={"action": "plans"})
        except httpx.HTTPError as exc:
            raise LicenseSheetError(f"Không kết nối được tới máy chủ bản quyền: {exc}") from exc

        if resp.is_error:
            raise LicenseSheetError(f"Máy chủ bản quyền trả lỗi HTTP {resp.status_code}")

        try:
            data = resp.json()
        except ValueError as exc:
            raise LicenseSheetError(
                "Phản hồi từ Google Apps Script không phải JSON hợp lệ (kiểm tra quyền Web App 'Anyone')."
            ) from exc

        if not isinstance(data, dict) or data.get("ok") is not True:
            err = data.get("error") if isinstance(data, dict) else "Phản hồi không hợp lệ."
            raise LicenseSheetError(str(err or "Lỗi tải danh sách gói bản quyền."))

        raw_plans = data.get("plans") or []
        return [p for p in raw_plans if isinstance(p, dict) and p.get("plan_code")]

    async def fetch_status(
        self,
        sheet_url: str,
        machine_id: str,
        app_edition: str,
        app_version: str,
    ) -> dict[str, Any]:
        params = {
            "action": "status",
            "machine_id": machine_id,
            "app_edition": app_edition,
            "app_version": app_version,
        }
        try:
            async with httpx.AsyncClient(timeout=15.0, follow_redirects=True) as client:
                resp = await client.get(sheet_url, params=params)
        except httpx.HTTPError as exc:
            raise LicenseSheetError(f"Không kết nối được tới máy chủ bản quyền: {exc}") from exc

        if resp.is_error:
            raise LicenseSheetError(f"Máy chủ bản quyền trả lỗi HTTP {resp.status_code}")

        try:
            data = resp.json()
        except ValueError as exc:
            raise LicenseSheetError(
                "Phản hồi từ Google Apps Script không phải JSON hợp lệ."
            ) from exc

        if not isinstance(data, dict) or data.get("ok") is not True:
            err = data.get("error") if isinstance(data, dict) else "Phản hồi không hợp lệ."
            raise LicenseSheetError(str(err or "Lỗi kiểm tra trạng thái bản quyền."))

        return data

    async def submit_request(
        self,
        sheet_url: str,
        payload: dict[str, Any],
    ) -> dict[str, Any]:
        body = {"action": "request", **payload}
        try:
            async with httpx.AsyncClient(timeout=20.0, follow_redirects=True) as client:
                resp = await client.post(sheet_url, json=body)
        except httpx.HTTPError as exc:
            raise LicenseSheetError(f"Không gửi được yêu cầu bản quyền: {exc}") from exc

        if resp.is_error:
            raise LicenseSheetError(f"Máy chủ bản quyền trả lỗi HTTP {resp.status_code}")

        try:
            data = resp.json()
        except ValueError as exc:
            raise LicenseSheetError(
                "Phản hồi từ Google Apps Script không phải JSON hợp lệ."
            ) from exc

        if not isinstance(data, dict) or data.get("ok") is not True:
            err = data.get("error") if isinstance(data, dict) else "Gửi yêu cầu thất bại."
            raise LicenseSheetError(str(err or "Gửi yêu cầu kích hoạt thất bại."))

        return data

    async def log_autoreels_usage(
        self,
        sheet_url: str,
        payload: dict[str, Any],
    ) -> dict[str, Any]:
        body = {"action": "log_autoreels", **payload}
        try:
            async with httpx.AsyncClient(timeout=10.0, follow_redirects=True) as client:
                resp = await client.post(sheet_url, json=body)
        except httpx.HTTPError as exc:
            raise LicenseSheetError(f"Không gửi được log AutoReels tới Google Sheets: {exc}") from exc

        if resp.is_error:
            raise LicenseSheetError(f"Google Sheets trả lỗi HTTP {resp.status_code}")

        try:
            data = resp.json()
        except ValueError as exc:
            raise LicenseSheetError(
                "Phản hồi từ Google Apps Script không phải JSON hợp lệ."
            ) from exc

        if not isinstance(data, dict) or data.get("ok") is not True:
            err = data.get("error") if isinstance(data, dict) else "Ghi log AutoReels thất bại."
            raise LicenseSheetError(str(err or "Ghi log AutoReels thất bại."))

        return data

    async def report_usage(
        self,
        sheet_url: str,
        payload: dict[str, Any],
    ) -> dict[str, Any]:
        body = {"action": "report_usage", **payload}
        try:
            async with httpx.AsyncClient(timeout=10.0, follow_redirects=True) as client:
                resp = await client.post(sheet_url, json=body)
        except httpx.HTTPError as exc:
            raise LicenseSheetError(f"Không gửi được thống kê sử dụng tới Google Sheets: {exc}") from exc

        if resp.is_error:
            raise LicenseSheetError(f"Google Sheets trả lỗi HTTP {resp.status_code}")

        try:
            data = resp.json()
        except ValueError as exc:
            raise LicenseSheetError(
                "Phản hồi từ Google Apps Script không phải JSON hợp lệ."
            ) from exc

        if not isinstance(data, dict) or data.get("ok") is not True:
            err = data.get("error") if isinstance(data, dict) else "Báo cáo lưu lượng thất bại."
            raise LicenseSheetError(str(err or "Báo cáo lưu lượng thất bại."))

        return data

    async def sync_posting_config(
        self,
        sheet_url: str,
        payload: dict[str, Any],
    ) -> dict[str, Any]:
        body = {"action": "sync_posting_config", **payload}
        try:
            async with httpx.AsyncClient(timeout=12.0, follow_redirects=True) as client:
                resp = await client.post(sheet_url, json=body)
        except httpx.HTTPError as exc:
            raise LicenseSheetError(
                f"Không đồng bộ được cấu hình đăng bài tới Google Sheets: {exc}"
            ) from exc

        if resp.is_error:
            raise LicenseSheetError(f"Google Sheets trả lỗi HTTP {resp.status_code}")

        try:
            data = resp.json()
        except ValueError as exc:
            raise LicenseSheetError(
                "Phản hồi từ Google Apps Script không phải JSON hợp lệ."
            ) from exc

        if not isinstance(data, dict) or data.get("ok") is not True:
            err = (
                data.get("error")
                if isinstance(data, dict)
                else "Đồng bộ cấu hình đăng bài thất bại."
            )
            raise LicenseSheetError(str(err or "Đồng bộ cấu hình đăng bài thất bại."))

        return data


def get_license_sheet_client() -> LicenseSheetClient:
    return LicenseSheetClient()
