from sqlalchemy.orm import Session

from app.core.security import decrypt_secret, encrypt_secret, mask_secret
from app.modules.studio import service as studio_service
from app.modules.studio.dopie_client import (
    DEFAULT_DOPIE_BASE_URL,
    DopieApiError,
    get_dopie_client,
)
from app.modules.studio.schemas import (
    AiVideoSettingsOut,
    AiVideoSettingsUpdate,
    DopieEstimateOut,
    DopieEstimateRequest,
    DopieServerStatusItemOut,
    DopieStatusOut,
    TtdSessionStatusOut,
)
from app.modules.studio.ttd_ripper_client import (
    DEFAULT_TTD_RIPPER_URL,
    get_ttd_session_status,
)


def get_decrypted_dopie_api_key(db: Session) -> str:
    row = studio_service.ensure_studio_settings(db)
    raw = getattr(row, "dopie_api_key", None)
    if not raw:
        return ""
    try:
        return decrypt_secret(raw).strip()
    except Exception:
        return str(raw).strip()


def get_ai_video_settings(db: Session) -> AiVideoSettingsOut:
    row = studio_service.ensure_studio_settings(db)
    plain_key = get_decrypted_dopie_api_key(db)
    raw_model = (getattr(row, "dopie_default_model", None) or "auto").strip()
    raw_server = (getattr(row, "dopie_default_server_id", None) or "auto").strip()
    # Upgrade legacy default ("muse-2" + "auto") transparently to optimal cheapest auto-selection ("auto")
    if raw_model == "muse-2" and raw_server.lower() == "auto":
        effective_model = "auto"
    else:
        effective_model = raw_model or "auto"
    return AiVideoSettingsOut(
        has_dopie_api_key=bool(plain_key),
        dopie_api_key_masked=mask_secret(plain_key) if plain_key else None,
        dopie_base_url=(getattr(row, "dopie_base_url", None) or DEFAULT_DOPIE_BASE_URL).strip(),
        dopie_default_model=effective_model,
        dopie_default_server_id=raw_server or "auto",
        dopie_default_resolution=(getattr(row, "dopie_default_resolution", None) or "720p"),
        dopie_default_aspect_ratio=(getattr(row, "dopie_default_aspect_ratio", None) or "9:16"),  # type: ignore[arg-type]
        dopie_default_duration=int(getattr(row, "dopie_default_duration", 10) or 10),
        dopie_default_videos_per_prompt=int(
            getattr(row, "dopie_default_videos_per_prompt", 1) or 1
        ),
        ttd_ripper_url=(getattr(row, "ttd_ripper_url", None) or DEFAULT_TTD_RIPPER_URL).strip(),
    )


def update_ai_video_settings(db: Session, payload: AiVideoSettingsUpdate) -> AiVideoSettingsOut:
    row = studio_service.ensure_studio_settings(db)
    if payload.clear_dopie_api_key:
        row.dopie_api_key = None
    elif payload.dopie_api_key is not None and payload.dopie_api_key.strip():
        row.dopie_api_key = encrypt_secret(payload.dopie_api_key.strip())

    if payload.dopie_base_url is not None and payload.dopie_base_url.strip():
        row.dopie_base_url = payload.dopie_base_url.strip().rstrip("/")
    if payload.dopie_default_model is not None and payload.dopie_default_model.strip():
        row.dopie_default_model = payload.dopie_default_model.strip()
    if payload.dopie_default_server_id is not None and payload.dopie_default_server_id.strip():
        row.dopie_default_server_id = payload.dopie_default_server_id.strip()
    if payload.dopie_default_resolution is not None and payload.dopie_default_resolution.strip():
        row.dopie_default_resolution = payload.dopie_default_resolution.strip()
    if payload.dopie_default_aspect_ratio is not None:
        row.dopie_default_aspect_ratio = payload.dopie_default_aspect_ratio
    if payload.dopie_default_duration is not None:
        row.dopie_default_duration = max(1, min(60, int(payload.dopie_default_duration)))
    if payload.dopie_default_videos_per_prompt is not None:
        row.dopie_default_videos_per_prompt = max(
            1, min(10, int(payload.dopie_default_videos_per_prompt))
        )
    if payload.ttd_ripper_url is not None and payload.ttd_ripper_url.strip():
        row.ttd_ripper_url = payload.ttd_ripper_url.strip()

    db.commit()
    db.refresh(row)
    return get_ai_video_settings(db)


