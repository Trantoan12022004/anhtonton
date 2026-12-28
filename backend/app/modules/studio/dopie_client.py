import asyncio
from dataclasses import dataclass, field
import os
from pathlib import Path
import re
import threading
import time
from typing import Any
import httpx

DEFAULT_DOPIE_BASE_URL = "https://dopie.ai.vn/api"
VALID_MUSE2_RESOLUTIONS = {
    "720p",
    "1080p",
    "1080p-upscale",
    "2k",
    "2k-upscale",
    "2k-sv58-upscale",
    "4k",
    "4k-upscale",
    "4k-sv58-upscale",
}
VALID_ASPECT_RATIOS = {"9:16", "16:9", "1:1", "3:4", "4:3", "21:9"}

# Process-wide pacing for POST /v1/generations (Dopie limit: max 30 req/min per API key)
_create_pace_lock = asyncio.Lock()
_last_create_ts: float = 0.0
_MIN_CREATE_INTERVAL_SECONDS = 2.15

# Short in-memory cache of GET /v1/models Muse 2 server catalog (base_url -> (ts, result))
_catalog_cache: dict[str, tuple[float, "DopieModelsServersResult"]] = {}
_CATALOG_CACHE_TTL_SECONDS = 60.0

_DURATION_LABEL_RE = re.compile(r"(\d+)\s*s\b", re.IGNORECASE)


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
    model_id: str = "muse-2"
    server_name: str = ""
    display_name: str = ""
    status: str = "unknown"
    enabled: bool = True
    maintenance: bool = False
    min_price: float | None = None
    default_price: float | None = None
    price_10s: float | None = None
    max_price: float | None = None
    currency: str = "VND"
    supports_duration: bool = True
    duration_is_continuous: bool = True
    duration_min: int | None = None
    duration_max: int | None = None
    duration_options: list[int] = field(default_factory=list)
    duration_summary: str = "4–60s"
    supported_resolutions: list[str] = field(default_factory=list)
    supported_aspect_ratios: list[str] = field(default_factory=list)
    max_prompt_length: int = 10000
    is_recommended: bool = False
    queue_processing: int = 0
    queue_waiting: int = 0
    eta_seconds: int | None = None
    params_schema: list[dict[str, Any]] = field(default_factory=list)

    @property
    def is_healthy(self) -> bool:
        return (
            bool(self.enabled)
            and not bool(self.maintenance)
            and str(self.status or "").strip().lower() in ("healthy", "online", "active")
        )


@dataclass
class DopieModelsServersResult:
    recommended_model_id: str | None = None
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


def _parse_int(val: Any) -> int | None:
    if val is None or val == "":
        return None
    try:
        return int(float(str(val).strip()))
    except (TypeError, ValueError):
        return None


def _extract_option_values(param: dict[str, Any]) -> list[Any]:
    out: list[Any] = []
    for opt in param.get("options") or []:
        if isinstance(opt, dict) and "value" in opt:
            out.append(opt["value"])
        elif opt is not None:
            out.append(opt)
    return out


