import asyncio
from dataclasses import dataclass, field
import os
from pathlib import Path
import threading
import time
from typing import Any
import httpx

from app.core.config import get_electron_bridge_credentials

DEFAULT_DOPIE_BASE_URL = "https://dopie.ai.vn/api"
VALID_MUSE2_RESOLUTIONS = {
    "720p",
    "1080p-upscale",
    "2k-upscale",
    "2k-sv58-upscale",
    "4k-upscale",
    "4k-sv58-upscale",
}
VALID_ASPECT_RATIOS = {"9:16", "16:9", "1:1", "3:4", "4:3", "21:9"}

# Process-wide pacing for POST /v1/generations (Dopie limit: max 30 req/min per API key)
_create_pace_lock = asyncio.Lock()
_last_create_ts: float = 0.0
_MIN_CREATE_INTERVAL_SECONDS = 2.15


class DopieApiError(RuntimeError):
    def __init__(
        self,
        message: str,
        *,
        status_code: int | None = None,
        code: str | None = None,
        healthy_servers: list[str] | None = None,
    ) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.code = code
        self.healthy_servers = healthy_servers or []


@dataclass
class DopieCreditsInfo:
    balance: float | None = None
    currency: str = "VND"
    discount_percent: float = 0.0
    concurrency: int = 15
    raw: dict[str, Any] = field(default_factory=dict)


@dataclass
class DopieServerInfo:
    server_id: str
    server_name: str = ""
    status: str = "unknown"
    queue_processing: int = 0
    queue_waiting: int = 0
    eta_seconds: int | None = None


@dataclass
class DopieModelsServersResult:
    recommended_server_id: str | None = None
    servers: list[DopieServerInfo] = field(default_factory=list)


@dataclass
class DopieEstimateResult:
    model: str = "muse-2"
    server_id: str | None = None
    server_name: str | None = None
    cost: float = 0.0
    original_cost: float = 0.0
    discount_percent: float = 0.0
    currency: str = "VND"


@dataclass
class DopieGenerationState:
    id: str
    code: str | None = None
    model: str = "muse-2"
    server_id: str | None = None
    status: str = "queued"
    progress: float = 0.0
    cost: float | None = None
    currency: str = "VND"
    refunded: bool = False
    video_url: str | None = None
    error: str | None = None
    error_detail: str | None = None


def _parse_float(val: Any) -> float | None:
    if val is None or val == "":
        return None
    try:
        return float(val)
    except (TypeError, ValueError):
        return None


def _extract_error(resp: httpx.Response) -> DopieApiError:
    status_code = resp.status_code
    code: str | None = None
    healthy_servers: list[str] = []
    msg = f"Dopie AI trả lỗi HTTP {status_code}."
    try:
        payload = resp.json()
        if isinstance(payload, dict):
            code = str(payload.get("code") or "") or None
            raw_msg = payload.get("message") or payload.get("error") or payload.get("detail")
            if raw_msg:
                msg = str(raw_msg)
            hs = payload.get("healthy_servers")
            if isinstance(hs, list):
                for entry in hs:
                    if isinstance(entry, str) and entry.strip():
                        healthy_servers.append(entry.strip())
                    elif isinstance(entry, dict):
                        sid = entry.get("server_id") or entry.get("id")
                        if sid:
                            healthy_servers.append(str(sid))
    except Exception:
        txt = (resp.text or "").strip()
        if txt:
            msg = txt[:300]

    if status_code == 401:
        msg = f"Dopie API Key không hợp lệ hoặc đã bị thu hồi. ({msg})"
    elif status_code == 403:
        msg = f"Dopie API Key không có quyền thực hiện thao tác này. ({msg})"
    elif status_code == 429:
        msg = f"Đạt giới hạn tốc độ gọi API Dopie (429). ({msg})"

    return DopieApiError(
        msg, status_code=status_code, code=code, healthy_servers=healthy_servers
    )


