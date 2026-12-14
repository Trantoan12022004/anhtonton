import asyncio
from dataclasses import dataclass
import hashlib
import hmac
import json
import random
from typing import Any
from urllib.parse import urlencode
import httpx

from app.core.config import get_settings
from app.core.meta_rate_guard import (
    WRITE_USAGE_COOLDOWN_THRESHOLD_PCT,
    UsageSnapshot,
    ensure_token_ready,
    inspect_response_usage,
    is_sync_abort_error,
    parse_usage_headers,
    record_meta_error,
)
from app.core.proxy import (
    ProxyConfigurationError,
    build_meta_httpx_kwargs,
    format_meta_proxy_network_error,
)
from app.modules.facebook.graph_client import MetaGraphError


@dataclass
class MetaBmSystemUserItem:
    fb_system_user_id: str
    name: str
    role: str = "EMPLOYEE"
    created_time: str | None = None


@dataclass
class MetaBmBusinessUserItem:
    fb_user_id: str
    name: str
    role: str = "EMPLOYEE"
    email: str | None = None


@dataclass
class MetaBmPageItem:
    fb_page_id: str
    name: str
    ownership_type: str = "owned"
    category: str | None = None
    avatar_url: str | None = None
    followers_count: int = 0
    fan_count: int = 0


@dataclass
class MetaBmAppItem:
    fb_app_id: str
    name: str
    ownership_type: str = "owned"
    link: str | None = None
    icon_url: str | None = None


@dataclass
class MetaBatchAssignItemResult:
    fb_page_id: str
    system_user_id: str
    success: bool
    error_code: int | None = None
    error_subcode: int | None = None
    error_message: str | None = None
    is_abort_error: bool = False
    usage_snapshot: UsageSnapshot = UsageSnapshot()