def _extract_price_for_10s(pricing: dict[str, Any], *, supports_duration: bool) -> float | None:
    if not isinstance(pricing, dict):
        return None

    # 1. Prefer pricing.tables (most accurate: columns like ["4s","5s","8s","10s",...], rows by resolution)
    tables = pricing.get("tables")
    if isinstance(tables, list):
        for tbl in tables:
            if not isinstance(tbl, dict):
                continue
            cols = tbl.get("columns") or []
            rows = tbl.get("rows") or []
            if not isinstance(cols, list) or not isinstance(rows, list) or not rows:
                continue
            # Pick row: prefer 720p, else first row
            chosen_row = next(
                (r for r in rows if isinstance(r, dict) and "720" in str(r.get("label") or "").lower()),
                rows[0] if isinstance(rows[0], dict) else None,
            )
            if not chosen_row or not isinstance(chosen_row.get("prices"), list):
                continue
            prices = chosen_row["prices"]
            # Find column matching 10s (or closest to 10s)
            best_idx: int | None = None
            best_diff = 999
            for idx, col in enumerate(cols):
                if idx >= len(prices) or _parse_float(prices[idx]) is None:
                    continue
                m = _DURATION_LABEL_RE.search(str(col))
                if m:
                    sec = int(m.group(1))
                    diff = abs(sec - 10)
                    if diff < best_diff:
                        best_diff = diff
                        best_idx = idx
            if best_idx is not None:
                val = _parse_float(prices[best_idx])
                if val is not None and val > 0:
                    return val

    # 2. Check pricing.items (e.g. [{"label": "10s", "price": 148}, ...])
    items = pricing.get("items")
    if isinstance(items, list):
        exact_10s: list[float] = []
        base_5s: list[float] = []
        for it in items:
            if not isinstance(it, dict):
                continue
            p_val = _parse_float(it.get("price"))
            if p_val is None or p_val <= 0:
                continue
            lbl = str(it.get("label") or "").lower()
            is_upscale = any(k in lbl for k in ("1080", "2k", "4k", "sv10", "sv58"))
            if "10s" in lbl and not is_upscale:
                exact_10s.append(p_val)
            elif "5s" in lbl and not is_upscale:
                base_5s.append(p_val)
        if exact_10s:
            return min(exact_10s)
        # If fixed-duration / flat-price model (e.g. SV51 203 VND or SV28 flat 443 VND), use default/min directly
        if not supports_duration:
            return _parse_float(pricing.get("default_price")) or _parse_float(pricing.get("min_price"))
        if base_5s:
            return round(min(base_5s) * 2.0, 2)

    return _parse_float(pricing.get("default_price")) or _parse_float(pricing.get("min_price"))


def _normalize_supported_resolutions(params: list[dict[str, Any]]) -> list[str]:
    res_param = next((p for p in params if p.get("name") == "resolution"), None)
    if res_param:
        opts = [str(v) for v in _extract_option_values(res_param) if v]
        if opts:
            return opts
    up_param = next((p for p in params if p.get("name") == "upscale4k"), None)
    if up_param:
        mapped: list[str] = []
        up_map = {
            "goc": "720p",
            "1080p": "1080p-upscale",
            "2k": "2k-upscale",
            "2k-sv58": "2k-sv58-upscale",
            "4k": "4k-upscale",
            "4k-sv58": "4k-sv58-upscale",
        }
        for v in _extract_option_values(up_param):
            sv = str(v).strip().lower()
            mapped.append(up_map.get(sv, sv))
        if mapped:
            return mapped
    return ["720p"]


def _build_duration_summary(
    *,
    supports_duration: bool,
    is_continuous: bool,
    duration_min: int | None,
    duration_max: int | None,
    duration_options: list[int],
    display_name: str,
    description: str,
) -> str:
    if not supports_duration:
        text = f"{display_name} {description}".lower()
        m_max = re.search(r"tối\s*đa\s*(\d+)\s*(?:s|giây)", text)
        if m_max:
            return f"Trọn gói tối đa {m_max.group(1)}s"
        m_range = re.search(r"(\d+)\s*[-–]\s*(\d+)\s*(?:s|giây)", text)
        if m_range:
            return f"Trọn gói {m_range.group(1)}–{m_range.group(2)}s"
        m_fixed = re.search(r"dài\s*(\d+)\s*(?:s|giây)", text)
        if m_fixed:
            return f"Cố định {m_fixed.group(1)}s"
        return "Cố định theo server"

    if is_continuous and duration_min is not None and duration_max is not None:
        return f"{duration_min}–{duration_max}s"

    if duration_options:
        if len(duration_options) <= 7:
            return "/".join(f"{d}s" for d in duration_options)
        # Compress contiguous runs, e.g. [5,6,7,8,9,10,15,20,30,40,50,60] -> "5–10s, 15/20/30/40/50/60s"
        runs: list[tuple[int, int]] = []
        start = prev = duration_options[0]
        for val in duration_options[1:]:
            if val == prev + 1:
                prev = val
            else:
                runs.append((start, prev))
                start = prev = val
        runs.append((start, prev))
        parts = [f"{a}–{b}s" if b - a >= 2 else (f"{a}s, {b}s" if b > a else f"{a}s") for a, b in runs]
        return ", ".join(parts)

    if duration_min is not None and duration_max is not None:
        return f"{duration_min}–{duration_max}s"
    return "4–60s"