async def fetch_dopie_status(db: Session, *, force_refresh: bool = False) -> DopieStatusOut:
    cfg = get_ai_video_settings(db)
    api_key = get_decrypted_dopie_api_key(db)
    client = get_dopie_client(api_key, base_url=cfg.dopie_base_url)

    servers_out: list[DopieServerStatusItemOut] = []
    recommended_model: str | None = None
    recommended_server: str | None = None
    healthy_count = 0
    try:
        if hasattr(client, "get_muse2_servers"):
            srv_res = await client.get_muse2_servers(force_refresh=force_refresh)
        else:
            srv_res = await client.get_model_servers("muse-2")
        recommended_model = getattr(srv_res, "recommended_model_id", None)
        recommended_server = srv_res.recommended_server_id
        for s in srv_res.servers:
            if getattr(s, "is_healthy", s.status.lower() in ("healthy", "online", "active")):
                healthy_count += 1
            servers_out.append(
                DopieServerStatusItemOut(
                    model_id=getattr(s, "model_id", "muse-2") or "muse-2",
                    server_id=s.server_id,
                    server_name=s.server_name,
                    display_name=getattr(s, "display_name", "") or f"{s.server_name} - {getattr(s, 'model_id', 'muse-2')}",
                    status=s.status,
                    enabled=bool(getattr(s, "enabled", True)),
                    maintenance=bool(getattr(s, "maintenance", False)),
                    min_price=getattr(s, "min_price", None),
                    default_price=getattr(s, "default_price", None),
                    price_10s=getattr(s, "price_10s", None),
                    max_price=getattr(s, "max_price", None),
                    currency=getattr(s, "currency", "VND") or "VND",
                    supports_duration=bool(getattr(s, "supports_duration", True)),
                    duration_is_continuous=bool(getattr(s, "duration_is_continuous", True)),
                    duration_min=getattr(s, "duration_min", None),
                    duration_max=getattr(s, "duration_max", None),
                    duration_options=list(getattr(s, "duration_options", []) or []),
                    duration_summary=str(getattr(s, "duration_summary", "") or "4–60s"),
                    supported_resolutions=list(getattr(s, "supported_resolutions", []) or ["720p"]),
                    supported_aspect_ratios=list(getattr(s, "supported_aspect_ratios", []) or ["9:16", "16:9", "1:1"]),
                    max_prompt_length=int(getattr(s, "max_prompt_length", 10000) or 10000),
                    is_recommended=bool(getattr(s, "is_recommended", False)),
                    queue_processing=s.queue_processing,
                    queue_waiting=s.queue_waiting,
                    eta_seconds=s.eta_seconds,
                )
            )
    except Exception:
        pass

    if not api_key:
        return DopieStatusOut(
            configured=False,
            connected=False,
            recommended_model_id=recommended_model,
            recommended_server_id=recommended_server,
            healthy_servers_count=healthy_count,
            total_servers_count=len(servers_out),
            servers=servers_out,
            message="Chưa nhập Dopie API Key. Hãy tạo key tại dopie.ai.vn/api-keys và dán vào đây.",
        )

    try:
        credits_info = await client.get_account_credits()
        return DopieStatusOut(
            configured=True,
            connected=True,
            balance=credits_info.balance,
            currency=credits_info.currency,
            discount_percent=credits_info.discount_percent,
            concurrency=credits_info.concurrency,
            recommended_model_id=recommended_model,
            recommended_server_id=recommended_server,
            healthy_servers_count=healthy_count,
            total_servers_count=len(servers_out),
            servers=servers_out,
            message="Kết nối Dopie AI thành công.",
        )
    except DopieApiError as exc:
        return DopieStatusOut(
            configured=True,
            connected=False,
            recommended_model_id=recommended_model,
            recommended_server_id=recommended_server,
            healthy_servers_count=healthy_count,
            total_servers_count=len(servers_out),
            servers=servers_out,
            message=str(exc),
        )


async def estimate_dopie_cost(
    db: Session, payload: DopieEstimateRequest
) -> DopieEstimateOut:
    cfg = get_ai_video_settings(db)
    api_key = get_decrypted_dopie_api_key(db)
    total_videos = max(1, payload.reels_count * payload.config.videos_per_prompt)
    if not api_key:
        return DopieEstimateOut(
            model=payload.config.model,
            total_videos=total_videos,
            message="Chưa cấu hình Dopie API Key để ước tính chi phí.",
        )

    client = get_dopie_client(api_key, base_url=cfg.dopie_base_url)
    est = await client.estimate_muse2(
        prompt=payload.sample_prompt,
        model=payload.config.model,
        resolution=payload.config.resolution,
        aspect_ratio=payload.config.aspect_ratio,
        duration=payload.config.duration,
        server_id=payload.config.server_id,
    )
    balance: float | None = None
    try:
        credits_info = await client.get_account_credits()
        balance = credits_info.balance
    except Exception:
        pass

    total_cost = round(est.cost * total_videos, 2)
    sufficient = (balance >= total_cost) if balance is not None else None
    return DopieEstimateOut(
        model=est.model,
        server_id=est.server_id,
        server_name=est.server_name,
        cost_per_video=est.cost,
        original_cost_per_video=est.original_cost,
        discount_percent=est.discount_percent,
        currency=est.currency,
        total_videos=total_videos,
        total_estimated_cost=total_cost,
        balance=balance,
        sufficient_balance=sufficient,
        message="Đã ước tính chi phí từ Dopie AI.",
    )


async def fetch_ttd_status(db: Session) -> TtdSessionStatusOut:
    cfg = get_ai_video_settings(db)
    info = await get_ttd_session_status(ripper_url=cfg.ttd_ripper_url)
    return TtdSessionStatusOut(
        bridge_connected=info.bridge_connected,
        logged_in=info.logged_in,
        cookie_count=info.cookie_count,
        ripper_url=info.ripper_url,
        message=info.message,
    )