def compute_appsecret_proof(access_token: str, app_secret: str) -> str:
    """Compute official Meta Graph API appsecret_proof = HMAC-SHA256(access_token, app_secret)."""
    return hmac.new(
        app_secret.strip().encode("utf-8"),
        access_token.strip().encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()


class MetaBmClient:
    """Official Meta Business Manager Graph API client (Human Admin & System User support, Batch assign, Employee SU provisioning)."""

    def __init__(self, api_version: str | None = None, timeout: float | None = None) -> None:
        settings = get_settings()
        self.api_version = api_version or settings.meta_graph_api_version
        self.timeout = timeout or settings.meta_graph_timeout_seconds
        self.base_url = f"https://graph.facebook.com/{self.api_version}"

    def _headers(self, token: str) -> dict[str, str]:
        return {"Authorization": f"Bearer {token.strip()}"}

    def _raise_for_meta_error(self, response: httpx.Response) -> dict[str, Any]:
        try:
            payload = response.json()
        except ValueError as exc:
            if response.is_error:
                raise MetaGraphError(
                    message=f"HTTP {response.status_code}: {response.text[:300]}",
                    status_code=response.status_code,
                ) from exc
            raise MetaGraphError(message="Meta Graph API trả về dữ liệu không phải JSON.") from exc

        if isinstance(payload, dict) and "error" in payload:
            err = payload["error"]
            if isinstance(err, dict):
                raise MetaGraphError(
                    message=str(err.get("message") or "Meta Graph API error"),
                    code=err.get("code"),
                    subcode=err.get("error_subcode"),
                    error_type=err.get("type"),
                    status_code=response.status_code,
                )
            raise MetaGraphError(message=str(err), status_code=response.status_code)

        if response.is_error:
            raise MetaGraphError(
                message=f"HTTP {response.status_code}: {response.text[:300]}",
                status_code=response.status_code,
            )

        return payload if isinstance(payload, dict) else {"data": payload}

    async def _request(
        self,
        method: str,
        url: str,
        token: str,
        *,
        params: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        ensure_token_ready(token)
        try:
            proxy_kwargs, _proxy_gen, proxy_label = build_meta_httpx_kwargs()
        except ProxyConfigurationError as exc:
            raise MetaGraphError(str(exc)) from exc
        try:
            async with httpx.AsyncClient(timeout=self.timeout, **proxy_kwargs) as client:
                response = await client.request(
                    method,
                    url,
                    headers=self._headers(token),
                    params=params,
                )
        except (httpx.TimeoutException, httpx.HTTPError) as exc:
            raise MetaGraphError(
                format_meta_proxy_network_error(exc, proxy_label, "gọi Meta Business API")
            ) from exc

        try:
            data = self._raise_for_meta_error(response)
        except MetaGraphError as exc:
            record_meta_error(token, exc)
            raise

        inspect_response_usage(token, response.headers, raise_on_cooldown=True)
        return data

    async def _paginate(
        self,
        url: str,
        token: str,
        *,
        params: dict[str, Any] | None = None,
    ) -> list[dict[str, Any]]:
        rows: list[dict[str, Any]] = []
        next_url: str | None = url
        cur_params = dict(params) if params else None
        seen: set[str] = set()
        page_idx = 0
        while next_url and next_url not in seen:
            if page_idx > 0:
                await asyncio.sleep(random.uniform(0.35, 0.75))
            seen.add(next_url)
            payload = await self._request("GET", next_url, token, params=cur_params)
            cur_params = None
            page_idx += 1
            for item in payload.get("data", []):
                if isinstance(item, dict):
                    rows.append(item)
            paging = payload.get("paging") or {}
            next_url = paging.get("next") if isinstance(paging, dict) else None
        return rows

    async def fetch_me(self, token: str) -> tuple[str, str]:
        payload = await self._request("GET", f"{self.base_url}/me", token, params={"fields": "id,name"})
        uid = str(payload.get("id") or "").strip()
        name = str(payload.get("name") or "System User").strip()
        if not uid:
            raise MetaGraphError("Không đọc được ID Người dùng hệ thống từ Meta Token.")
        return uid, name

    async def fetch_permissions(self, token: str) -> list[str]:
        try:
            payload = await self._request("GET", f"{self.base_url}/me/permissions", token)
        except MetaGraphError:
            return []
        granted: list[str] = []
        for item in payload.get("data", []):
            if isinstance(item, dict) and item.get("status") == "granted" and item.get("permission"):
                granted.append(str(item["permission"]))
        return sorted(set(granted))

    async def fetch_businesses(self, token: str) -> list[tuple[str, str]]:
        rows = await self._paginate(
            f"{self.base_url}/me/businesses",
            token,
            params={"fields": "id,name", "limit": 50},
        )
        out: list[tuple[str, str]] = []
        for r in rows:
            bid = str(r.get("id") or "").strip()
            bname = str(r.get("name") or f"BM {bid}").strip()
            if bid:
                out.append((bid, bname))
        return out

    async def fetch_business_detail(self, token: str, business_id: str) -> tuple[str, str]:
        payload = await self._request(
            "GET",
            f"{self.base_url}/{business_id.strip()}",
            token,
            params={"fields": "id,name"},
        )
        bid = str(payload.get("id") or business_id).strip()
        bname = str(payload.get("name") or f"BM {bid}").strip()
        return bid, bname

    async def fetch_system_users(self, token: str, business_id: str) -> list[MetaBmSystemUserItem]:
        rows = await self._paginate(
            f"{self.base_url}/{business_id}/system_users",
            token,
            params={"fields": "id,name,role,created_time", "limit": 100},
        )
        items: list[MetaBmSystemUserItem] = []
        for r in rows:
            sid = str(r.get("id") or "").strip()
            if not sid:
                continue
            items.append(
                MetaBmSystemUserItem(
                    fb_system_user_id=sid,
                    name=str(r.get("name") or f"System User {sid}"),
                    role=str(r.get("role") or "EMPLOYEE").upper(),
                    created_time=r.get("created_time"),
                )
            )
        return items

    async def fetch_system_user_assigned_pages(
        self, token: str, su_id: str, business_id: str
    ) -> list[tuple[str, list[str]]]:
        await asyncio.sleep(random.uniform(0.35, 0.75))
        try:
            rows = await self._paginate(
                f"{self.base_url}/{su_id}/assigned_pages",
                token,
                params={
                    "business": business_id,
                    "fields": "id,name,permitted_tasks,tasks",
                    "limit": 100,
                },
            )
        except MetaGraphError:
            rows = await self._paginate(
                f"{self.base_url}/{su_id}/assigned_pages",
                token,
                params={"business": business_id, "fields": "id,name", "limit": 100},
            )
        out: list[tuple[str, list[str]]] = []
        for r in rows:
            pid = str(r.get("id") or "").strip()
            if not pid:
                continue
            raw_tasks = r.get("permitted_tasks") or r.get("tasks") or []
            tasks = [str(t) for t in raw_tasks] if isinstance(raw_tasks, list) else []
            out.append((pid, tasks))
        return out

    async def fetch_bm_pages(self, token: str, business_id: str) -> list[MetaBmPageItem]:
        fields = "id,name,category,followers_count,fan_count,picture.width(128).height(128){url}"
        by_id: dict[str, MetaBmPageItem] = {}

        for edge, ownership in (("owned_pages", "owned"), ("client_pages", "client")):
            try:
                rows = await self._paginate(
                    f"{self.base_url}/{business_id}/{edge}",
                    token,
                    params={"fields": fields, "limit": 100},
                )
            except MetaGraphError:
                if edge == "owned_pages":
                    raise
                rows = []

            for r in rows:
                pid = str(r.get("id") or "").strip()
                if not pid or pid in by_id:
                    continue
                pic = (r.get("picture") or {}).get("data") or {}
                by_id[pid] = MetaBmPageItem(
                    fb_page_id=pid,
                    name=str(r.get("name") or f"Page {pid}"),
                    ownership_type=ownership,
                    category=r.get("category"),
                    avatar_url=pic.get("url") if isinstance(pic, dict) else None,
                    followers_count=int(r.get("followers_count") or 0),
                    fan_count=int(r.get("fan_count") or 0),
                )
        return list(by_id.values())

    async def remove_page_assigned_user(
        self,
        admin_token: str,
        fb_page_id: str,
        system_user_id: str,
        *,
        business_id: str | None = None,
    ) -> tuple[bool, UsageSnapshot]:
        """Official Meta Graph API DELETE /{page_id}/assigned_users with strict 50% write usage guard."""
        ensure_token_ready(admin_token)
        params: dict[str, Any] = {"user": system_user_id.strip()}
        if business_id and business_id.strip():
            params["business"] = business_id.strip()

        url = f"{self.base_url}/{fb_page_id.strip()}/assigned_users"
        try:
            proxy_kwargs, _proxy_gen, proxy_label = build_meta_httpx_kwargs()
        except ProxyConfigurationError as exc:
            raise MetaGraphError(str(exc)) from exc
        try:
            async with httpx.AsyncClient(timeout=self.timeout, **proxy_kwargs) as client:
                response = await client.request(
                    "DELETE",
                    url,
                    headers=self._headers(admin_token),
                    params=params,
                )
        except (httpx.TimeoutException, httpx.HTTPError) as exc:
            raise MetaGraphError(
                format_meta_proxy_network_error(exc, proxy_label, "gọi Meta Business API gỡ Page")
            ) from exc

        usage_snap = parse_usage_headers(response.headers)
        try:
            data = self._raise_for_meta_error(response)
        except MetaGraphError as exc:
            record_meta_error(admin_token, exc)
            raise

        # Enforce stricter 50% threshold for BM write mutations (cooldown + circuit breaker if exceeded)
        inspect_response_usage(
            admin_token,
            response.headers,
            threshold_pct=WRITE_USAGE_COOLDOWN_THRESHOLD_PCT,
            raise_on_cooldown=True,
        )
        return bool(data.get("success", True)), usage_snap

    async def remove_page_from_business(
        self,
        admin_token: str,
        business_id: str,
        fb_page_id: str,
    ) -> tuple[bool, UsageSnapshot]:
        """Official Meta Graph API DELETE /{business_id}/pages?page_id={fb_page_id}
        with strict 50% write usage guard.
        """
        ensure_token_ready(admin_token)
        url = f"{self.base_url}/{business_id.strip()}/pages"
        params: dict[str, Any] = {"page_id": fb_page_id.strip()}
        try:
            proxy_kwargs, _proxy_gen, proxy_label = build_meta_httpx_kwargs()
        except ProxyConfigurationError as exc:
            raise MetaGraphError(str(exc)) from exc
        try:
            async with httpx.AsyncClient(timeout=self.timeout, **proxy_kwargs) as client:
                response = await client.request(
                    "DELETE",
                    url,
                    headers=self._headers(admin_token),
                    params=params,
                )
        except (httpx.TimeoutException, httpx.HTTPError) as exc:
            raise MetaGraphError(
                format_meta_proxy_network_error(exc, proxy_label, "gọi Meta Business API gỡ Page khỏi BM")
            ) from exc

        usage_snap = parse_usage_headers(response.headers)
        try:
            data = self._raise_for_meta_error(response)
        except MetaGraphError as exc:
            record_meta_error(admin_token, exc)
            raise

        inspect_response_usage(
            admin_token,
            response.headers,
            threshold_pct=WRITE_USAGE_COOLDOWN_THRESHOLD_PCT,
            raise_on_cooldown=True,
        )
        return bool(data.get("success", True)), usage_snap

    async def assign_page_user(
        self,
        admin_token: str,
        fb_page_id: str,
        system_user_id: str,
        *,
        business_id: str | None = None,
        tasks: list[str] | None = None,
    ) -> tuple[bool, UsageSnapshot]:
        """Official Meta Graph API POST /{page_id}/assigned_users with strict 50% write usage guard."""
        ensure_token_ready(admin_token)
        task_list = [str(t).strip().upper() for t in (tasks or []) if str(t).strip()]
        if not task_list:
            task_list = ["MANAGE", "CREATE_CONTENT", "MODERATE", "ADVERTISE", "ANALYZE"]

        form_data: dict[str, Any] = {
            "user": system_user_id.strip(),
            "tasks": json.dumps(task_list),
        }
        if business_id and business_id.strip():
            form_data["business"] = business_id.strip()

        url = f"{self.base_url}/{fb_page_id.strip()}/assigned_users"
        try:
            proxy_kwargs, _proxy_gen, proxy_label = build_meta_httpx_kwargs()
        except ProxyConfigurationError as exc:
            raise MetaGraphError(str(exc)) from exc
        try:
            async with httpx.AsyncClient(timeout=self.timeout, **proxy_kwargs) as client:
                response = await client.request(
                    "POST",
                    url,
                    headers=self._headers(admin_token),
                    data=form_data,
                )
        except (httpx.TimeoutException, httpx.HTTPError) as exc:
            raise MetaGraphError(
                format_meta_proxy_network_error(exc, proxy_label, "gọi Meta Business API gán Page vào Token")
            ) from exc

        usage_snap = parse_usage_headers(response.headers)
        try:
            data = self._raise_for_meta_error(response)
        except MetaGraphError as exc:
            record_meta_error(admin_token, exc)
            raise

        inspect_response_usage(
            admin_token,
            response.headers,
            threshold_pct=WRITE_USAGE_COOLDOWN_THRESHOLD_PCT,
            raise_on_cooldown=True,
        )
        return bool(data.get("success", True)), usage_snap

    async def fetch_businesses_with_roles(self, token: str) -> list[dict[str, Any]]:
        """Fetch /me/businesses including permitted_roles when available (for Human BM Admin verification)."""
        try:
            rows = await self._paginate(
                f"{self.base_url}/me/businesses",
                token,
                params={"fields": "id,name,permitted_roles", "limit": 50},
            )
        except MetaGraphError:
            rows = await self._paginate(
                f"{self.base_url}/me/businesses",
                token,
                params={"fields": "id,name", "limit": 50},
            )
        out: list[dict[str, Any]] = []
        for r in rows:
            bid = str(r.get("id") or "").strip()
            if not bid:
                continue
            raw_roles = r.get("permitted_roles") or []
            roles = [str(x).strip().upper() for x in raw_roles if x] if isinstance(raw_roles, list) else []
            out.append(
                {
                    "id": bid,
                    "name": str(r.get("name") or f"BM {bid}").strip(),
                    "permitted_roles": roles,
                }
            )
        return out

    async def fetch_business_users(self, token: str, business_id: str) -> list[MetaBmBusinessUserItem]:
        """Official Meta Graph API: GET /{business_id}/business_users to verify Human BM Admin role."""
        try:
            rows = await self._paginate(
                f"{self.base_url}/{business_id.strip()}/business_users",
                token,
                params={"fields": "id,name,role,email", "limit": 100},
            )
        except MetaGraphError:
            rows = await self._paginate(
                f"{self.base_url}/{business_id.strip()}/business_users",
                token,
                params={"fields": "id,name,role", "limit": 100},
            )
        items: list[MetaBmBusinessUserItem] = []
        for r in rows:
            uid = str(r.get("id") or "").strip()
            if not uid:
                continue
            items.append(
                MetaBmBusinessUserItem(
                    fb_user_id=uid,
                    name=str(r.get("name") or f"User {uid}").strip(),
                    role=str(r.get("role") or "EMPLOYEE").upper(),
                    email=str(r.get("email")).strip() if r.get("email") else None,
                )
            )
        return items

    async def exchange_long_lived_user_token(
        self,
        short_token: str,
        fb_app_id: str,
        app_secret: str,
    ) -> tuple[str, int | None]:
        """Official Meta OAuth exchange: convert short-lived User Token (~1-2h) into Long-Lived User Token (~60 days)."""
        url = f"{self.base_url}/oauth/access_token"
        params = {
            "grant_type": "fb_exchange_token",
            "client_id": fb_app_id.strip(),
            "client_secret": app_secret.strip(),
            "fb_exchange_token": short_token.strip(),
        }
        try:
            proxy_kwargs, _proxy_gen, proxy_label = build_meta_httpx_kwargs()
        except ProxyConfigurationError as exc:
            raise MetaGraphError(str(exc)) from exc
        try:
            async with httpx.AsyncClient(timeout=self.timeout, **proxy_kwargs) as client:
                response = await client.request("GET", url, params=params)
        except (httpx.TimeoutException, httpx.HTTPError) as exc:
            raise MetaGraphError(
                format_meta_proxy_network_error(exc, proxy_label, "gia hạn User Token lên 60 ngày")
            ) from exc

        data = self._raise_for_meta_error(response)
        new_token = str(data.get("access_token") or "").strip()
        if not new_token:
            raise MetaGraphError("Meta OAuth không trả về access_token 60 ngày mới.")
        expires_in_raw = data.get("expires_in")
        expires_in: int | None = None
        try:
            if expires_in_raw is not None:
                expires_in = int(expires_in_raw)
        except (TypeError, ValueError):
            expires_in = None
        return new_token, expires_in

    async def assign_page_users_batch(
        self,
        admin_token: str,
        items: list[dict[str, Any]],
        *,
        tasks: list[str] | None = None,
    ) -> tuple[list[MetaBatchAssignItemResult], UsageSnapshot, str | None]:
        """Official Meta Graph Batch API: POST https://graph.facebook.com/{version}/
        sending up to 20 POST /{fb_page_id}/assigned_users sub-requests in one HTTP call.

        Returns (item_results, peak_usage_snapshot, cooldown_reason_or_none).
        """
        if not items:
            return [], UsageSnapshot(), None

        ensure_token_ready(admin_token)
        task_list = [str(t).strip().upper() for t in (tasks or []) if str(t).strip()]
        if not task_list:
            task_list = ["MANAGE", "CREATE_CONTENT", "MODERATE", "ADVERTISE", "ANALYZE"]
        tasks_json = json.dumps(task_list)

        batch_requests: list[dict[str, Any]] = []
        for item in items:
            fb_page_id = str(item["fb_page_id"]).strip()
            su_id = str(item["system_user_id"]).strip()
            biz_id = str(item.get("business_id") or "").strip()
            sub_form: dict[str, str] = {
                "user": su_id,
                "tasks": tasks_json,
            }
            if biz_id:
                sub_form["business"] = biz_id
            batch_requests.append(
                {
                    "method": "POST",
                    "relative_url": f"{fb_page_id}/assigned_users",
                    "body": urlencode(sub_form),
                }
            )

        try:
            proxy_kwargs, _proxy_gen, proxy_label = build_meta_httpx_kwargs()
        except ProxyConfigurationError as exc:
            raise MetaGraphError(str(exc)) from exc

        try:
            async with httpx.AsyncClient(timeout=max(self.timeout, 45.0), **proxy_kwargs) as client:
                response = await client.request(
                    "POST",
                    f"{self.base_url}/",
                    headers=self._headers(admin_token),
                    data={
                        "batch": json.dumps(batch_requests),
                        "include_headers": "true",
                    },
                )
        except (httpx.TimeoutException, httpx.HTTPError) as exc:
            raise MetaGraphError(
                format_meta_proxy_network_error(exc, proxy_label, "gọi Meta Graph Batch API gán Page")
            ) from exc

        outer_snap = parse_usage_headers(response.headers)
        peak_snap = outer_snap
        cooldown_reason: str | None = None

        try:
            raw_payload = response.json()
        except ValueError as exc:
            err = MetaGraphError(
                message=f"HTTP {response.status_code}: {response.text[:300]}",
                status_code=response.status_code,
            )
            record_meta_error(admin_token, err)
            raise err from exc

        if isinstance(raw_payload, dict) and "error" in raw_payload:
            err_obj = raw_payload["error"]
            if isinstance(err_obj, dict):
                err = MetaGraphError(
                    message=str(err_obj.get("message") or "Meta Graph Batch API error"),
                    code=err_obj.get("code"),
                    subcode=err_obj.get("error_subcode"),
                    error_type=err_obj.get("type"),
                    status_code=response.status_code,
                )
            else:
                err = MetaGraphError(message=str(err_obj), status_code=response.status_code)
            record_meta_error(admin_token, err)
            raise err

        if response.is_error or not isinstance(raw_payload, list):
            err = MetaGraphError(
                message=f"Meta Graph Batch API trả về HTTP {response.status_code} không hợp lệ.",
                status_code=response.status_code,
            )
            record_meta_error(admin_token, err)
            raise err

        outer_cd = inspect_response_usage(
            admin_token,
            response.headers,
            threshold_pct=WRITE_USAGE_COOLDOWN_THRESHOLD_PCT,
            raise_on_cooldown=False,
        )
        if outer_cd is not None:
            cooldown_reason = outer_cd.reason

        results: list[MetaBatchAssignItemResult] = []
        for idx, item in enumerate(items):
            fb_page_id = str(item["fb_page_id"]).strip()
            su_id = str(item["system_user_id"]).strip()
            entry = raw_payload[idx] if idx < len(raw_payload) else None

            if not isinstance(entry, dict):
                results.append(
                    MetaBatchAssignItemResult(
                        fb_page_id=fb_page_id,
                        system_user_id=su_id,
                        success=False,
                        error_message="Meta Batch sub-request bị timeout (null response).",
                    )
                )
                continue

            sub_headers: dict[str, str] = {}
            raw_hdrs = entry.get("headers")
            if isinstance(raw_hdrs, list):
                for h in raw_hdrs:
                    if isinstance(h, dict) and h.get("name") and h.get("value") is not None:
                        sub_headers[str(h["name"])] = str(h["value"])
            elif isinstance(raw_hdrs, dict):
                sub_headers = {str(k): str(v) for k, v in raw_hdrs.items() if v is not None}

            sub_snap = parse_usage_headers(sub_headers)
            if sub_snap.max_pct > peak_snap.max_pct:
                peak_snap = sub_snap
            sub_cd = inspect_response_usage(
                admin_token,
                sub_headers,
                threshold_pct=WRITE_USAGE_COOLDOWN_THRESHOLD_PCT,
                raise_on_cooldown=False,
            )
            if sub_cd is not None and cooldown_reason is None:
                cooldown_reason = sub_cd.reason

            code = int(entry.get("code") or 500)
            body_raw = entry.get("body")
            parsed_body: Any = {}
            if isinstance(body_raw, str):
                try:
                    parsed_body = json.loads(body_raw) if body_raw.strip() else {}
                except ValueError:
                    parsed_body = {"raw": body_raw[:300]}
            elif isinstance(body_raw, dict):
                parsed_body = body_raw

            if code >= 400 or (isinstance(parsed_body, dict) and "error" in parsed_body):
                err_dict = parsed_body.get("error") if isinstance(parsed_body, dict) else None
                if isinstance(err_dict, dict):
                    sub_err = MetaGraphError(
                        message=str(err_dict.get("message") or f"HTTP {code}"),
                        code=err_dict.get("code"),
                        subcode=err_dict.get("error_subcode"),
                        error_type=err_dict.get("type"),
                        status_code=code,
                    )
                else:
                    sub_err = MetaGraphError(
                        message=str(err_dict or f"Meta Batch sub-request lỗi HTTP {code}"),
                        status_code=code,
                    )
                record_meta_error(admin_token, sub_err)
                results.append(
                    MetaBatchAssignItemResult(
                        fb_page_id=fb_page_id,
                        system_user_id=su_id,
                        success=False,
                        error_code=sub_err.code,
                        error_subcode=sub_err.subcode,
                        error_message=sub_err.format_short(),
                        is_abort_error=is_sync_abort_error(sub_err),
                        usage_snapshot=sub_snap,
                    )
                )
            else:
                results.append(
                    MetaBatchAssignItemResult(
                        fb_page_id=fb_page_id,
                        system_user_id=su_id,
                        success=True,
                        usage_snapshot=sub_snap,
                    )
                )

        return results, peak_snap, cooldown_reason

    async def fetch_business_apps(self, token: str, business_id: str) -> list[MetaBmAppItem]:
        """Fetch official owned_apps + client_apps belonging to a Business Manager."""
        fields = "id,name,link,logo_url"
        by_id: dict[str, MetaBmAppItem] = {}

        for edge, ownership in (("owned_apps", "owned"), ("client_apps", "client")):
            try:
                rows = await self._paginate(
                    f"{self.base_url}/{business_id.strip()}/{edge}",
                    token,
                    params={"fields": fields, "limit": 100},
                )
            except MetaGraphError:
                rows = []

            for r in rows:
                aid = str(r.get("id") or "").strip()
                if not aid or aid in by_id:
                    continue
                by_id[aid] = MetaBmAppItem(
                    fb_app_id=aid,
                    name=str(r.get("name") or f"App {aid}").strip(),
                    ownership_type=ownership,
                    link=str(r.get("link")).strip() if r.get("link") else None,
                    icon_url=str(r.get("logo_url")).strip() if r.get("logo_url") else None,
                )
        return list(by_id.values())

    async def create_system_user(
        self,
        admin_token: str,
        business_id: str,
        name: str,
        role: str = "EMPLOYEE",
    ) -> MetaBmSystemUserItem:
        """Official Meta Graph API: POST /{business_id}/system_users (defaults to EMPLOYEE to avoid 7-day ADMIN restriction)."""
        ensure_token_ready(admin_token)
        clean_name = name.strip()
        clean_role = role.strip().upper()
        if clean_role not in ("ADMIN", "EMPLOYEE"):
            clean_role = "EMPLOYEE"

        url = f"{self.base_url}/{business_id.strip()}/system_users"
        try:
            proxy_kwargs, _proxy_gen, proxy_label = build_meta_httpx_kwargs()
        except ProxyConfigurationError as exc:
            raise MetaGraphError(str(exc)) from exc
        try:
            async with httpx.AsyncClient(timeout=self.timeout, **proxy_kwargs) as client:
                response = await client.request(
                    "POST",
                    url,
                    headers=self._headers(admin_token),
                    data={"name": clean_name, "role": clean_role},
                )
        except (httpx.TimeoutException, httpx.HTTPError) as exc:
            raise MetaGraphError(
                format_meta_proxy_network_error(exc, proxy_label, "tạo Người dùng hệ thống trong BM")
            ) from exc

        try:
            data = self._raise_for_meta_error(response)
        except MetaGraphError as exc:
            record_meta_error(admin_token, exc)
            raise

        inspect_response_usage(
            admin_token,
            response.headers,
            threshold_pct=WRITE_USAGE_COOLDOWN_THRESHOLD_PCT,
            raise_on_cooldown=False,
        )
        sid = str(data.get("id") or "").strip()
        if not sid:
            raise MetaGraphError("Meta API không trả về ID của Người dùng hệ thống vừa tạo.")
        return MetaBmSystemUserItem(
            fb_system_user_id=sid,
            name=clean_name,
            role=clean_role,
        )

    async def assign_app_to_system_user(
        self,
        admin_token: str,
        fb_app_id: str,
        system_user_id: str,
        *,
        business_id: str | None = None,
        tasks: list[str] | None = None,
    ) -> bool:
        """Official Meta Graph API: POST /{app_id}/assigned_users."""
        ensure_token_ready(admin_token)
        task_list = [str(t).strip().upper() for t in (tasks or []) if str(t).strip()]
        if not task_list:
            task_list = ["MANAGE", "DEVELOP"]
        form_data: dict[str, Any] = {
            "user": system_user_id.strip(),
            "tasks": json.dumps(task_list),
        }
        if business_id and business_id.strip():
            form_data["business"] = business_id.strip()

        url = f"{self.base_url}/{fb_app_id.strip()}/assigned_users"
        try:
            proxy_kwargs, _proxy_gen, proxy_label = build_meta_httpx_kwargs()
        except ProxyConfigurationError as exc:
            raise MetaGraphError(str(exc)) from exc
        try:
            async with httpx.AsyncClient(timeout=self.timeout, **proxy_kwargs) as client:
                response = await client.request(
                    "POST",
                    url,
                    headers=self._headers(admin_token),
                    data=form_data,
                )
        except (httpx.TimeoutException, httpx.HTTPError) as exc:
            raise MetaGraphError(
                format_meta_proxy_network_error(exc, proxy_label, "gán Meta App vào System User")
            ) from exc

        try:
            data = self._raise_for_meta_error(response)
        except MetaGraphError as exc:
            record_meta_error(admin_token, exc)
            raise

        inspect_response_usage(
            admin_token,
            response.headers,
            threshold_pct=WRITE_USAGE_COOLDOWN_THRESHOLD_PCT,
            raise_on_cooldown=False,
        )
        return bool(data.get("success", True))

    async def generate_system_user_token(
        self,
        admin_token: str,
        system_user_id: str,
        fb_app_id: str,
        app_secret: str,
        scopes: list[str],
    ) -> str:
        """Official Meta Graph API: POST /{system_user_id}/access_tokens with appsecret_proof."""
        ensure_token_ready(admin_token)
        clean_scopes = [s.strip() for s in scopes if s and s.strip()]
        if not clean_scopes:
            raise MetaGraphError("Cần chọn ít nhất 1 quyền (scope) khi sinh System User Token.")

        proof = compute_appsecret_proof(admin_token, app_secret)
        form_data: dict[str, str] = {
            "business_app": fb_app_id.strip(),
            "scope": ",".join(dict.fromkeys(clean_scopes)),
            "appsecret_proof": proof,
        }
        url = f"{self.base_url}/{system_user_id.strip()}/access_tokens"
        try:
            proxy_kwargs, _proxy_gen, proxy_label = build_meta_httpx_kwargs()
        except ProxyConfigurationError as exc:
            raise MetaGraphError(str(exc)) from exc
        try:
            async with httpx.AsyncClient(timeout=self.timeout, **proxy_kwargs) as client:
                response = await client.request(
                    "POST",
                    url,
                    headers=self._headers(admin_token),
                    data=form_data,
                )
        except (httpx.TimeoutException, httpx.HTTPError) as exc:
            raise MetaGraphError(
                format_meta_proxy_network_error(exc, proxy_label, "sinh Access Token cho System User")
            ) from exc

        try:
            data = self._raise_for_meta_error(response)
        except MetaGraphError as exc:
            record_meta_error(admin_token, exc)
            raise

        inspect_response_usage(
            admin_token,
            response.headers,
            threshold_pct=WRITE_USAGE_COOLDOWN_THRESHOLD_PCT,
            raise_on_cooldown=False,
        )
        new_token = str(data.get("access_token") or "").strip()
        if not new_token:
            raise MetaGraphError("Meta API không trả về access_token mới cho System User.")
        return new_token


def get_bm_client() -> MetaBmClient:
    return MetaBmClient()