def _parse_catalog_model_to_server(entry: dict[str, Any]) -> DopieServerInfo | None:
    model_id = str(entry.get("id") or entry.get("model_id") or "").strip()
    server_id = str(entry.get("server_id") or "").strip()
    if not model_id or not server_id:
        return None

    params = entry.get("params") if isinstance(entry.get("params"), list) else []
    params_clean = [p for p in params if isinstance(p, dict)]

    # Duration metadata
    dur_param = next(
        (p for p in params_clean if p.get("name") in ("duration", "p_duration")),
        None,
    )
    supports_duration = dur_param is not None
    duration_is_continuous = False
    duration_min: int | None = None
    duration_max: int | None = None
    duration_options: list[int] = []
    if dur_param is not None:
        if dur_param.get("type") == "integer":
            duration_is_continuous = True
            duration_min = _parse_int(dur_param.get("min")) or 4
            duration_max = _parse_int(dur_param.get("max")) or 30
        else:
            raw_opts = _extract_option_values(dur_param)
            parsed_opts = sorted({v for v in (_parse_int(o) for o in raw_opts) if v is not None})
            duration_options = parsed_opts
            if parsed_opts:
                duration_min = parsed_opts[0]
                duration_max = parsed_opts[-1]
                duration_is_continuous = (
                    len(parsed_opts) >= 3
                    and len(parsed_opts) == (duration_max - duration_min + 1)
                )

    # Aspect ratio metadata
    ar_param = next(
        (p for p in params_clean if p.get("name") in ("aspect_ratio", "p_aspect_ratio")),
        None,
    )
    supported_ar: list[str] = []
    if ar_param is not None:
        supported_ar = [
            str(v)
            for v in _extract_option_values(ar_param)
            if str(v) in VALID_ASPECT_RATIOS
        ]
    if not supported_ar:
        supported_ar = ["9:16", "16:9", "1:1"]

    # Prompt max length
    prompt_param = next((p for p in params_clean if p.get("name") == "prompt"), None)
    max_prompt_len = _parse_int((prompt_param or {}).get("max")) or 10000

    pricing = entry.get("pricing") if isinstance(entry.get("pricing"), dict) else {}
    min_price = _parse_float(pricing.get("min_price"))
    default_price = _parse_float(pricing.get("default_price"))
    max_price = _parse_float(pricing.get("max_price"))
    price_10s = _extract_price_for_10s(pricing, supports_duration=supports_duration)
    currency = str(pricing.get("currency") or "VND")

    queue = entry.get("queue") if isinstance(entry.get("queue"), dict) else {}
    eta = _parse_int(entry.get("eta_seconds"))

    srv_name = str(entry.get("server_name") or server_id.upper()).strip()
    disp_name = str(entry.get("display_name") or entry.get("name") or f"{srv_name} - {model_id}").strip()
    desc_text = str(entry.get("description") or "").strip()
    dur_summary = _build_duration_summary(
        supports_duration=supports_duration,
        is_continuous=duration_is_continuous,
        duration_min=duration_min,
        duration_max=duration_max,
        duration_options=duration_options,
        display_name=disp_name,
        description=desc_text,
    )

    return DopieServerInfo(
        server_id=server_id,
        model_id=model_id,
        server_name=srv_name,
        display_name=disp_name,
        status=str(entry.get("server_status") or entry.get("status") or "unknown").strip(),
        enabled=bool(entry.get("enabled", True)),
        maintenance=bool(entry.get("maintenance", False)),
        min_price=min_price,
        default_price=default_price,
        price_10s=price_10s,
        max_price=max_price,
        currency=currency,
        supports_duration=supports_duration,
        duration_is_continuous=duration_is_continuous,
        duration_min=duration_min,
        duration_max=duration_max,
        duration_options=duration_options,
        duration_summary=dur_summary,
        supported_resolutions=_normalize_supported_resolutions(params_clean),
        supported_aspect_ratios=supported_ar,
        max_prompt_length=max_prompt_len,
        queue_processing=int(queue.get("processing") or 0),
        queue_waiting=int(queue.get("waiting") or 0),
        eta_seconds=eta,
        params_schema=params_clean,
    )