def build_muse2_payload(
    *,
    prompt: str,
    resolution: str = "720p",
    aspect_ratio: str = "9:16",
    duration: int = 10,
    server_id: str = "auto",
) -> dict[str, Any]:
    clean_prompt = (prompt or "").strip()
    if not clean_prompt:
        raise DopieApiError("Prompt tạo video không được để trống.", status_code=400)
    if len(clean_prompt) > 10000:
        clean_prompt = clean_prompt[:10000]

    res_val = resolution if resolution in VALID_MUSE2_RESOLUTIONS else "720p"
    ar_val = aspect_ratio if aspect_ratio in VALID_ASPECT_RATIOS else "9:16"
    dur_val = max(4, min(60, int(duration or 10)))
    srv_val = (server_id or "auto").strip() or "auto"

    # Strict flat JSON schema for Dopie muse-2 (unknown fields are rejected with HTTP 400)
    return {
        "model": "muse-2",
        "server_id": srv_val,
        "prompt": clean_prompt,
        "mode": "create",
        "resolution": res_val,
        "aspect_ratio": ar_val,
        "duration": dur_val,
    }


def _parse_generation_payload(data: dict[str, Any]) -> DopieGenerationState:
    output = data.get("output") if isinstance(data.get("output"), dict) else {}
    files = output.get("files") if isinstance(output.get("files"), list) else []
    video_url: str | None = None
    for f in files:
        if isinstance(f, dict) and f.get("url"):
            video_url = str(f["url"]).strip()
            break
    if not video_url and data.get("video_url"):
        video_url = str(data["video_url"]).strip()

    raw_status = str(data.get("status") or "queued").strip().lower()
    if raw_status == "completed":
        raw_status = "succeeded"
    elif raw_status == "in_progress":
        raw_status = "processing"

    raw_progress = _parse_float(data.get("progress"))
    if raw_progress is None:
        raw_progress = 100.0 if raw_status == "succeeded" else (15.0 if raw_status == "processing" else 0.0)

    return DopieGenerationState(
        id=str(data.get("id") or ""),
        code=str(data.get("code")) if data.get("code") is not None else None,
        model=str(data.get("model") or "muse-2"),
        server_id=str(data.get("server_id")) if data.get("server_id") is not None else None,
        status=raw_status,
        progress=max(0.0, min(100.0, raw_progress)),
        cost=_parse_float(data.get("cost")),
        currency=str(data.get("currency") or "VND"),
        refunded=bool(data.get("refunded", False)),
        video_url=video_url,
        error=str(data.get("error")) if data.get("error") else None,
        error_detail=str(data.get("error_detail")) if data.get("error_detail") else None,
    )


