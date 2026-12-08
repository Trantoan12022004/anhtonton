import asyncio
from dataclasses import dataclass
import json
import random
from typing import Any
import httpx

from app.core.config import get_settings
from app.core.meta_rate_guard import (
    WRITE_USAGE_COOLDOWN_THRESHOLD_PCT,
    UsageSnapshot,
    ensure_token_ready,
    inspect_response_usage,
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
class MetaBmPageItem:
    fb_page_id: str
    name: str
    ownership_type: str = "owned"
    category: str | None = None
    avatar_url: str | None = None
    followers_count: int = 0
    fan_count: int = 0


class MetaBmClient:
    """Read-only official Meta Business Manager Graph API client (safe BM inspection)."""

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


def get_bm_client() -> MetaBmClient:
    return MetaBmClient()