def _is_muse2_video_catalog_entry(entry: dict[str, Any]) -> bool:
    if not isinstance(entry, dict):
        return False
    if str(entry.get("type") or "").strip().lower() != "video":
        return False
    gid = str(entry.get("group_id") or "").strip().lower()
    dname = str(entry.get("display_name") or entry.get("name") or "").strip().lower()
    if gid == "muse-video-2.0":
        return True
    if "muse" in gid and ("muse video 2" in dname or "muse 2" in dname):
        return True
    return False


def _sort_muse2_servers_optimal(servers: list[DopieServerInfo]) -> list[DopieServerInfo]:
    """Rank healthy servers first, then cheapest 10s price, then cheapest min_price."""
    ranked = sorted(
        servers,
        key=lambda s: (
            0 if s.is_healthy else 1,
            s.price_10s if s.price_10s is not None else (s.default_price if s.default_price is not None else (s.min_price if s.min_price is not None else 9999999.0)),
            s.min_price if s.min_price is not None else 9999999.0,
            0 if "9:16" in s.supported_aspect_ratios else 1,
            0 if s.supports_duration else 1,
            s.server_id,
            s.model_id,
        ),
    )
    for idx, s in enumerate(ranked):
        s.is_recommended = idx == 0 and s.is_healthy
    return ranked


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

    # Strict flat JSON schema for Dopie muse-2 (SV60) fallback
    return {
        "model": "muse-2",
        "server_id": srv_val,
        "prompt": clean_prompt,
        "mode": "create",
        "resolution": res_val,
        "aspect_ratio": ar_val,
        "duration": dur_val,
    }


def _param_is_active(param: dict[str, Any], current_payload: dict[str, Any]) -> bool:
    cond = param.get("only_if")
    if not isinstance(cond, dict):
        return True
    dep_name = cond.get("param")
    allowed = cond.get("in")
    if dep_name and isinstance(allowed, list):
        return current_payload.get(dep_name) in allowed
    return True


def _map_resolution_for_param(requested: str, param_name: str, options: list[Any], default: Any) -> Any:
    req = (requested or "720p").strip().lower()
    str_opts = [str(o) for o in options]
    lower_map = {str(o).lower(): o for o in options}

    if param_name == "upscale4k":
        alias_map = {
            "720p": "goc",
            "goc": "goc",
            "1080p": "1080p",
            "1080p-upscale": "1080p",
            "2k": "2k",
            "2k-upscale": "2k",
            "2k-sv58": "2k-sv58",
            "2k-sv58-upscale": "2k-sv58",
            "4k": "4k",
            "4k-upscale": "4k",
            "4k-sv58": "4k-sv58",
            "4k-sv58-upscale": "4k-sv58",
        }
        cand = alias_map.get(req, "goc")
        if cand in lower_map:
            return lower_map[cand]
        return default if default is not None else (options[0] if options else "goc")

    # Standard `resolution` param
    if req in lower_map:
        return lower_map[req]
    # Try stripping or adding `-upscale`
    alt_candidates = [
        req.removesuffix("-upscale"),
        f"{req}-upscale" if not req.endswith("-upscale") else req,
        req.replace("-sv58-upscale", ""),
    ]
    for cand in alt_candidates:
        if cand in lower_map:
            return lower_map[cand]
    if default is not None and str(default) in str_opts:
        return default
    return options[0] if options else "720p"