class DopieClient:
    """Async client for https://dopie.ai.vn/api focusing on model `muse-2`."""

    def __init__(
        self,
        api_key: str,
        *,
        base_url: str = DEFAULT_DOPIE_BASE_URL,
        timeout_seconds: float = 30.0,
    ) -> None:
        self.api_key = (api_key or "").strip()
        self.base_url = (base_url or DEFAULT_DOPIE_BASE_URL).strip().rstrip("/")
        self.timeout_seconds = timeout_seconds

    def _headers(self, extra: dict[str, str] | None = None) -> dict[str, str]:
        h = {
            "Accept": "application/json",
            "Content-Type": "application/json",
        }
        if self.api_key:
            h["X-API-Key"] = self.api_key
        if extra:
            h.update(extra)
        return h

    async def _request_json(
        self,
        method: str,
        path: str,
        *,
        json_body: dict[str, Any] | None = None,
        extra_headers: dict[str, str] | None = None,
        max_429_retries: int = 3,
    ) -> dict[str, Any]:
        url = f"{self.base_url}{path if path.startswith('/') else '/' + path}"
        attempt = 0
        async with httpx.AsyncClient(timeout=self.timeout_seconds, follow_redirects=True) as client:
            while True:
                attempt += 1
                try:
                    resp = await client.request(
                        method,
                        url,
                        json=json_body,
                        headers=self._headers(extra_headers),
                    )
                except httpx.TimeoutException as exc:
                    raise DopieApiError(f"Hết thời gian kết nối Dopie AI ({path}).") from exc
                except httpx.HTTPError as exc:
                    raise DopieApiError(f"Lỗi kết nối mạng tới Dopie AI: {exc}") from exc

                if resp.status_code == 429 and attempt <= max_429_retries:
                    retry_after_raw = resp.headers.get("Retry-After")
                    wait_sec = 5.0
                    if retry_after_raw:
                        try:
                            wait_sec = max(1.0, min(60.0, float(retry_after_raw)))
                        except ValueError:
                            wait_sec = 5.0
                    await asyncio.sleep(wait_sec)
                    continue

                if resp.status_code >= 400:
                    raise _extract_error(resp)

                try:
                    data = resp.json()
                except Exception as exc:
                    raise DopieApiError(
                        f"Dopie AI trả về phản hồi không phải JSON hợp lệ ({resp.status_code})."
                    ) from exc
                return data if isinstance(data, dict) else {"data": data}

    async def get_account_credits(self) -> DopieCreditsInfo:
        if not self.api_key:
            raise DopieApiError("Chưa cấu hình Dopie API Key.", status_code=401)
        data = await self._request_json("GET", "/account/credits")
        # Handle both flat and nested { data: {...} } shapes gracefully
        inner = data.get("data") if isinstance(data.get("data"), dict) else data
        balance = (
            _parse_float(inner.get("credits"))
            if inner.get("credits") is not None
            else _parse_float(inner.get("balance"))
            if inner.get("balance") is not None
            else _parse_float(inner.get("available_credits"))
            if inner.get("available_credits") is not None
            else _parse_float(inner.get("remaining"))
        )
        discount = _parse_float(inner.get("discount_percent")) or _parse_float(inner.get("discount")) or 0.0
        conc_raw = inner.get("concurrency") or inner.get("max_concurrency") or 15
        try:
            conc = max(1, int(conc_raw))
        except (TypeError, ValueError):
            conc = 15
        currency = str(inner.get("currency") or "VND")
        return DopieCreditsInfo(
            balance=balance,
            currency=currency,
            discount_percent=discount,
            concurrency=conc,
            raw=inner,
        )

    async def get_model_servers(self, model: str = "muse-2") -> DopieModelsServersResult:
        data = await self._request_json("GET", f"/v1/models/{model}/servers")
        recommended = data.get("recommended_server_id")
        raw_servers = data.get("servers")
        if not isinstance(raw_servers, list):
            raw_servers = data.get("data") if isinstance(data.get("data"), list) else []

        servers: list[DopieServerInfo] = []
        for entry in raw_servers:
            if not isinstance(entry, dict):
                continue
            sid = str(entry.get("server_id") or entry.get("id") or "").strip()
            if not sid:
                continue
            queue = entry.get("queue") if isinstance(entry.get("queue"), dict) else {}
            eta_raw = entry.get("eta_seconds")
            try:
                eta = int(eta_raw) if eta_raw is not None else None
            except (TypeError, ValueError):
                eta = None
            servers.append(
                DopieServerInfo(
                    server_id=sid,
                    server_name=str(entry.get("server_name") or entry.get("name") or sid.upper()),
                    status=str(entry.get("server_status") or entry.get("status") or "unknown"),
                    queue_processing=int(queue.get("processing") or 0),
                    queue_waiting=int(queue.get("waiting") or 0),
                    eta_seconds=eta,
                )
            )
        return DopieModelsServersResult(
            recommended_server_id=str(recommended) if recommended else None,
            servers=servers,
        )

    async def estimate_muse2(
        self,
        *,
        prompt: str,
        resolution: str = "720p",
        aspect_ratio: str = "9:16",
        duration: int = 10,
        server_id: str = "auto",
    ) -> DopieEstimateResult:
        if not self.api_key:
            raise DopieApiError("Chưa cấu hình Dopie API Key.", status_code=401)
        body = build_muse2_payload(
            prompt=prompt,
            resolution=resolution,
            aspect_ratio=aspect_ratio,
            duration=duration,
            server_id=server_id,
        )
        data = await self._request_json("POST", "/v1/generations/estimate", json_body=body)
        return DopieEstimateResult(
            model=str(data.get("model") or "muse-2"),
            server_id=str(data.get("server_id")) if data.get("server_id") else None,
            server_name=str(data.get("server_name")) if data.get("server_name") else None,
            cost=_parse_float(data.get("cost")) or 0.0,
            original_cost=_parse_float(data.get("original_cost")) or _parse_float(data.get("cost")) or 0.0,
            discount_percent=_parse_float(data.get("discount_percent")) or 0.0,
            currency=str(data.get("currency") or "VND"),
        )

    async def create_muse2_generation(
        self,
        *,
        prompt: str,
        resolution: str = "720p",
        aspect_ratio: str = "9:16",
        duration: int = 10,
        server_id: str = "auto",
        idempotency_key: str | None = None,
    ) -> DopieGenerationState:
        if not self.api_key:
            raise DopieApiError("Chưa cấu hình Dopie API Key.", status_code=401)

        global _last_create_ts
        async with _create_pace_lock:
            now = time.monotonic()
            elapsed = now - _last_create_ts
            if elapsed < _MIN_CREATE_INTERVAL_SECONDS:
                await asyncio.sleep(_MIN_CREATE_INTERVAL_SECONDS - elapsed)
            _last_create_ts = time.monotonic()

        body = build_muse2_payload(
            prompt=prompt,
            resolution=resolution,
            aspect_ratio=aspect_ratio,
            duration=duration,
            server_id=server_id,
        )
        extra_headers = {"Idempotency-Key": idempotency_key} if idempotency_key else None
        try:
            data = await self._request_json(
                "POST",
                "/v1/generations",
                json_body=body,
                extra_headers=extra_headers,
            )
            return _parse_generation_payload(data)
        except DopieApiError as exc:
            # If server is under maintenance and healthy fallback exists (when server_id="auto"), retry once
            if (
                exc.status_code == 409
                and exc.code == "server_maintenance"
                and exc.healthy_servers
                and server_id.lower() == "auto"
            ):
                fallback_server = exc.healthy_servers[0]
                body["server_id"] = fallback_server
                data = await self._request_json(
                    "POST",
                    "/v1/generations",
                    json_body=body,
                    extra_headers=extra_headers,
                )
                return _parse_generation_payload(data)
            raise

    async def get_generation(self, generation_id: str) -> DopieGenerationState:
        if not self.api_key:
            raise DopieApiError("Chưa cấu hình Dopie API Key.", status_code=401)
        data = await self._request_json("GET", f"/v1/generations/{generation_id}")
        return _parse_generation_payload(data)

    async def cancel_generation(self, generation_id: str) -> bool:
        if not self.api_key or not generation_id:
            return False
        try:
            await self._request_json("POST", f"/v1/generations/{generation_id}/cancel")
            return True
        except DopieApiError as exc:
            # 409 means already processing/completed -> non-fatal on cancel
            if exc.status_code in (404, 409):
                return False
            raise

    async def download_output_video(
        self,
        video_url: str,
        dest_path: Path,
        *,
        cancel_event: threading.Event | None = None,
    ) -> Path:
        dest_path.parent.mkdir(parents=True, exist_ok=True)
        part_path = dest_path.with_suffix(dest_path.suffix + ".part")
        try:
            async with httpx.AsyncClient(
                timeout=httpx.Timeout(connect=20.0, read=120.0, write=30.0, pool=20.0),
                follow_redirects=True,
            ) as client:
                async with client.stream("GET", video_url) as resp:
                    if resp.status_code >= 400:
                        raise DopieApiError(
                            f"Không tải được file video kết quả từ Dopie (HTTP {resp.status_code}).",
                            status_code=resp.status_code,
                        )
                    with part_path.open("wb") as fh:
                        async for chunk in resp.aiter_bytes(chunk_size=131072):
                            if cancel_event is not None and cancel_event.is_set():
                                raise asyncio.CancelledError("Tải video Dopie đã bị hủy.")
                            if chunk:
                                fh.write(chunk)

            if not part_path.is_file() or part_path.stat().st_size <= 0:
                raise DopieApiError("File video tải về từ Dopie bị rỗng (0 bytes).")
            os.replace(part_path, dest_path)
            return dest_path.resolve()
        except BaseException:
            try:
                part_path.unlink(missing_ok=True)
            except OSError:
                pass
            raise


def get_dopie_client(api_key: str, *, base_url: str = DEFAULT_DOPIE_BASE_URL) -> DopieClient:
    return DopieClient(api_key=api_key, base_url=base_url)
