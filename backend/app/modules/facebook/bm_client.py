from dataclasses import dataclass, field
import hashlib
import hmac
import json
from typing import Any
import httpx

from app.core.config import get_settings
from app.modules.facebook.graph_client import MetaGraphError

ACTION_BLOCK_ERROR_CODES = {368, 4, 17, 32, 613}
DEFAULT_PAGE_TASKS = ["MANAGE", "CREATE_CONTENT", "MODERATE", "ADVERTISE", "ANALYZE"]
DEFAULT_APP_TASKS = ["MANAGE"]


def compute_appsecret_proof(access_token: str, app_secret: str) -> str:
    return hmac.new(
        app_secret.strip().encode("utf-8"),
        access_token.strip().encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()


def is_action_block_error(exc: MetaGraphError) -> bool:
    """Detect Meta #368 / rate-limit action blocks so bulk mutations halt immediately."""
    if exc.code in ACTION_BLOCK_ERROR_CODES:
        return True
    msg = (exc.message or "").lower()
    return any(
        kw in msg
        for kw in (
            "temporarily blocked",
            "going too fast",
            "misusing this feature",
            "rate limit",
            "too many calls",
        )
    )


@dataclass
class MetaBmSystemUserItem:
    fb_system_user_id: str
    name: str
    role: str = "EMPLOYEE"
    created_time: str | None = None


@dataclass
class MetaBmAppItem:
    fb_app_id: str
    name: str
    ownership_type: str = "owned"
    link: str | None = None
    icon_url: str | None = None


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
    """Official Meta Business Manager Graph API client (v21.0)."""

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
        data: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        try:
            async with httpx.AsyncClient(timeout=self.timeout) as client:
                response = await client.request(
                    method,
                    url,
                    headers=self._headers(token),
                    params=params,
                    data=data,
                )
        except httpx.TimeoutException as exc:
            raise MetaGraphError("Hết thời gian kết nối tới Meta Business API (timeout).") from exc
        except httpx.HTTPError as exc:
            raise MetaGraphError(f"Lỗi mạng khi gọi Meta Business API: {exc}") from exc

        return self._raise_for_meta_error(response)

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
        while next_url and next_url not in seen:
            seen.add(next_url)
            payload = await self._request("GET", next_url, token, params=cur_params)
            cur_params = None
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

    async def fetch_token_app_info(
        self, token: str, app_secret: str | None = None
    ) -> MetaBmAppItem | None:
        params: dict[str, Any] = {"fields": "id,name,link,logo_url"}
        if app_secret:
            params["appsecret_proof"] = compute_appsecret_proof(token, app_secret)
        try:
            payload = await self._request("GET", f"{self.base_url}/app", token, params=params)
        except MetaGraphError:
            if app_secret:
                raise
            return None
        aid = str(payload.get("id") or "").strip()
        if not aid:
            return None
        return MetaBmAppItem(
            fb_app_id=aid,
            name=str(payload.get("name") or f"App {aid}"),
            ownership_type="owned",
            link=payload.get("link"),
            icon_url=payload.get("logo_url"),
        )

    async def verify_app_secret_for_token(
        self, token: str, expected_app_id: str, app_secret: str
    ) -> bool:
        """Verify App Secret matches the App backing this Admin Token via appsecret_proof."""
        info = await self.fetch_token_app_info(token, app_secret=app_secret)
        if info is None:
            return False
        return info.fb_app_id == expected_app_id.strip()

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

    async def create_system_user(
        self, token: str, business_id: str, name: str, role: str = "EMPLOYEE"
    ) -> MetaBmSystemUserItem:
        payload = await self._request(
            "POST",
            f"{self.base_url}/{business_id}/system_users",
            token,
            data={"name": name.strip(), "role": role.upper()},
        )
        sid = str(payload.get("id") or "").strip()
        if not sid:
            raise MetaGraphError("Meta API không trả về ID của Người dùng hệ thống vừa tạo.")
        return MetaBmSystemUserItem(
            fb_system_user_id=sid,
            name=name.strip(),
            role=role.upper(),
        )

    async def fetch_system_user_assigned_pages(
        self, token: str, su_id: str, business_id: str
    ) -> list[tuple[str, list[str]]]:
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
            # Fallback if a field is unsupported on older/restricted responses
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

    async def fetch_bm_apps(self, token: str, business_id: str) -> list[MetaBmAppItem]:
        fields = "id,name,link,logo_url"
        by_id: dict[str, MetaBmAppItem] = {}
        for edge, ownership in (("owned_apps", "owned"), ("client_apps", "client")):
            try:
                rows = await self._paginate(
                    f"{self.base_url}/{business_id}/{edge}",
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
                    name=str(r.get("name") or f"App {aid}"),
                    ownership_type=ownership,
                    link=r.get("link"),
                    icon_url=r.get("logo_url"),
                )
        return list(by_id.values())

    async def fetch_app_detail(self, token: str, app_id: str) -> MetaBmAppItem:
        payload = await self._request(
            "GET",
            f"{self.base_url}/{app_id.strip()}",
            token,
            params={"fields": "id,name,link,logo_url"},
        )
        aid = str(payload.get("id") or app_id).strip()
        return MetaBmAppItem(
            fb_app_id=aid,
            name=str(payload.get("name") or f"App {aid}"),
            ownership_type="manual",
            link=payload.get("link"),
            icon_url=payload.get("logo_url"),
        )

    async def fetch_app_assigned_users(
        self, token: str, app_id: str, business_id: str
    ) -> list[dict[str, Any]]:
        try:
            rows = await self._paginate(
                f"{self.base_url}/{app_id}/assigned_users",
                token,
                params={
                    "business": business_id,
                    "fields": "id,name,permitted_tasks,tasks",
                    "limit": 100,
                },
            )
        except MetaGraphError:
            return []
        out: list[dict[str, Any]] = []
        for r in rows:
            uid = str(r.get("id") or "").strip()
            if not uid:
                continue
            raw_tasks = r.get("permitted_tasks") or r.get("tasks") or []
            tasks = [str(t) for t in raw_tasks] if isinstance(raw_tasks, list) else []
            out.append(
                {
                    "user_id": uid,
                    "name": str(r.get("name") or f"User {uid}"),
                    "tasks": tasks,
                }
            )
        return out

    async def assign_user_to_page(
        self,
        token: str,
        fb_page_id: str,
        fb_system_user_id: str,
        business_id: str,
        tasks: list[str] | None = None,
    ) -> bool:
        use_tasks = tasks or DEFAULT_PAGE_TASKS
        payload = await self._request(
            "POST",
            f"{self.base_url}/{fb_page_id}/assigned_users",
            token,
            data={
                "user": fb_system_user_id,
                "business": business_id,
                "tasks": json.dumps(use_tasks),
            },
        )
        return bool(payload.get("success", True))

    async def remove_user_from_page(
        self,
        token: str,
        fb_page_id: str,
        fb_system_user_id: str,
        business_id: str,
    ) -> bool:
        payload = await self._request(
            "DELETE",
            f"{self.base_url}/{fb_page_id}/assigned_users",
            token,
            params={"user": fb_system_user_id, "business": business_id},
        )
        return bool(payload.get("success", True))

    async def assign_user_to_app(
        self,
        token: str,
        fb_app_id: str,
        fb_system_user_id: str,
        business_id: str,
        tasks: list[str] | None = None,
    ) -> bool:
        use_tasks = tasks or DEFAULT_APP_TASKS
        payload = await self._request(
            "POST",
            f"{self.base_url}/{fb_app_id}/assigned_users",
            token,
            data={
                "user": fb_system_user_id,
                "business": business_id,
                "tasks": json.dumps(use_tasks),
            },
        )
        return bool(payload.get("success", True))

    async def remove_user_from_app(
        self,
        token: str,
        fb_app_id: str,
        fb_system_user_id: str,
        business_id: str,
    ) -> bool:
        payload = await self._request(
            "DELETE",
            f"{self.base_url}/{fb_app_id}/assigned_users",
            token,
            params={"user": fb_system_user_id, "business": business_id},
        )
        return bool(payload.get("success", True))

    async def generate_system_user_token(
        self,
        admin_token: str,
        fb_system_user_id: str,
        fb_app_id: str,
        app_secret: str,
        scopes: list[str],
        *,
        expiring_token: bool = False,
    ) -> str:
        proof = compute_appsecret_proof(admin_token, app_secret)
        data: dict[str, Any] = {
            "business_app": fb_app_id.strip(),
            "scope": ",".join(s.strip() for s in scopes if s.strip()),
            "appsecret_proof": proof,
        }
        if expiring_token:
            data["expiring_token"] = "true"
        payload = await self._request(
            "POST",
            f"{self.base_url}/{fb_system_user_id.strip()}/access_tokens",
            admin_token,
            data=data,
        )
        access_token = str(payload.get("access_token") or "").strip()
        if not access_token:
            raise MetaGraphError("Meta API không trả về access_token mới khi Gen Token.")
        return access_token


def get_bm_client() -> MetaBmClient:
    return MetaBmClient()