def build_muse2_payload_for_spec(
    spec: DopieServerInfo | None,
    *,
    prompt: str,
    resolution: str = "720p",
    aspect_ratio: str = "9:16",
    duration: int = 10,
    server_id: str = "auto",
) -> dict[str, Any]:
    """Schema-driven payload builder that adapts cleanly to any Dopie Muse Video 2 server."""
    if spec is None or not spec.params_schema:
        return build_muse2_payload(
            prompt=prompt,
            resolution=resolution,
            aspect_ratio=aspect_ratio,
            duration=duration,
            server_id=server_id,
        )

    clean_prompt = (prompt or "").strip()
    if not clean_prompt:
        raise DopieApiError("Prompt tạo video không được để trống.", status_code=400)

    payload: dict[str, Any] = {
        "model": spec.model_id,
        "server_id": spec.server_id or server_id or "auto",
    }

    # Step 1: resolve mode / video_mode first because other params depend on `only_if`
    for p in spec.params_schema:
        pname = str(p.get("name") or "")
        if pname == "mode":
            opts = _extract_option_values(p)
            chosen_mode = None
            for preferred in ("t2v", "create", "auto", "ref"):
                if preferred in opts:
                    chosen_mode = preferred
                    break
            if chosen_mode is None:
                chosen_mode = p.get("default") if p.get("default") is not None else (opts[0] if opts else "t2v")
            payload["mode"] = chosen_mode
        elif pname == "video_mode":
            opts = _extract_option_values(p)
            payload["video_mode"] = (
                "auto"
                if "auto" in opts
                else (p.get("default") if p.get("default") is not None else (opts[0] if opts else "auto"))
            )

    # Step 2: populate remaining active text-to-video params
    req_dur = max(1, min(60, int(duration or 10)))
    req_ar = (aspect_ratio or "9:16").strip()

    for p in spec.params_schema:
        pname = str(p.get("name") or "")
        ptype = str(p.get("type") or "")
        if not pname or pname in ("mode", "video_mode"):
            continue
        if ptype == "file_url":
            continue
        if not _param_is_active(p, payload):
            continue

        opts = _extract_option_values(p)
        default_val = p.get("default")

        if pname == "prompt":
            max_len = _parse_int(p.get("max")) or 10000
            payload["prompt"] = clean_prompt[:max_len]
        elif pname in ("aspect_ratio", "p_aspect_ratio"):
            if req_ar in opts:
                payload[pname] = req_ar
            elif "9:16" in opts:
                payload[pname] = "9:16"
            elif default_val is not None:
                payload[pname] = default_val
            elif opts:
                payload[pname] = opts[0]
        elif pname in ("duration", "p_duration"):
            if ptype == "integer":
                d_min = _parse_int(p.get("min")) or 1
                d_max = _parse_int(p.get("max")) or 60
                payload[pname] = max(d_min, min(d_max, req_dur))
            elif opts:
                # Snap to closest numeric option, preserving exact wire type (usually str)
                scored = []
                for o in opts:
                    n = _parse_int(o)
                    if n is not None:
                        scored.append((abs(n - req_dur), n, o))
                if scored:
                    scored.sort(key=lambda x: (x[0], x[1]))
                    payload[pname] = scored[0][2]
                else:
                    payload[pname] = default_val if default_val is not None else opts[0]
            else:
                payload[pname] = req_dur
        elif pname in ("resolution", "upscale4k"):
            payload[pname] = _map_resolution_for_param(resolution, pname, opts, default_val)
        elif p.get("required"):
            if default_val is not None:
                payload[pname] = default_val
            elif opts:
                payload[pname] = opts[0]

    if "prompt" not in payload:
        payload["prompt"] = clean_prompt[: spec.max_prompt_length]

    return payload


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


def clear_dopie_catalog_cache() -> None:
    _catalog_cache.clear()


class DopieClient:
    """Async client for https://dopie.ai.vn/api supporting all Muse Video 2 servers."""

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

    async def get_muse2_servers(self, *, force_refresh: bool = False) -> DopieModelsServersResult:
        """Fetch ALL Muse Video 2 servers from GET /v1/models, ranked cheapest & healthy first."""
        now = time.monotonic()
        cached = _catalog_cache.get(self.base_url)
        if not force_refresh and cached is not None and (now - cached[0]) < _CATALOG_CACHE_TTL_SECONDS:
            return cached[1]

        servers: list[DopieServerInfo] = []
        seen_model_ids: set[str] = set()

        try:
            data = await self._request_json("GET", "/v1/models")
            raw_models = data.get("models")
            if not isinstance(raw_models, list):
                raw_models = data.get("data") if isinstance(data.get("data"), list) else []
            for entry in raw_models:
                if not _is_muse2_video_catalog_entry(entry):
                    continue
                parsed = _parse_catalog_model_to_server(entry)
                if parsed is None or parsed.model_id in seen_model_ids:
                    continue
                seen_model_ids.add(parsed.model_id)
                servers.append(parsed)
        except Exception:
            servers = []

        # Fallback to /v1/models/muse-2/servers if catalog endpoint returned nothing
        if not servers:
            return await self.get_model_servers("muse-2")

        ranked = _sort_muse2_servers_optimal(servers)
        rec = next((s for s in ranked if s.is_healthy), ranked[0] if ranked else None)
        result = DopieModelsServersResult(
            recommended_model_id=rec.model_id if rec else None,
            recommended_server_id=rec.server_id if rec else None,
            servers=ranked,
        )
        _catalog_cache[self.base_url] = (now, result)
        return result

    async def get_model_servers(self, model: str = "muse-2") -> DopieModelsServersResult:
        """Legacy per-model servers endpoint; delegates to full Muse 2 catalog when model is 'muse-2' or 'auto'."""
        if model in ("auto", "muse-2-all"):
            return await self.get_muse2_servers()
        data = await self._request_json("GET", f"/v1/models/{model}/servers")
        recommended = data.get("recommended_server_id")
        recommended_model = data.get("recommended_model_id") or model
        raw_servers = data.get("servers")
        if not isinstance(raw_servers, list):
            raw_servers = data.get("data") if isinstance(data.get("data"), list) else []

        servers: list[DopieServerInfo] = []
        for entry in raw_servers:
            if not isinstance(entry, dict):
                continue
            parsed = _parse_catalog_model_to_server(
                {**entry, "id": entry.get("model_id") or entry.get("id") or model}
            )
            if parsed is not None:
                servers.append(parsed)
        ranked = _sort_muse2_servers_optimal(servers)
        return DopieModelsServersResult(
            recommended_model_id=str(recommended_model) if recommended_model else None,
            recommended_server_id=str(recommended) if recommended else (ranked[0].server_id if ranked else None),
            servers=ranked,
        )

    async def _resolve_target_specs(
        self,
        *,
        model: str = "auto",
        server_id: str = "auto",
    ) -> list[DopieServerInfo]:
        """Resolve ordered candidate server specs (cheapest healthy first for 'auto', or pinned spec)."""
        catalog = await self.get_muse2_servers()
        servers = catalog.servers
        if not servers:
            return []

        req_model = (model or "auto").strip()
        req_server = (server_id or "auto").strip().lower()

        # Explicit model_id selected (and not "auto")
        if req_model and req_model.lower() != "auto":
            exact = [
                s
                for s in servers
                if s.model_id == req_model
                and (req_server == "auto" or s.server_id.lower() == req_server)
            ]
            if exact:
                return exact
            by_model = [s for s in servers if s.model_id == req_model]
            if by_model:
                return by_model

        # Specific server_id requested with model="auto" -> pick cheapest healthy on that server
        if req_server and req_server != "auto":
            on_srv = [s for s in servers if s.server_id.lower() == req_server]
            if on_srv:
                return on_srv

        # Default "auto": all healthy servers ordered cheapest-first (enables automatic failover!)
        healthy = [s for s in servers if s.is_healthy]
        return healthy or servers

    async def estimate_muse2(
        self,
        *,
        prompt: str,
        model: str = "auto",
        resolution: str = "720p",
        aspect_ratio: str = "9:16",
        duration: int = 10,
        server_id: str = "auto",
    ) -> DopieEstimateResult:
        if not self.api_key:
            raise DopieApiError("Chưa cấu hình Dopie API Key.", status_code=401)

        candidates = await self._resolve_target_specs(model=model, server_id=server_id)
        chosen = candidates[0] if candidates else None
        body = build_muse2_payload_for_spec(
            chosen,
            prompt=prompt,
            resolution=resolution,
            aspect_ratio=aspect_ratio,
            duration=duration,
            server_id=server_id,
        )
        data = await self._request_json("POST", "/v1/generations/estimate", json_body=body)
        return DopieEstimateResult(
            model=str(data.get("model") or (chosen.model_id if chosen else model)),
            server_id=str(data.get("server_id") or (chosen.server_id if chosen else "") or "") or None,
            server_name=str(
                data.get("server_name")
                or (chosen.display_name if chosen else "")
                or ""
            ) or None,
            cost=_parse_float(data.get("cost")) or 0.0,
            original_cost=_parse_float(data.get("original_cost")) or _parse_float(data.get("cost")) or 0.0,
            discount_percent=_parse_float(data.get("discount_percent")) or 0.0,
            currency=str(data.get("currency") or "VND"),
        )

    async def create_muse2_generation(
        self,
        *,
        prompt: str,
        model: str = "auto",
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

        candidates = await self._resolve_target_specs(model=model, server_id=server_id)
        is_auto = (model or "auto").strip().lower() == "auto" and (server_id or "auto").strip().lower() == "auto"
        max_attempts = min(3, len(candidates)) if is_auto and candidates else 1

        last_exc: DopieApiError | None = None
        for idx in range(max_attempts):
            spec = candidates[idx] if idx < len(candidates) else None
            body = build_muse2_payload_for_spec(
                spec,
                prompt=prompt,
                resolution=resolution,
                aspect_ratio=aspect_ratio,
                duration=duration,
                server_id=server_id,
            )
            eff_idem = (
                f"{idempotency_key}-fb{idx}"
                if (idempotency_key and idx > 0)
                else idempotency_key
            )
            extra_headers = {"Idempotency-Key": eff_idem} if eff_idem else None
            try:
                data = await self._request_json(
                    "POST",
                    "/v1/generations",
                    json_body=body,
                    extra_headers=extra_headers,
                )
                return _parse_generation_payload(data)
            except DopieApiError as exc:
                last_exc = exc
                # Auto failover to next cheapest healthy Muse 2 server if current server is under maintenance / unavailable
                if is_auto and exc.status_code in (409, 502, 503) and (idx + 1) < max_attempts:
                    continue
                # Legacy single-model server_maintenance fallback if healthy_servers provided
                if (
                    exc.status_code == 409
                    and exc.code == "server_maintenance"
                    and exc.healthy_servers
                    and server_id.lower() == "auto"
                ):
                    body["server_id"] = exc.healthy_servers[0]
                    data = await self._request_json(
                        "POST",
                        "/v1/generations",
                        json_body=body,
                        extra_headers=extra_headers,
                    )
                    return _parse_generation_payload(data)
                raise

        assert last_exc is not None
        raise last_exc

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
