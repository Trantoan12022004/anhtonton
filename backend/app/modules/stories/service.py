import asyncio
import json
from pathlib import Path
import re
import secrets
from typing import Any
from urllib.parse import urlparse
from fastapi import HTTPException, status
from sqlalchemy import desc, or_, select
from sqlalchemy.orm import Session, selectinload, sessionmaker

from app.core.config import get_settings
from app.core.database import SessionLocal
from app.core.error_guidance import is_user_cancelled_message
from app.core.security import decrypt_secret, encrypt_secret, mask_secret
from app.modules.stories.cms_client import (
    CMS_MAX_FIELD_LEN,
    CMS_MAX_SEARCH_LEN,
    CmsApiClient,
    CmsApiError,
    build_chapter_batch_html,
    build_seo_metadata,
    build_suffixed_slug,
    choose_unique_series_name_and_slug,
    classify_cms_collision,
    clean_bearer_token,
    normalize_api_base_url,
    truncate_cms_text,
)
from app.modules.stories.parsers import slugify
from app.modules.stories.sheets_issues_client import IssueSheetClient, IssueSheetError
from app.modules.stories.feji_admin_client import (
    FejiAdminClient,
    get_feji_admin_client,
    normalize_feji_origin,
)
from app.modules.stories.ttc_cms_client import (
    TtcCmsClient,
    build_ttc_cms_body,
    get_ttc_cms_client,
    normalize_site_origin,
)
from app.modules.stories.ttc_studio_client import TtcStudioClient, get_ttc_studio_client
from app.modules.stories.models import (
    ScrapedStory,
    StoryChapter,
    StoryCmsConfig,
    StorySiteIssue,
    StorySiteProfile,
    utcnow,
)
from app.modules.stories.schemas import (
    CmsCategoryOut,
    CmsMetadataOut,
    CmsSeriesOut,
    CmsTagOut,
    CmsTargetSiteOut,
    IssueSheetConfigOut,
    IssueSheetConfigUpdate,
    SiteProfileOut,
    StoryChapterOut,
    StoryConfigOut,
    StoryConfigUpdate,
    StoryDetailOut,
    StoryElementOut,
    StoryPublishRequest,
    StoryPublishResultOut,
    StoryScrapeAndPublishOut,
    StoryScrapeAndPublishRequest,
    StoryScrapeRequest,
    StorySiteIssueCreate,
    StorySiteIssueListOut,
    StorySiteIssueOut,
    StorySiteIssueStatsOut,
    StorySiteIssueUpdate,
    StorySummaryOut,
    StoryUnpublishOut,
)
from app.modules.stories.scraper import StoryFetchError, StoryHttpFetcher, scrape_full_story

_cancel_events: dict[int, asyncio.Event] = {}


def ensure_story_config(db: Session) -> StoryCmsConfig:
    cfg = db.execute(select(StoryCmsConfig).where(StoryCmsConfig.id == 1)).scalar_one_or_none()
    if cfg is None:
        default_dir = str(get_settings().resolved_story_dir)
        cfg = StoryCmsConfig(
            id=1,
            api_base_url="https://vmteasyaz.feji.io/api",
            website_domain="vmteasyaz.feji.io",
            story_output_dir=default_dir,
            ai_enabled=False,
            auto_download_images=True,
            auto_translate_en=True,
        )
        db.add(cfg)
        db.commit()
        db.refresh(cfg)
    Path(cfg.story_output_dir).mkdir(parents=True, exist_ok=True)
    return cfg


def _loads_json(raw: str | None, fallback: Any) -> Any:
    if not raw:
        return fallback
    try:
        return json.loads(raw)
    except json.JSONDecodeError:
        return fallback


def get_config_out(db: Session) -> StoryConfigOut:
    cfg = ensure_story_config(db)
    provider = cfg.cms_provider if cfg.cms_provider in ("feji", "ttc_cms", "ttc_studio") else "feji"
    feji_mode = cfg.feji_auth_mode if cfg.feji_auth_mode in ("token", "login") else "token"
    pub_status = cfg.cms_publish_status if cfg.cms_publish_status in ("published", "draft") else "published"
    ch_mode = (
        cfg.cms_studio_chapter_mode
        if cfg.cms_studio_chapter_mode in ("per_chapter_linked", "single_post")
        else "per_chapter_linked"
    )
    return StoryConfigOut(
        cms_provider=provider,  # type: ignore[arg-type]
        feji_auth_mode=feji_mode,  # type: ignore[arg-type]
        api_base_url=cfg.api_base_url,
        website_domain=cfg.website_domain,
        has_api_token=bool(cfg.encrypted_api_token),
        masked_api_token=cfg.masked_api_token,
        has_upload_token=bool(cfg.encrypted_upload_token),
        masked_upload_token=cfg.masked_upload_token,
        cms_login_email=cfg.cms_login_email,
        has_cms_password=bool(cfg.encrypted_cms_password),
        masked_cms_password=cfg.masked_cms_password,
        cms_target_site_id=cfg.cms_target_site_id,
        cms_publish_status=pub_status,  # type: ignore[arg-type]
        cms_studio_chapter_mode=ch_mode,  # type: ignore[arg-type]
        default_author=cfg.default_author,
        default_category_id=cfg.default_category_id,
        default_tag_ids=[int(x) for x in _loads_json(cfg.default_tag_ids_json, []) if str(x).isdigit()],
        story_output_dir=cfg.story_output_dir,
        auto_download_images=cfg.auto_download_images,
        auto_translate_en=cfg.auto_translate_en,
        default_max_chapters=cfg.default_max_chapters,
        updated_at=cfg.updated_at,
    )


def update_config(db: Session, payload: StoryConfigUpdate) -> StoryConfigOut:
    cfg = ensure_story_config(db)
    if payload.cms_provider is not None:
        cfg.cms_provider = payload.cms_provider
    if payload.feji_auth_mode is not None:
        cfg.feji_auth_mode = payload.feji_auth_mode

    active_provider = cfg.cms_provider if cfg.cms_provider in ("feji", "ttc_cms", "ttc_studio") else "feji"
    active_feji_mode = cfg.feji_auth_mode if cfg.feji_auth_mode in ("token", "login") else "token"
    uses_origin_url = active_provider in ("ttc_cms", "ttc_studio") or (
        active_provider == "feji" and active_feji_mode == "login"
    )
    if payload.api_base_url is not None:
        try:
            if active_provider == "feji" and active_feji_mode == "login":
                normalized = normalize_feji_origin(payload.api_base_url)
            elif active_provider in ("ttc_cms", "ttc_studio"):
                normalized = normalize_site_origin(payload.api_base_url)
            else:
                normalized = normalize_api_base_url(payload.api_base_url)
        except CmsApiError as exc:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=exc.message) from exc
        cfg.api_base_url = normalized
        if payload.website_domain is None and active_provider != "ttc_studio":
            cfg.website_domain = urlparse(normalized).netloc
    elif (payload.cms_provider is not None or payload.feji_auth_mode is not None) and cfg.api_base_url:
        try:
            if active_provider == "feji" and active_feji_mode == "login":
                cfg.api_base_url = normalize_feji_origin(cfg.api_base_url)
            elif uses_origin_url:
                cfg.api_base_url = normalize_site_origin(cfg.api_base_url)
            else:
                cfg.api_base_url = normalize_api_base_url(cfg.api_base_url)
        except CmsApiError:
            pass

    if payload.website_domain is not None:
        cfg.website_domain = payload.website_domain.strip() or None

    if payload.clear_api_token:
        cfg.encrypted_api_token = None
        cfg.masked_api_token = None
    elif payload.api_token is not None and payload.api_token.strip():
        cleaned = clean_bearer_token(payload.api_token)
        cfg.encrypted_api_token = encrypt_secret(cleaned)
        cfg.masked_api_token = mask_secret(cleaned)

    if payload.clear_upload_token:
        cfg.encrypted_upload_token = None
        cfg.masked_upload_token = None
    elif payload.upload_token is not None and payload.upload_token.strip():
        cleaned_u = clean_bearer_token(payload.upload_token)
        cfg.encrypted_upload_token = encrypt_secret(cleaned_u)
        cfg.masked_upload_token = mask_secret(cleaned_u)

    if payload.cms_login_email is not None:
        cfg.cms_login_email = payload.cms_login_email.strip() or None
    if payload.clear_cms_password:
        cfg.encrypted_cms_password = None
        cfg.masked_cms_password = None
    elif payload.cms_password is not None and payload.cms_password.strip():
        raw_pw = payload.cms_password.strip()
        cfg.encrypted_cms_password = encrypt_secret(raw_pw)
        cfg.masked_cms_password = mask_secret(raw_pw)

    if payload.cms_target_site_id is not None:
        cfg.cms_target_site_id = payload.cms_target_site_id.strip() or None
    if payload.cms_publish_status is not None:
        cfg.cms_publish_status = payload.cms_publish_status
    if payload.cms_studio_chapter_mode is not None:
        cfg.cms_studio_chapter_mode = payload.cms_studio_chapter_mode

    if payload.default_author is not None:
        cfg.default_author = payload.default_author.strip() or None
    if payload.clear_default_category:
        cfg.default_category_id = None
    elif payload.default_category_id is not None:
        cfg.default_category_id = payload.default_category_id
    if payload.default_tag_ids is not None:
        cfg.default_tag_ids_json = json.dumps(payload.default_tag_ids)

    if payload.story_output_dir is not None and payload.story_output_dir.strip():
        target = Path(payload.story_output_dir.strip()).resolve()
        try:
            target.mkdir(parents=True, exist_ok=True)
        except OSError as exc:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Không thể tạo thư mục '{target}': {exc}",
            ) from exc
        cfg.story_output_dir = str(target)

    if payload.auto_download_images is not None:
        cfg.auto_download_images = payload.auto_download_images
    if payload.auto_translate_en is not None:
        cfg.auto_translate_en = payload.auto_translate_en
    if payload.clear_default_max_chapters:
        cfg.default_max_chapters = None
    elif payload.default_max_chapters is not None:
        cfg.default_max_chapters = max(1, min(int(payload.default_max_chapters), 250))

    db.commit()
    db.refresh(cfg)
    return get_config_out(db)


async def connect_cms_metadata(
    db: Session,
    cms_client: CmsApiClient,
    ttc_cms_client: TtcCmsClient | None = None,
    ttc_studio_client: TtcStudioClient | None = None,
    feji_admin_client: FejiAdminClient | None = None,
) -> CmsMetadataOut:
    cfg = ensure_story_config(db)
    provider = cfg.cms_provider if cfg.cms_provider in ("feji", "ttc_cms", "ttc_studio") else "feji"
    feji_mode = cfg.feji_auth_mode if cfg.feji_auth_mode in ("token", "login") else "token"

    if provider == "ttc_cms":
        if not cfg.cms_login_email or not cfg.encrypted_cms_password:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Chưa nhập Email hoặc Mật khẩu đăng nhập TTC CMS Site con.",
            )
        password = decrypt_secret(cfg.encrypted_cms_password)
        client = ttc_cms_client or get_ttc_cms_client()
        try:
            meta = await client.fetch_metadata(cfg.api_base_url, cfg.cms_login_email, password)
        except CmsApiError as exc:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=exc.message) from exc
        return CmsMetadataOut(
            cms_provider="ttc_cms",
            api_base_url=cfg.api_base_url,
            categories=[
                CmsCategoryOut(id=int(c["id"]), name=str(c.get("name") or f"Cat {c['id']}"))
                for c in meta.get("categories") or []
                if c.get("id") is not None
            ],
        )

    if provider == "ttc_studio":
        if not cfg.cms_login_email or not cfg.encrypted_cms_password:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Chưa nhập Email hoặc Mật khẩu đăng nhập TTC Studio.",
            )
        password = decrypt_secret(cfg.encrypted_cms_password)
        client_st = ttc_studio_client or get_ttc_studio_client()
        try:
            meta = await client_st.fetch_metadata(
                cfg.api_base_url,
                cfg.cms_login_email,
                password,
                target_site_id=cfg.cms_target_site_id,
            )
        except CmsApiError as exc:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=exc.message) from exc

        sites_out = [
            CmsTargetSiteOut(
                id=str(s["id"]),
                name=str(s.get("name") or s["id"]),
                domain=s.get("domain"),
            )
            for s in meta.get("sites") or []
            if s.get("id")
        ]
        selected_site_id = meta.get("selected_site_id") or cfg.cms_target_site_id
        if selected_site_id:
            valid_ids = {s.id for s in sites_out}
            if not cfg.cms_target_site_id or (valid_ids and cfg.cms_target_site_id not in valid_ids):
                cfg.cms_target_site_id = str(selected_site_id)
            matched = next((s for s in sites_out if s.id == str(cfg.cms_target_site_id or selected_site_id)), None)
            if matched and matched.domain:
                cfg.website_domain = matched.domain
            db.commit()

        return CmsMetadataOut(
            cms_provider="ttc_studio",
            api_base_url=cfg.api_base_url,
            categories=[
                CmsCategoryOut(id=int(c["id"]), name=str(c.get("name") or f"Cat {c['id']}"))
                for c in meta.get("categories") or []
                if c.get("id") is not None
            ],
            sites=sites_out,
            selected_site_id=str(selected_site_id) if selected_site_id else None,
        )

    if provider == "feji" and feji_mode == "login":
        if not cfg.cms_login_email or not cfg.encrypted_cms_password:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Chưa nhập Tài khoản/Email hoặc Mật khẩu đăng nhập Site Feji (/admin).",
            )
        password = decrypt_secret(cfg.encrypted_cms_password)
        client_feji = feji_admin_client or get_feji_admin_client()
        try:
            meta = await client_feji.fetch_metadata(cfg.api_base_url, cfg.cms_login_email, password)
        except CmsApiError as exc:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=exc.message) from exc
        return CmsMetadataOut(
            cms_provider="feji",
            feji_auth_mode="login",
            api_base_url=cfg.api_base_url,
            categories=[
                CmsCategoryOut(id=int(c["id"]), name=str(c.get("name") or f"Cat {c['id']}"))
                for c in meta.get("categories") or []
                if c.get("id") is not None
            ],
            tags=[
                CmsTagOut(id=int(t["id"]), name=str(t.get("name") or f"Tag {t['id']}"))
                for t in meta.get("tags") or []
                if t.get("id") is not None
            ],
        )

    if not cfg.encrypted_api_token:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Chưa cấu hình CMS API Token. Hãy mở Cài đặt CMS và nhập Token trước.",
        )
    token = decrypt_secret(cfg.encrypted_api_token)
    try:
        meta = await cms_client.fetch_metadata(cfg.api_base_url, token, author=cfg.default_author)
    except CmsApiError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=exc.message) from exc

    return CmsMetadataOut(
        cms_provider="feji",
        feji_auth_mode="token",
        api_base_url=cfg.api_base_url,
        categories=[
            CmsCategoryOut(id=int(c["id"]), name=str(c.get("name") or f"Cat {c['id']}"))
            for c in meta["categories"]
            if c.get("id") is not None
        ],
        tags=[
            CmsTagOut(id=int(t["id"]), name=str(t.get("name") or f"Tag {t['id']}"))
            for t in meta["tags"]
            if t.get("id") is not None
        ],
        series=[
            CmsSeriesOut(
                id=int(s["id"]),
                name=str(s.get("name") or s.get("title") or f"Series {s['id']}"),
                slug=s.get("slug"),
                category_id=int(s["category_id"]) if s.get("category_id") is not None else None,
                thumb=s.get("thumb"),
            )
            for s in meta["series"]
            if s.get("id") is not None
        ],
    )


# --- Site Profiles ---


def list_site_profiles(db: Session) -> list[SiteProfileOut]:
    rows = db.execute(select(StorySiteProfile).order_by(desc(StorySiteProfile.updated_at))).scalars().all()
    return [
        SiteProfileOut(
            id=r.id,
            domain=r.domain,
            parser_type=r.parser_type,
            recipe=_loads_json(r.recipe_json, {}),
            learned_at=r.learned_at,
            updated_at=r.updated_at,
        )
        for r in rows
    ]


def delete_site_profile(db: Session, profile_id: int) -> None:
    row = db.execute(select(StorySiteProfile).where(StorySiteProfile.id == profile_id)).scalar_one_or_none()
    if row is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Không tìm thấy Site Profile.")
    db.delete(row)
    db.commit()


# --- Site Issues (Failed Scrapes & Missing Chapters Tracker) ---


def _normalize_issue_url(url: str) -> tuple[str, str]:
    cleaned = (url or "").strip()
    parsed = urlparse(cleaned)
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Link trang nguồn phải là URL HTTP/HTTPS hợp lệ.",
        )
    return cleaned, parsed.netloc.lower()


def _serialize_site_issue(issue: StorySiteIssue) -> StorySiteIssueOut:
    return StorySiteIssueOut(
        id=issue.id,
        domain=issue.domain,
        sample_url=issue.sample_url,
        issue_type=issue.issue_type,
        source_mode=issue.source_mode,
        story_id=issue.story_id,
        auto_item_id=issue.auto_item_id,
        story_title=issue.story_title,
        parser_used=issue.parser_used,
        scraped_chapters=issue.scraped_chapters,
        expected_chapters=issue.expected_chapters,
        error_message=issue.error_message,
        user_note=issue.user_note,
        occurrence_count=issue.occurrence_count,
        is_fixed=issue.is_fixed,
        fixed_at=issue.fixed_at,
        fix_note=issue.fix_note,
        first_seen_at=issue.first_seen_at,
        last_seen_at=issue.last_seen_at,
        created_at=issue.created_at,
        updated_at=issue.updated_at,
    )


def record_site_issue(
    db: Session,
    *,
    url: str,
    issue_type: str,
    source_mode: str = "manual",
    story_id: int | None = None,
    auto_item_id: int | None = None,
    story_title: str | None = None,
    parser_used: str | None = None,
    scraped_chapters: int | None = None,
    expected_chapters: int | None = None,
    error_message: str | None = None,
    user_note: str | None = None,
) -> StorySiteIssue:
    cleaned_url, domain = _normalize_issue_url(url)
    now = utcnow()
    clean_title = (story_title or "").strip()[:500] or None
    if clean_title in ("Đang phân tích truyện...", "Đang phân tích..."):
        clean_title = None
    clean_parser = (parser_used or "").strip()[:64] or None
    clean_error = (error_message or "").strip() or None
    clean_note = (user_note or "").strip() or None

    # Deduplicate against an existing UNFIXED issue for the same (domain, issue_type).
    # If previous issue was already marked fixed, create a new unfixed entry so regressions are tracked.
    existing = (
        db.execute(
            select(StorySiteIssue)
            .where(
                StorySiteIssue.domain == domain,
                StorySiteIssue.issue_type == issue_type,
                StorySiteIssue.is_fixed.is_(False),
            )
            .order_by(desc(StorySiteIssue.id))
        )
        .scalars()
        .first()
    )

    if existing is not None:
        existing.occurrence_count += 1
        existing.sample_url = cleaned_url
        existing.source_mode = source_mode
        existing.last_seen_at = now
        if story_id is not None:
            existing.story_id = story_id
        if auto_item_id is not None:
            existing.auto_item_id = auto_item_id
        if clean_title is not None:
            existing.story_title = clean_title
        if clean_parser is not None:
            existing.parser_used = clean_parser
        if scraped_chapters is not None:
            existing.scraped_chapters = scraped_chapters
        if expected_chapters is not None:
            existing.expected_chapters = expected_chapters
        if clean_error is not None:
            existing.error_message = clean_error
        if clean_note is not None:
            existing.user_note = clean_note
        db.commit()
        db.refresh(existing)
        return existing

    row = StorySiteIssue(
        domain=domain,
        sample_url=cleaned_url,
        issue_type=issue_type,
        source_mode=source_mode,
        story_id=story_id,
        auto_item_id=auto_item_id,
        story_title=clean_title,
        parser_used=clean_parser,
        scraped_chapters=scraped_chapters,
        expected_chapters=expected_chapters,
        error_message=clean_error,
        user_note=clean_note,
        occurrence_count=1,
        is_fixed=False,
        first_seen_at=now,
        last_seen_at=now,
    )
    db.add(row)
    db.commit()
    db.refresh(row)
    return row


def create_site_issue(db: Session, payload: StorySiteIssueCreate) -> StorySiteIssueOut:
    url = payload.url
    story_title = payload.story_title
    parser_used = payload.parser_used
    scraped_chapters = payload.scraped_chapters
    error_message = payload.error_message

    if payload.story_id is not None:
        story = db.execute(
            select(ScrapedStory).where(ScrapedStory.id == payload.story_id)
        ).scalar_one_or_none()
        if story is not None:
            url = url or story.source_url
            story_title = story_title or story.title
            parser_used = parser_used or story.parser_used
            if scraped_chapters is None:
                scraped_chapters = story.total_chapters
            error_message = error_message or story.error_message

    if is_user_cancelled_message(error_message):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Tiến trình này do người dùng chủ động dừng/hủy, không phải lỗi hệ thống nên không cần gửi báo lỗi.",
        )

    if not url:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Cần cung cấp URL trang nguồn hoặc story_id hợp lệ.",
        )

    row = record_site_issue(
        db,
        url=url,
        issue_type=payload.issue_type,
        source_mode=payload.source_mode,
        story_id=payload.story_id,
        auto_item_id=payload.auto_item_id,
        story_title=story_title,
        parser_used=parser_used,
        scraped_chapters=scraped_chapters,
        expected_chapters=payload.expected_chapters,
        error_message=error_message,
        user_note=payload.user_note,
    )
    return _serialize_site_issue(row)


def list_site_issues(
    db: Session,
    *,
    status_filter: str = "all",
    issue_type: str | None = None,
    source_mode: str | None = None,
    q: str | None = None,
) -> StorySiteIssueListOut:
    all_rows = db.execute(select(StorySiteIssue)).scalars().all()
    unfixed_rows = [r for r in all_rows if not r.is_fixed]
    stats = StorySiteIssueStatsOut(
        total=len(all_rows),
        unfixed=len(unfixed_rows),
        fixed=len(all_rows) - len(unfixed_rows),
        scrape_error_unfixed=sum(1 for r in unfixed_rows if r.issue_type == "scrape_error"),
        missing_chapters_unfixed=sum(1 for r in unfixed_rows if r.issue_type == "missing_chapters"),
    )

    stmt = select(StorySiteIssue)
    if status_filter == "unfixed":
        stmt = stmt.where(StorySiteIssue.is_fixed.is_(False))
    elif status_filter == "fixed":
        stmt = stmt.where(StorySiteIssue.is_fixed.is_(True))

    if issue_type in ("scrape_error", "missing_chapters"):
        stmt = stmt.where(StorySiteIssue.issue_type == issue_type)

    if source_mode in ("manual", "auto"):
        stmt = stmt.where(StorySiteIssue.source_mode == source_mode)

    if q and q.strip():
        needle = f"%{q.strip().lower()}%"
        stmt = stmt.where(
            or_(
                StorySiteIssue.domain.ilike(needle),
                StorySiteIssue.sample_url.ilike(needle),
                StorySiteIssue.story_title.ilike(needle),
                StorySiteIssue.error_message.ilike(needle),
                StorySiteIssue.user_note.ilike(needle),
            )
        )

    # Show unfixed first, then newest last_seen_at
    rows = (
        db.execute(
            stmt.order_by(StorySiteIssue.is_fixed.asc(), desc(StorySiteIssue.last_seen_at), desc(StorySiteIssue.id))
        )
        .scalars()
        .all()
    )
    return StorySiteIssueListOut(
        items=[_serialize_site_issue(r) for r in rows],
        stats=stats,
    )


def update_site_issue(db: Session, issue_id: int, payload: StorySiteIssueUpdate) -> StorySiteIssueOut:
    row = db.execute(select(StorySiteIssue).where(StorySiteIssue.id == issue_id)).scalar_one_or_none()
    if row is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Không tìm thấy báo lỗi site này."
        )

    if payload.is_fixed is not None:
        row.is_fixed = payload.is_fixed
        row.fixed_at = utcnow() if payload.is_fixed else None

    if payload.fix_note is not None:
        row.fix_note = payload.fix_note.strip() or None

    if payload.user_note is not None:
        row.user_note = payload.user_note.strip() or None

    if payload.clear_expected_chapters:
        row.expected_chapters = None
    elif payload.expected_chapters is not None:
        row.expected_chapters = payload.expected_chapters

    db.commit()
    db.refresh(row)
    return _serialize_site_issue(row)


def delete_site_issue(db: Session, issue_id: int) -> None:
    row = db.execute(select(StorySiteIssue).where(StorySiteIssue.id == issue_id)).scalar_one_or_none()
    if row is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Không tìm thấy báo lỗi site này."
        )
    db.delete(row)
    db.commit()


# --- Google Sheets Issue Tracker Config & Live API ---


def resolve_issue_sheet_credentials(db: Session) -> tuple[str | None, str | None, bool]:
    """Return (sheet_url, secret, from_code_config) strictly from backend code/env settings."""
    _ = db
    settings = get_settings()
    env_url = (settings.issue_tracker_sheet_url or "").strip() or None
    env_secret = (settings.issue_tracker_sheet_secret or "").strip() or None
    return env_url, env_secret, bool(env_url)


def get_issue_sheet_config_out(db: Session) -> IssueSheetConfigOut:
    sheet_url, secret, using_env_default = resolve_issue_sheet_credentials(db)
    return IssueSheetConfigOut(
        sheet_url=sheet_url,
        has_secret=bool(secret),
        masked_secret=mask_secret(secret) if secret else None,
        configured=bool(sheet_url),
        using_env_default=using_env_default,
    )


def update_issue_sheet_config(
    db: Session, payload: IssueSheetConfigUpdate
) -> IssueSheetConfigOut:
    cfg = ensure_story_config(db)
    if payload.sheet_url is not None:
        cleaned = payload.sheet_url.strip()
        if cleaned:
            parsed = urlparse(cleaned)
            if parsed.scheme not in ("http", "https") or not parsed.netloc:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail="Link Google Apps Script Web App phải là URL http/https hợp lệ.",
                )
            cfg.issue_sheet_url = cleaned
        else:
            cfg.issue_sheet_url = None

    if payload.clear_secret:
        cfg.issue_sheet_secret = None
    elif payload.secret is not None and payload.secret.strip():
        cfg.issue_sheet_secret = payload.secret.strip()

    db.commit()
    db.refresh(cfg)
    return get_issue_sheet_config_out(db)


async def list_site_issues_from_sheet(
    db: Session,
    sheet_client: IssueSheetClient,
    *,
    status_filter: str = "all",
    issue_type: str | None = None,
    source_mode: str | None = None,
    q: str | None = None,
) -> StorySiteIssueListOut:
    sheet_url, secret, _using_env = resolve_issue_sheet_credentials(db)
    if not sheet_url:
        return StorySiteIssueListOut(
            configured=False,
            sheet_url=None,
            sync_error=None,
            items=[],
            stats=StorySiteIssueStatsOut(),
        )

    try:
        all_rows = await sheet_client.list_issues(sheet_url, secret)
    except IssueSheetError as exc:
        return StorySiteIssueListOut(
            configured=True,
            sheet_url=None,
            sync_error=str(exc),
            items=[],
            stats=StorySiteIssueStatsOut(),
        )

    unfixed_rows = [r for r in all_rows if r.get("status") != "fixed"]
    in_progress_rows = [r for r in all_rows if r.get("status") == "in_progress"]
    only_unfixed_rows = [r for r in all_rows if r.get("status") == "unfixed"]
    stats = StorySiteIssueStatsOut(
        total=len(all_rows),
        unfixed=len(only_unfixed_rows),
        in_progress=len(in_progress_rows),
        fixed=len(all_rows) - len(unfixed_rows),
        scrape_error_unfixed=sum(1 for r in unfixed_rows if r.get("issue_type") == "scrape_error"),
        cms_publish_error_unfixed=sum(
            1 for r in unfixed_rows if r.get("issue_type") == "cms_publish_error"
        ),
        missing_chapters_unfixed=sum(
            1 for r in unfixed_rows if r.get("issue_type") == "missing_chapters"
        ),
    )

    filtered = list(all_rows)
    if status_filter in ("unfixed", "in_progress", "fixed"):
        filtered = [r for r in filtered if r.get("status") == status_filter]
    if issue_type in ("scrape_error", "cms_publish_error", "missing_chapters"):
        filtered = [r for r in filtered if r.get("issue_type") == issue_type]
    if source_mode in ("manual", "auto"):
        filtered = [r for r in filtered if r.get("source_mode") == source_mode]
    if q and q.strip():
        needle = q.strip().lower()
        filtered = [
            r
            for r in filtered
            if any(
                needle in str(r.get(field) or "").lower()
                for field in (
                    "domain",
                    "cms_target_domain",
                    "sample_url",
                    "story_title",
                    "error_message",
                    "user_note",
                    "fix_note",
                )
            )
        ]

    status_rank = {"unfixed": 0, "in_progress": 1, "fixed": 2}
    filtered.sort(
        key=lambda r: (
            status_rank.get(str(r.get("status") or "unfixed"), 0),
            -(len(str(r.get("last_seen_at") or ""))),
        )
    )
    # Sort newest last_seen_at first within each status bucket
    filtered.sort(key=lambda r: str(r.get("last_seen_at") or ""), reverse=True)
    filtered.sort(key=lambda r: status_rank.get(str(r.get("status") or "unfixed"), 0))

    return StorySiteIssueListOut(
        configured=True,
        sheet_url=None,
        sync_error=None,
        items=[StorySiteIssueOut(**r) for r in filtered],
        stats=stats,
    )


async def report_site_issue_to_sheet(
    db: Session,
    payload: StorySiteIssueCreate,
    sheet_client: IssueSheetClient,
) -> StorySiteIssueOut:
    sheet_url, secret, _using_env = resolve_issue_sheet_credentials(db)
    if not sheet_url:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Hệ thống tiếp nhận báo lỗi chưa được cấu hình. Vui lòng liên hệ quản trị viên.",
        )

    url = payload.url
    story_title = payload.story_title
    parser_used = payload.parser_used
    scraped_chapters = payload.scraped_chapters
    error_message = payload.error_message

    if payload.story_id is not None:
        story = db.execute(
            select(ScrapedStory).where(ScrapedStory.id == payload.story_id)
        ).scalar_one_or_none()
        if story is not None:
            url = url or story.source_url
            story_title = story_title or story.title
            parser_used = parser_used or story.parser_used
            if scraped_chapters is None:
                scraped_chapters = story.total_chapters
            error_message = error_message or story.error_message

    if is_user_cancelled_message(error_message):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Tiến trình này do người dùng chủ động dừng/hủy, không phải lỗi hệ thống nên không cần gửi báo lỗi.",
        )

    if not url:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Cần cung cấp URL trang nguồn hoặc story_id hợp lệ.",
        )

    cleaned_url, domain = _normalize_issue_url(url)
    clean_title = (story_title or "").strip()[:500] or None
    if clean_title in ("Đang phân tích truyện...", "Đang phân tích..."):
        clean_title = None

    cms_target = (payload.cms_target_domain or "").strip() or None
    if not cms_target and payload.issue_type == "cms_publish_error":
        cms_cfg = ensure_story_config(db)
        cms_target = (cms_cfg.website_domain or urlparse(cms_cfg.api_base_url).netloc).strip() or None
    if cms_target:
        if "://" in cms_target:
            cms_target = (urlparse(cms_target).netloc or cms_target).strip()
        cms_target = cms_target.rstrip("/").lower() or None

    sheet_payload = {
        "domain": domain,
        "cms_target_domain": cms_target or "",
        "sample_url": cleaned_url,
        "issue_type": payload.issue_type,
        "source_mode": payload.source_mode,
        "story_id": payload.story_id,
        "auto_item_id": payload.auto_item_id,
        "story_title": clean_title or "",
        "parser_used": (parser_used or "").strip()[:64],
        "scraped_chapters": scraped_chapters,
        "expected_chapters": payload.expected_chapters,
        "error_message": (error_message or "").strip(),
        "user_note": (payload.user_note or "").strip(),
    }

    try:
        saved = await sheet_client.submit_issue(sheet_url, sheet_payload, secret)
    except IssueSheetError as exc:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=str(exc),
        ) from exc

    return StorySiteIssueOut(**saved)


# --- Stories CRUD & Serialization ---


def _serialize_story_summary(story: ScrapedStory) -> StorySummaryOut:
    pub = _loads_json(story.publication_json, None)
    verified = bool(isinstance(pub, dict) and pub.get("verified"))
    return StorySummaryOut(
        id=story.id,
        source_url=story.source_url,
        source_domain=story.source_domain,
        parser_used=story.parser_used,
        detected_language=story.detected_language,
        was_translated=story.was_translated,
        title=story.title,
        slug=story.slug,
        cover_image_url=story.cover_image_url,
        cover_local_path=story.cover_local_path,
        output_dir=story.output_dir,
        total_chapters=story.total_chapters,
        status=story.status,
        progress_message=story.progress_message,
        error_message=story.error_message,
        ai_assisted=story.ai_assisted,
        cms_series_name=story.cms_series_name,
        cms_series_id=story.cms_series_id,
        cms_series_slug=story.cms_series_slug,
        first_chapter_url=story.first_chapter_url,
        verified=verified,
        created_at=story.created_at,
        updated_at=story.updated_at,
    )


def _serialize_story_detail(story: ScrapedStory) -> StoryDetailOut:
    summary = _serialize_story_summary(story)
    pub = _loads_json(story.publication_json, None)
    chapters_out = [
        StoryChapterOut(
            id=ch.id,
            chapter_number=ch.chapter_number,
            title=ch.title,
            source_url=ch.source_url,
            featured_image_url=ch.featured_image_url,
            word_count=ch.word_count,
            elements=[
                StoryElementOut(**el)
                for el in _loads_json(ch.content_elements_json, [])
                if isinstance(el, dict)
            ],
        )
        for ch in (story.chapters or [])
    ]
    return StoryDetailOut(**summary.model_dump(), publication=pub, chapters=chapters_out)


def list_stories(db: Session, limit: int = 50) -> list[StorySummaryOut]:
    rows = (
        db.execute(select(ScrapedStory).order_by(desc(ScrapedStory.id)).limit(limit))
        .scalars()
        .all()
    )
    return [_serialize_story_summary(r) for r in rows]


def get_story_detail(db: Session, story_id: int) -> StoryDetailOut:
    story = db.execute(
        select(ScrapedStory)
        .options(selectinload(ScrapedStory.chapters))
        .where(ScrapedStory.id == story_id)
    ).scalar_one_or_none()
    if story is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Không tìm thấy truyện.")
    return _serialize_story_detail(story)


def delete_story(db: Session, story_id: int) -> None:
    story = db.execute(select(ScrapedStory).where(ScrapedStory.id == story_id)).scalar_one_or_none()
    if story is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Không tìm thấy truyện.")
    db.delete(story)
    db.commit()


# --- Scraping Execution ---


def create_scrape_record(
    db: Session,
    payload: StoryScrapeRequest,
    *,
    consume_quota: bool = True,
) -> ScrapedStory:
    url = payload.url.strip()
    parsed = urlparse(url)
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Link truyện phải là URL HTTP/HTTPS hợp lệ.",
        )

    if consume_quota:
        from app.modules.license.service import enforce_story_scrape_entitlements, record_usage_delta

        enforce_story_scrape_entitlements(db, count=1)

    ensure_story_config(db)
    story = ScrapedStory(
        source_url=url,
        source_domain=parsed.netloc.lower(),
        title="Đang phân tích truyện...",
        slug="",
        status="extracting",
        progress_message="Đang khởi tạo tiến trình cào...",
    )
    db.add(story)
    db.commit()
    db.refresh(story)

    if consume_quota:
        from app.modules.license.service import record_usage_delta

        record_usage_delta(db, stories_scraped=1)

    return story


def cancel_scrape(story_id: int) -> bool:
    ev = _cancel_events.get(story_id)
    if ev is not None:
        ev.set()
        return True
    return False


async def run_scrape_job_by_id(
    story_id: int,
    payload: StoryScrapeRequest,
    fetcher: StoryHttpFetcher,
    session_factory=SessionLocal,
    *,
    source_mode: str = "manual",
    auto_item_id: int | None = None,
    external_cancel_event: asyncio.Event | None = None,
) -> None:
    cancel_ev = external_cancel_event if external_cancel_event is not None else asyncio.Event()
    _cancel_events[story_id] = cancel_ev

    with session_factory() as db:
        cfg = ensure_story_config(db)
        story = db.execute(select(ScrapedStory).where(ScrapedStory.id == story_id)).scalar_one_or_none()
        if story is None:
            _cancel_events.pop(story_id, None)
            return
        domain = story.source_domain
        profile = db.execute(
            select(StorySiteProfile).where(StorySiteProfile.domain == domain)
        ).scalar_one_or_none()
        existing_recipe = _loads_json(profile.recipe_json, None) if profile else None
        story_root = Path(cfg.story_output_dir)
        download_images = (
            cfg.auto_download_images if payload.download_images is None else payload.download_images
        )
        translate_to_en = (
            cfg.auto_translate_en if payload.translate_to_en is None else payload.translate_to_en
        )
        effective_max_chapters = (
            payload.max_chapters if payload.max_chapters is not None else cfg.default_max_chapters
        )

    def _update_progress(msg: str) -> None:
        with session_factory() as db:
            st = db.execute(select(ScrapedStory).where(ScrapedStory.id == story_id)).scalar_one_or_none()
            if st is not None and st.status == "extracting":
                st.progress_message = msg
                db.commit()

    try:
        result = await scrape_full_story(
            url=payload.url.strip(),
            story_root_dir=story_root,
            fetcher=fetcher,
            existing_recipe=existing_recipe,
            download_images=download_images,
            translate_to_en=translate_to_en,
            delay_seconds=payload.delay_seconds,
            max_chapters=effective_max_chapters,
            cancel_event=cancel_ev,
            on_progress=_update_progress,
        )

        with session_factory() as db:
            st = db.execute(select(ScrapedStory).where(ScrapedStory.id == story_id)).scalar_one_or_none()
            if st is None:
                return

            # Upsert learned AI Site Profile for this domain so future chapters/stories run without AI
            profile_id: int | None = None
            if result.get("learned_recipe"):
                prof = db.execute(
                    select(StorySiteProfile).where(StorySiteProfile.domain == result["source_domain"])
                ).scalar_one_or_none()
                if prof is None:
                    prof = StorySiteProfile(
                        domain=result["source_domain"],
                        parser_type="ai_recipe",
                        recipe_json=json.dumps(result["learned_recipe"], ensure_ascii=False),
                    )
                    db.add(prof)
                    db.flush()
                else:
                    prof.recipe_json = json.dumps(result["learned_recipe"], ensure_ascii=False)
                profile_id = prof.id

            st.site_profile_id = profile_id
            st.parser_used = result["parser_used"]
            st.detected_language = result["detected_language"]
            st.was_translated = result["was_translated"]
            st.title = result["title"]
            st.slug = result["slug"]
            st.cover_image_url = result["cover_image_url"]
            st.cover_local_path = result["cover_local_path"]
            st.output_dir = result["output_dir"]
            st.total_chapters = len(result["chapters"])
            st.ai_assisted = result["ai_assisted"]
            st.status = "ready"
            if result.get("reached_chapter_limit") and result.get("max_chapters_applied"):
                st.progress_message = (
                    f"Đã cào xong {len(result['chapters'])} chương "
                    f"(dừng theo giới hạn {result['max_chapters_applied']} chương)."
                )
            else:
                st.progress_message = f"Đã cào xong {len(result['chapters'])} chương."
            st.error_message = None

            # Replace any prior chapters
            old_chs = db.execute(select(StoryChapter).where(StoryChapter.story_id == story_id)).scalars().all()
            for oc in old_chs:
                db.delete(oc)
            db.flush()

            for ch in result["chapters"]:
                db.add(
                    StoryChapter(
                        story_id=story_id,
                        chapter_number=ch["chapter_number"],
                        title=ch["title"],
                        source_url=ch["source_url"],
                        content_elements_json=json.dumps(ch["elements"], ensure_ascii=False),
                        featured_image_url=ch["featured_image_url"],
                        content_hash=ch["content_hash"],
                        word_count=ch["word_count"],
                    )
                )
            db.commit()
    except asyncio.CancelledError:
        with session_factory() as db:
            st = db.execute(select(ScrapedStory).where(ScrapedStory.id == story_id)).scalar_one_or_none()
            if st is not None:
                st.status = "cancelled"
                st.error_message = None
                st.progress_message = "Đã dừng tiến trình cào theo yêu cầu người dùng."
                db.commit()
    except (StoryFetchError, Exception) as exc:
        with session_factory() as db:
            st = db.execute(select(ScrapedStory).where(ScrapedStory.id == story_id)).scalar_one_or_none()
            if st is not None:
                st.status = "failed"
                st.error_message = str(exc)
                st.progress_message = "Cào thất bại."
                db.commit()
    finally:
        _cancel_events.pop(story_id, None)


# --- CMS Publishing, Verification & Unpublish ---


def _extract_first_chapter_url(created_posts: list[dict[str, Any]], api_base_url: str) -> str | None:
    if not created_posts:
        return None
    first = created_posts[0]
    for key in ("link", "url", "permalink_url"):
        val = first.get(key)
        if isinstance(val, str) and val.startswith(("http://", "https://")):
            return val
    slug = first.get("slug")
    if isinstance(slug, str) and slug.strip():
        parsed = urlparse(api_base_url)
        return f"{parsed.scheme}://{parsed.netloc}/{slug.strip().lstrip('/')}"
    return None


async def _verify_publication_posts(
    cms_client: CmsApiClient,
    api_base_url: str,
    api_token: str,
    created_posts: list[dict[str, Any]],
    expected_series_id: int | None,
) -> tuple[bool, list[str]]:
    errors: list[str] = []
    slugs = [str(p.get("slug") or "").strip() for p in created_posts]
    fetched_list: list[dict[str, Any]] = []

    for idx, post_ref in enumerate(created_posts):
        slug = slugs[idx]
        expected_id = post_ref.get("postId") or post_ref.get("id")
        if not slug:
            errors.append(f"Bài #{idx + 1} thiếu slug.")
            continue
        try:
            detail = await cms_client.fetch_post_by_slug(api_base_url, api_token, slug)
        except CmsApiError as exc:
            errors.append(f"Không đọc lại được bài '{slug}': {exc.message}")
            continue
        fetched_list.append(detail)

        actual_id = detail.get("currentPostId") or detail.get("id") or detail.get("postId")
        if expected_id is not None and actual_id is not None and int(actual_id) != int(expected_id):
            errors.append(f"Bài '{slug}' lệch ID ({actual_id} != {expected_id}).")
        if expected_series_id is not None:
            actual_series_id = detail.get("series_id") or (detail.get("series") or {}).get("id")
            if actual_series_id is not None and int(actual_series_id) != int(expected_series_id):
                errors.append(f"Bài '{slug}' không thuộc Series #{expected_series_id}.")
        content = str(detail.get("content") or detail.get("description") or "").strip()
        if not content:
            errors.append(f"Bài '{slug}' có nội dung rỗng trên CMS.")

    # Verify prev_chapter / next_chapter chain across consecutive chapters
    if len(fetched_list) == len(slugs) and len(slugs) >= 2:
        for i in range(len(slugs) - 1):
            cur_next = str(fetched_list[i].get("next_chapter") or "").strip()
            nxt_prev = str(fetched_list[i + 1].get("prev_chapter") or "").strip()
            if cur_next and slugs[i + 1] not in cur_next:
                errors.append(f"Liên kết next_chapter của '{slugs[i]}' không trỏ tới '{slugs[i + 1]}'.")
            if nxt_prev and slugs[i] not in nxt_prev:
                errors.append(f"Liên kết prev_chapter của '{slugs[i + 1]}' không trỏ tới '{slugs[i]}'.")

    return len(errors) == 0, errors


async def _publish_via_ttc_cms(
    db: Session,
    story: ScrapedStory,
    cfg: StoryCmsConfig,
    payload: StoryPublishRequest,
    chapters_dicts: list[dict[str, Any]],
    ttc_cms_client: TtcCmsClient,
) -> StoryPublishResultOut:
    if not cfg.cms_login_email or not cfg.encrypted_cms_password:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Chưa cấu hình Email / Mật khẩu cho TTC CMS Site con.",
        )
    password = decrypt_secret(cfg.encrypted_cms_password)
    desired_title = (payload.title or story.title).strip() or story.title
    category_id = payload.category_id if payload.category_id is not None else cfg.default_category_id
    pub_status = payload.publish_status or cfg.cms_publish_status or "published"

    story.status = "publishing"
    story.error_message = None
    story.progress_message = "Đang gộp chương & đăng bài lên TTC CMS..."
    db.commit()

    try:
        body_html, body_text, excerpt = build_ttc_cms_body(chapters_dicts, desired_title)
        created = await ttc_cms_client.create_story_post(
            cfg.api_base_url,
            cfg.cms_login_email,
            password,
            title=desired_title,
            category_id=category_id,
            status_value=pub_status,
            excerpt=excerpt,
            body_html=body_html,
            body_text=body_text,
            cover_local_path=story.cover_local_path,
            cover_image_url=story.cover_image_url,
        )
    except CmsApiError as exc:
        story.status = "uncertain" if exc.uncertain else "ready"
        story.error_message = exc.message
        story.progress_message = "Đăng bài lên TTC CMS gặp lỗi."
        db.commit()
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=exc.message) from exc
    except Exception as exc:
        err_msg = f"[Lỗi đăng CMS] {exc}"
        story.status = "ready"
        story.error_message = err_msg
        story.progress_message = "Đăng bài lên TTC CMS gặp lỗi."
        db.commit()
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=err_msg) from exc

    first_url = created.get("link")
    post_slug = str(created.get("slug") or "")
    pub_record: dict[str, Any] = {
        "provider": "ttc_cms",
        "api_base_url": cfg.api_base_url,
        "publish_status": pub_status,
        "series_id": created.get("postId"),
        "series_name": desired_title,
        "series_slug": post_slug,
        "first_chapter_url": first_url,
        "cover_image_url": story.cover_image_url,
        "uploaded_images_count": 0,
        "posts": [created],
        "verified": False,
        "verify_errors": [],
    }
    story.cms_series_id = int(created["postId"]) if created.get("postId") else None
    story.cms_series_name = desired_title
    story.cms_series_slug = post_slug
    story.first_chapter_url = first_url
    story.publication_json = json.dumps(pub_record, ensure_ascii=False)
    story.status = "verifying"
    story.progress_message = "Đang xác minh bài viết vừa tạo trên TTC CMS..."
    db.commit()

    ok, v_errors = await ttc_cms_client.verify_post(
        cfg.api_base_url,
        cfg.cms_login_email,
        password,
        int(created["postId"]),
        str(first_url or ""),
        expect_published=(pub_status != "draft"),
    )
    pub_record["verified"] = ok
    pub_record["verify_errors"] = v_errors
    story.publication_json = json.dumps(pub_record, ensure_ascii=False)
    if ok:
        story.status = "published"
        story.progress_message = f"Đã đăng & xác minh bài viết gộp {len(chapters_dicts)} chương trên TTC CMS."
        story.error_message = None
    else:
        story.status = "verifying"
        story.error_message = " | ".join(v_errors[:4])
        story.progress_message = "Đã đăng lên TTC CMS nhưng xác minh có cảnh báo."
    db.commit()

    if story.output_dir and Path(story.output_dir).is_dir():
        (Path(story.output_dir) / "api-publication.json").write_text(
            json.dumps(pub_record, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )

    detail = get_story_detail(db, story.id)
    return StoryPublishResultOut(
        story=detail,
        series_id=story.cms_series_id,
        series_name=desired_title,
        series_slug=post_slug,
        first_chapter_url=first_url,
        published_post_count=1,
        uploaded_images_count=0,
        verified=ok,
        message=(
            f"Đăng truyện lên TTC CMS thành công ({len(chapters_dicts)} chương gộp)."
            if ok
            else f"Đã tạo bài trên TTC CMS nhưng xác minh có cảnh báo: {story.error_message}"
        ),
    )


async def _publish_via_ttc_studio(
    db: Session,
    story: ScrapedStory,
    cfg: StoryCmsConfig,
    payload: StoryPublishRequest,
    chapters_dicts: list[dict[str, Any]],
    ttc_studio_client: TtcStudioClient,
) -> StoryPublishResultOut:
    if not cfg.cms_login_email or not cfg.encrypted_cms_password:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Chưa cấu hình Email / Mật khẩu cho TTC Studio.",
        )
    domain_id = (payload.target_site_id or cfg.cms_target_site_id or "").strip()
    if not domain_id:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Chưa chọn Website đích trên TTC Studio. Hãy mở Cài đặt CMS → Kết nối và chọn site.",
        )

    password = decrypt_secret(cfg.encrypted_cms_password)
    desired_title = (payload.title or story.title).strip() or story.title
    category_id = payload.category_id if payload.category_id is not None else cfg.default_category_id
    author = (payload.author if payload.author is not None else cfg.default_author) or ""
    pub_status = payload.publish_status or cfg.cms_publish_status or "published"
    chapter_mode = payload.studio_chapter_mode or cfg.cms_studio_chapter_mode or "per_chapter_linked"

    story.status = "publishing"
    story.error_message = None
    story.progress_message = f"Đang đăng {len(chapters_dicts)} bài lên TTC Studio..."
    db.commit()

    try:
        publish_kwargs: dict[str, Any] = {
            "domain_id": domain_id,
            "story_title": desired_title,
            "chapters": chapters_dicts,
            "category_id": category_id,
            "author_name": author,
            "status_value": pub_status,
            "chapter_mode": chapter_mode,
            "cover_local_path": story.cover_local_path,
            "cover_image_url": story.cover_image_url,
        }
        if isinstance(ttc_studio_client, TtcStudioClient):
            publish_kwargs["verify_inline"] = True
        res = await ttc_studio_client.publish_story(
            cfg.api_base_url,
            cfg.cms_login_email,
            password,
            **publish_kwargs,
        )
    except CmsApiError as exc:
        story.status = "uncertain" if exc.uncertain else "ready"
        story.error_message = exc.message
        story.progress_message = "Đăng bài lên TTC Studio gặp lỗi."
        db.commit()
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=exc.message) from exc
    except Exception as exc:
        err_msg = f"[Lỗi đăng CMS] {exc}"
        story.status = "ready"
        story.error_message = err_msg
        story.progress_message = "Đăng bài lên TTC Studio gặp lỗi."
        db.commit()
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=err_msg) from exc

    created_posts = res.get("posts") or []
    first_url = res.get("first_chapter_url")
    first_id = int(created_posts[0]["postId"]) if created_posts and created_posts[0].get("postId") else None
    first_slug = str(created_posts[0].get("slug") or "") if created_posts else ""
    effective_domain_id = str(res.get("resolved_domain_id") or domain_id)
    if res.get("target_host") and not cfg.website_domain:
        cfg.website_domain = str(res["target_host"])

    pub_record: dict[str, Any] = {
        "provider": "ttc_studio",
        "api_base_url": cfg.api_base_url,
        "target_site_id": effective_domain_id,
        "target_host": res.get("target_host") or cfg.website_domain,
        "publish_status": pub_status,
        "chapter_mode": chapter_mode,
        "linked_chapters": bool(res.get("linked_chapters")),
        "link_warning": res.get("link_warning"),
        "series_id": first_id,
        "series_name": desired_title,
        "series_slug": first_slug,
        "first_chapter_url": first_url,
        "cover_image_url": story.cover_image_url,
        "uploaded_images_count": 0,
        "posts": created_posts,
        "verified": False,
        "verify_errors": [],
    }
    story.cms_series_id = first_id
    story.cms_series_name = desired_title
    story.cms_series_slug = first_slug
    story.first_chapter_url = first_url
    story.publication_json = json.dumps(pub_record, ensure_ascii=False)
    story.status = "verifying"
    story.progress_message = "Đang xác minh bài viết vừa tạo trên TTC Studio..."
    db.commit()

    expect_linked = len(created_posts) >= 2 and chapter_mode != "single_post"
    if "inline_verified" in res:
        ok = bool(res.get("inline_verified"))
        v_errors = list(res.get("inline_verify_errors") or [])
    else:
        ok, v_errors = await ttc_studio_client.verify_articles(
            cfg.api_base_url,
            cfg.cms_login_email,
            password,
            domain_id=effective_domain_id,
            posts=created_posts,
            expect_published=(pub_status != "draft"),
            expect_linked=expect_linked,
        )
    if res.get("link_warning"):
        v_errors.append(str(res["link_warning"]))
    if expect_linked and not res.get("linked_chapters"):
        ok = False
        if not res.get("link_warning") and not any("next chapter" in e.lower() for e in v_errors):
            v_errors.append("Chưa gắn được liên kết Next/Prev Chapter giữa các chương trên TTC Studio.")
    pub_record["verified"] = ok
    pub_record["verify_errors"] = v_errors
    story.publication_json = json.dumps(pub_record, ensure_ascii=False)
    if ok:
        story.status = "published"
        story.progress_message = f"Đã đăng & xác minh {len(created_posts)} bài lên TTC Studio."
        story.error_message = None
    else:
        story.status = "verifying"
        story.error_message = " | ".join(v_errors[:4])
        story.progress_message = "Đã đăng lên TTC Studio nhưng xác minh có cảnh báo."
    db.commit()

    if story.output_dir and Path(story.output_dir).is_dir():
        (Path(story.output_dir) / "api-publication.json").write_text(
            json.dumps(pub_record, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )

    detail = get_story_detail(db, story.id)
    return StoryPublishResultOut(
        story=detail,
        series_id=first_id,
        series_name=desired_title,
        series_slug=first_slug,
        first_chapter_url=first_url,
        published_post_count=len(created_posts),
        uploaded_images_count=0,
        verified=ok,
        message=(
            f"Đăng {len(created_posts)} bài lên TTC Studio ({res.get('target_host') or domain_id}) thành công."
            if ok
            else f"Đã tạo {len(created_posts)} bài trên TTC Studio nhưng xác minh có cảnh báo: {story.error_message}"
        ),
    )


async def _publish_via_feji_admin(
    db: Session,
    story: ScrapedStory,
    cfg: StoryCmsConfig,
    payload: StoryPublishRequest,
    chapters_dicts: list[dict[str, Any]],
    feji_admin_client: FejiAdminClient,
) -> StoryPublishResultOut:
    if not cfg.cms_login_email or not cfg.encrypted_cms_password:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Chưa cấu hình Tài khoản/Email hoặc Mật khẩu đăng nhập Site Feji (/admin).",
        )

    password = decrypt_secret(cfg.encrypted_cms_password)
    desired_title = (payload.title or story.title).strip() or story.title
    category_id = payload.category_id if payload.category_id is not None else cfg.default_category_id
    tag_ids = (
        payload.tag_ids
        if payload.tag_ids is not None
        else [int(x) for x in _loads_json(cfg.default_tag_ids_json, []) if str(x).isdigit()]
    )
    pub_status = payload.publish_status or cfg.cms_publish_status or "published"

    story.status = "publishing"
    story.error_message = None
    story.progress_message = f"Đang đăng {len(chapters_dicts)} chương (1 bài / 1 chương + Next chương) lên Feji (/admin)..."
    db.commit()

    try:
        res = await feji_admin_client.publish_story(
            cfg.api_base_url,
            cfg.cms_login_email,
            password,
            story_title=desired_title,
            chapters=chapters_dicts,
            category_id=category_id,
            tag_ids=tag_ids,
            status_value=pub_status,
            apply_image_to_all=payload.apply_image_to_all,
            upload_images_to_cdn=payload.upload_images_to_cdn,
            cover_local_path=story.cover_local_path,
            cover_image_url=story.cover_image_url,
        )
    except CmsApiError as exc:
        story.status = "uncertain" if exc.uncertain else "ready"
        story.error_message = exc.message
        story.progress_message = "Đăng bài lên Feji (/admin) gặp lỗi."
        db.commit()
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=exc.message) from exc
    except Exception as exc:
        err_msg = f"[Lỗi đăng CMS] {exc}"
        story.status = "ready"
        story.error_message = err_msg
        story.progress_message = "Đăng bài lên Feji (/admin) gặp lỗi."
        db.commit()
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=err_msg) from exc

    created_posts = res.get("posts") or []
    first_url = res.get("first_chapter_url")
    uploaded_count = int(res.get("uploaded_images_count") or 0)
    final_cover = res.get("cover_image_url") or story.cover_image_url

    pub_record: dict[str, Any] = {
        "provider": "feji_admin",
        "feji_auth_mode": "login",
        "api_base_url": cfg.api_base_url,
        "publish_status": pub_status,
        "linked_chapters": bool(res.get("linked_chapters")),
        "link_warning": res.get("link_warning"),
        "series_id": None,
        "series_name": None,
        "series_slug": None,
        "first_chapter_url": first_url,
        "cover_image_url": final_cover,
        "uploaded_images_count": uploaded_count,
        "posts": created_posts,
        "verified": False,
        "verify_errors": [],
    }
    story.cms_series_id = None
    story.cms_series_name = None
    story.cms_series_slug = None
    story.first_chapter_url = first_url
    story.publication_json = json.dumps(pub_record, ensure_ascii=False)
    story.status = "verifying"
    story.progress_message = "Đang xác minh các bài chương & nút Next Chapter trên Feji (/admin)..."
    db.commit()

    ok, v_errors = await feji_admin_client.verify_posts(
        cfg.api_base_url,
        cfg.cms_login_email,
        password,
        posts=created_posts,
        expect_published=(pub_status != "draft"),
    )
    if res.get("link_warning"):
        v_errors.append(str(res["link_warning"]))
    pub_record["verified"] = ok
    pub_record["verify_errors"] = v_errors
    story.publication_json = json.dumps(pub_record, ensure_ascii=False)
    if ok:
        story.status = "published"
        story.progress_message = f"Đã đăng & xác minh {len(created_posts)} bài độc lập (có nút Next Chapter) lên Feji (/admin)."
        story.error_message = None
    else:
        story.status = "verifying"
        story.error_message = " | ".join(v_errors[:4])
        story.progress_message = "Đã đăng lên Feji (/admin) nhưng xác minh có cảnh báo."
    db.commit()

    if story.output_dir and Path(story.output_dir).is_dir():
        (Path(story.output_dir) / "api-publication.json").write_text(
            json.dumps(pub_record, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )

    detail = get_story_detail(db, story.id)
    return StoryPublishResultOut(
        story=detail,
        series_id=None,
        series_name=None,
        series_slug=None,
        first_chapter_url=first_url,
        published_post_count=len(created_posts),
        uploaded_images_count=uploaded_count,
        verified=ok,
        message=(
            f"Đăng {len(created_posts)} chương (1 bài / 1 chương · không Series · có nút Next Chapter) lên Feji (/admin) thành công."
            if ok
            else f"Đã tạo {len(created_posts)} bài trên Feji (/admin) nhưng xác minh có cảnh báo: {story.error_message}"
        ),
    )


async def publish_story(
    db: Session,
    story_id: int,
    payload: StoryPublishRequest,
    cms_client: CmsApiClient,
    ttc_cms_client: TtcCmsClient | None = None,
    ttc_studio_client: TtcStudioClient | None = None,
    feji_admin_client: FejiAdminClient | None = None,
) -> StoryPublishResultOut:
    cfg = ensure_story_config(db)
    provider = cfg.cms_provider if cfg.cms_provider in ("feji", "ttc_cms", "ttc_studio") else "feji"
    feji_mode = cfg.feji_auth_mode if cfg.feji_auth_mode in ("token", "login") else "token"
    if provider == "feji" and feji_mode != "login" and not cfg.encrypted_api_token:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Chưa cấu hình CMS API Token. Hãy mở Cài đặt CMS để nhập Token trước.",
        )

    story = db.execute(
        select(ScrapedStory)
        .options(selectinload(ScrapedStory.chapters))
        .where(ScrapedStory.id == story_id)
    ).scalar_one_or_none()
    if story is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Không tìm thấy truyện.")

    if story.status == "uncertain":
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Lần đăng trước gặp lỗi mạng chưa rõ kết quả (uncertain). Hãy kiểm tra trên CMS để tránh đăng trùng.",
        )
    if not story.chapters:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Truyện chưa có chương nào để đăng.",
        )

    # If POST already succeeded previously and only verify failed -> verify without re-posting
    existing_pub = _loads_json(story.publication_json, None)
    if isinstance(existing_pub, dict) and existing_pub.get("posts") and not existing_pub.get("verified"):
        return await verify_story_publication(
            db, story_id, cms_client, ttc_cms_client, ttc_studio_client, feji_admin_client
        )

    if provider in ("ttc_cms", "ttc_studio") or (provider == "feji" and feji_mode == "login"):
        chapters_for_session = [
            {
                "chapter_number": ch.chapter_number,
                "title": ch.title,
                "elements": _loads_json(ch.content_elements_json, []),
            }
            for ch in story.chapters
        ]
        if provider == "feji" and feji_mode == "login":
            return await _publish_via_feji_admin(
                db, story, cfg, payload, chapters_for_session, feji_admin_client or get_feji_admin_client()
            )
        if provider == "ttc_cms":
            return await _publish_via_ttc_cms(
                db, story, cfg, payload, chapters_for_session, ttc_cms_client or get_ttc_cms_client()
            )
        return await _publish_via_ttc_studio(
            db, story, cfg, payload, chapters_for_session, ttc_studio_client or get_ttc_studio_client()
        )

    api_token = decrypt_secret(cfg.encrypted_api_token)
    upload_token = decrypt_secret(cfg.encrypted_upload_token) if cfg.encrypted_upload_token else None
    website_domain = (cfg.website_domain or urlparse(cfg.api_base_url).netloc).strip()

    desired_title = (payload.title or story.title).strip() or story.title
    category_id = payload.category_id if payload.category_id is not None else cfg.default_category_id
    tag_ids = (
        payload.tag_ids
        if payload.tag_ids is not None
        else [int(x) for x in _loads_json(cfg.default_tag_ids_json, []) if str(x).isdigit()]
    )
    author = (payload.author if payload.author is not None else cfg.default_author) or None

    story.status = "publishing"
    story.error_message = None
    story.progress_message = "Đang chuẩn bị đăng truyện lên CMS..."
    db.commit()

    chapters_dicts = [
        {
            "chapter_number": ch.chapter_number,
            "title": ch.title,
            "elements": _loads_json(ch.content_elements_json, []),
        }
        for ch in story.chapters
    ]

    # 1. Optional CDN image upload via storage.igallery.blog (bsu_ token)
    url_overrides: dict[str, str] = {}
    uploaded_count = 0
    feature_image_url = story.cover_image_url

    if payload.upload_images_to_cdn and upload_token and website_domain:
        files_to_upload: list[tuple[Path, str | None]] = []
        if story.cover_local_path and Path(story.cover_local_path).is_file():
            files_to_upload.append((Path(story.cover_local_path), story.cover_image_url))
        seen_local: set[str] = {story.cover_local_path} if story.cover_local_path else set()
        for ch_d in chapters_dicts:
            for el in ch_d["elements"]:
                if el.get("type") == "image" and el.get("local_path"):
                    lp = str(el["local_path"])
                    if lp not in seen_local and Path(lp).is_file():
                        seen_local.add(lp)
                        files_to_upload.append((Path(lp), el.get("url")))

        for local_p, orig_url in files_to_upload:
            try:
                cdn_url = await cms_client.upload_media_file(local_p, upload_token, website_domain)
                url_overrides[str(local_p)] = cdn_url
                if orig_url:
                    url_overrides[orig_url] = cdn_url
                uploaded_count += 1
                if story.cover_local_path and str(local_p) == story.cover_local_path:
                    feature_image_url = cdn_url
                # Respect 60 req/min rate limit gently when uploading many images
                if len(files_to_upload) > 10:
                    await asyncio.sleep(1.05)
            except CmsApiError as exc:
                if exc.status_code == 413:
                    story.status = "ready"
                    story.error_message = exc.message
                    db.commit()
                    raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=exc.message) from exc
                # Non-quota single-image error: keep original source URL

    seo = build_seo_metadata(desired_title, chapters_dicts)

    # 2. Always create a brand-new Series, retrying with incremental/random suffixes if CMS returns 422 slug/name collision
    try:
        search_query = truncate_cms_text(desired_title, CMS_MAX_SEARCH_LEN)
        existing_series = await cms_client.search_series(cfg.api_base_url, api_token, search_query)
        unique_title, unique_slug = choose_unique_series_name_and_slug(desired_title, existing_series)
        base_slug = slugify(desired_title)

        next_num = 2
        m_num = re.search(r"-(\d+)$", unique_slug)
        if m_num:
            next_num = int(m_num.group(1)) + 1

        cur_title = unique_title
        cur_slug = unique_slug
        created_series: dict[str, Any] | None = None
        for attempt in range(5):
            series_payload: dict[str, Any] = {
                "title": cur_title,
                "slug": cur_slug,
                "description": f"<p>{seo['seo_description']}</p>",
                "seo_title": seo["seo_title"],
                "seo_description": seo["seo_description"],
                "seokeyword": seo["seokeyword"],
            }
            if category_id is not None:
                series_payload["category_id"] = category_id
            if feature_image_url:
                series_payload["feature_image"] = feature_image_url

            try:
                created_series = await cms_client.create_series(cfg.api_base_url, api_token, series_payload)
                break
            except CmsApiError as exc:
                is_slug_dup, is_title_dup = classify_cms_collision(exc)
                if not (is_slug_dup or is_title_dup) or attempt == 4:
                    raise
                tag = str(next_num) if attempt < 3 else secrets.token_hex(2)
                next_num += 1
                cur_slug = build_suffixed_slug(base_slug, tag)
                if is_title_dup:
                    suffix_txt = f" ({tag})"
                    base_title_clean = truncate_cms_text(desired_title, CMS_MAX_FIELD_LEN - len(suffix_txt))
                    cur_title = f"{base_title_clean}{suffix_txt}"

        assert created_series is not None
        series_id = int(created_series["id"])
        series_name = str(created_series.get("name") or cur_title)
        series_slug = str(created_series.get("slug") or cur_slug)

        # 3. Publish all chapters in one batch (mode="chapter"), retrying permalink suffix on 422 slug collisions
        batch_html = build_chapter_batch_html(
            chapters_dicts,
            intro_description=seo["seo_description"],
            url_overrides=url_overrides,
        )
        cur_permalink = series_slug
        created_posts: list[dict[str, Any]] | None = None
        for attempt in range(5):
            post_payload: dict[str, Any] = {
                "mode": "chapter",
                "skip_intro": True,
                "title": series_name,
                "content": batch_html,
                "permalink": cur_permalink,
                "series_id": series_id,
                "apply_image_to_all": payload.apply_image_to_all,
                "seo_title": seo["seo_title"],
                "seo_description": seo["seo_description"],
                "seokeyword": seo["seokeyword"],
            }
            if feature_image_url:
                post_payload["feature_image"] = feature_image_url
            if category_id is not None:
                post_payload["category"] = category_id
            if tag_ids:
                post_payload["tags"] = tag_ids
            if author:
                post_payload["author"] = author

            try:
                created_posts = await cms_client.create_chapter_posts(
                    cfg.api_base_url, api_token, post_payload
                )
                break
            except CmsApiError as exc:
                is_slug_dup, _ = classify_cms_collision(exc)
                if not is_slug_dup or attempt == 4:
                    raise
                tag = str(attempt + 2) if attempt < 3 else secrets.token_hex(2)
                cur_permalink = build_suffixed_slug(series_slug, tag)

        assert created_posts is not None
    except CmsApiError as exc:
        story.status = "uncertain" if exc.uncertain else "ready"
        story.error_message = exc.message
        story.progress_message = "Đăng bài gặp lỗi."
        db.commit()
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=exc.message) from exc
    except Exception as exc:
        err_msg = f"[Lỗi đăng CMS] {exc}"
        story.status = "ready"
        story.error_message = err_msg
        story.progress_message = "Đăng bài gặp lỗi."
        db.commit()
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=err_msg) from exc

    first_url = _extract_first_chapter_url(created_posts, cfg.api_base_url)

    # Save receipt immediately BEFORE verify so retry never double-posts
    pub_record: dict[str, Any] = {
        "provider": "feji",
        "api_base_url": cfg.api_base_url,
        "series_id": series_id,
        "series_name": series_name,
        "series_slug": series_slug,
        "first_chapter_url": first_url,
        "cover_image_url": feature_image_url,
        "uploaded_images_count": uploaded_count,
        "posts": created_posts,
        "verified": False,
        "verify_errors": [],
    }
    story.cms_series_id = series_id
    story.cms_series_name = series_name
    story.cms_series_slug = series_slug
    story.first_chapter_url = first_url
    story.publication_json = json.dumps(pub_record, ensure_ascii=False)
    story.status = "verifying"
    story.progress_message = "Đang xác minh các chương vừa đăng trên CMS..."
    db.commit()

    # 4. Read-back verification
    ok, v_errors = await _verify_publication_posts(
        cms_client, cfg.api_base_url, api_token, created_posts, series_id
    )
    pub_record["verified"] = ok
    pub_record["verify_errors"] = v_errors
    story.publication_json = json.dumps(pub_record, ensure_ascii=False)
    if ok:
        story.status = "published"
        story.progress_message = f"Đã đăng & xác minh {len(created_posts)} chương thành công."
        story.error_message = None
    else:
        story.status = "verifying"
        story.error_message = " | ".join(v_errors[:4])
        story.progress_message = "Đã đăng lên CMS nhưng xác minh có cảnh báo (bấm Xác minh lại)."
    db.commit()

    if story.output_dir and Path(story.output_dir).is_dir():
        (Path(story.output_dir) / "api-publication.json").write_text(
            json.dumps(pub_record, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )

    detail = get_story_detail(db, story_id)
    return StoryPublishResultOut(
        story=detail,
        series_id=series_id,
        series_name=series_name,
        series_slug=series_slug,
        first_chapter_url=first_url,
        published_post_count=len(created_posts),
        uploaded_images_count=uploaded_count,
        verified=ok,
        message=(
            f"Đăng truyện thành công vào Series mới '{series_name}' ({len(created_posts)} chương)."
            if ok
            else f"Đã tạo {len(created_posts)} chương nhưng xác minh chưa hoàn tất: {story.error_message}"
        ),
    )


async def verify_story_publication(
    db: Session,
    story_id: int,
    cms_client: CmsApiClient,
    ttc_cms_client: TtcCmsClient | None = None,
    ttc_studio_client: TtcStudioClient | None = None,
    feji_admin_client: FejiAdminClient | None = None,
) -> StoryPublishResultOut:
    cfg = ensure_story_config(db)
    story = db.execute(select(ScrapedStory).where(ScrapedStory.id == story_id)).scalar_one_or_none()
    if story is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Không tìm thấy truyện.")

    pub = _loads_json(story.publication_json, None)
    if not isinstance(pub, dict) or not pub.get("posts"):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail="Truyện này chưa có biên nhận đăng bài để xác minh."
        )

    provider = str(pub.get("provider") or cfg.cms_provider or "feji")
    target_url = str(pub.get("api_base_url") or cfg.api_base_url)

    if provider == "feji_admin":
        if not cfg.cms_login_email or not cfg.encrypted_cms_password:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Chưa cấu hình tài khoản đăng nhập Feji (/admin).")
        password = decrypt_secret(cfg.encrypted_cms_password)
        client_feji = feji_admin_client or get_feji_admin_client()
        ok, v_errors = await client_feji.verify_posts(
            target_url,
            cfg.cms_login_email,
            password,
            posts=pub["posts"],
            expect_published=(pub.get("publish_status") != "draft"),
        )
    elif provider == "ttc_cms":
        if not cfg.cms_login_email or not cfg.encrypted_cms_password:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Chưa cấu hình tài khoản TTC CMS.")
        password = decrypt_secret(cfg.encrypted_cms_password)
        client_ttc = ttc_cms_client or get_ttc_cms_client()
        post_id = int(pub["posts"][0].get("postId") or 0)
        ok, v_errors = await client_ttc.verify_post(
            target_url,
            cfg.cms_login_email,
            password,
            post_id,
            str(pub.get("first_chapter_url") or ""),
            expect_published=(pub.get("publish_status") != "draft"),
        )
    elif provider == "ttc_studio":
        if not cfg.cms_login_email or not cfg.encrypted_cms_password:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Chưa cấu hình tài khoản TTC Studio.")
        password = decrypt_secret(cfg.encrypted_cms_password)
        client_st = ttc_studio_client or get_ttc_studio_client()
        studio_domain_id = str(pub.get("target_site_id") or cfg.cms_target_site_id or "")
        expect_linked = len(pub["posts"]) >= 2 and pub.get("chapter_mode") != "single_post"
        if expect_linked and not pub.get("linked_chapters") and studio_domain_id:
            article_ids = [int(p["postId"]) for p in pub["posts"] if p.get("postId")]
            linked_ok, link_warn = await client_st.link_existing_articles(
                target_url,
                cfg.cms_login_email,
                password,
                domain_id=studio_domain_id,
                series_title=str(pub.get("series_name") or story.title),
                article_ids=article_ids,
            )
            pub["linked_chapters"] = linked_ok
            pub["link_warning"] = link_warn
        ok, v_errors = await client_st.verify_articles(
            target_url,
            cfg.cms_login_email,
            password,
            domain_id=studio_domain_id,
            posts=pub["posts"],
            expect_published=(pub.get("publish_status") != "draft"),
            expect_linked=expect_linked,
        )
        if expect_linked and not pub.get("linked_chapters"):
            ok = False
            warn_msg = str(pub.get("link_warning") or "Chưa gắn được liên kết Next/Prev Chapter giữa các chương trên TTC Studio.")
            if warn_msg not in v_errors:
                v_errors.append(warn_msg)
    else:
        if not cfg.encrypted_api_token:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST, detail="Chưa cấu hình CMS API Token."
            )
        api_token = decrypt_secret(cfg.encrypted_api_token)
        ok, v_errors = await _verify_publication_posts(
            cms_client, cfg.api_base_url, api_token, pub["posts"], pub.get("series_id")
        )

    pub["verified"] = ok
    pub["verify_errors"] = v_errors
    story.publication_json = json.dumps(pub, ensure_ascii=False)
    if ok:
        story.status = "published"
        story.error_message = None
        story.progress_message = "Xác minh thành công."
    else:
        story.error_message = " | ".join(v_errors[:4])
    db.commit()

    detail = get_story_detail(db, story_id)
    return StoryPublishResultOut(
        story=detail,
        series_id=pub.get("series_id"),
        series_name=pub.get("series_name"),
        series_slug=pub.get("series_slug"),
        first_chapter_url=pub.get("first_chapter_url"),
        published_post_count=len(pub.get("posts") or []),
        uploaded_images_count=int(pub.get("uploaded_images_count") or 0),
        verified=ok,
        message="Xác minh thành công!" if ok else f"Xác minh còn lỗi: {story.error_message}",
    )


async def unpublish_story(
    db: Session,
    story_id: int,
    cms_client: CmsApiClient,
    ttc_cms_client: TtcCmsClient | None = None,
    ttc_studio_client: TtcStudioClient | None = None,
    feji_admin_client: FejiAdminClient | None = None,
) -> StoryUnpublishOut:
    cfg = ensure_story_config(db)
    story = db.execute(select(ScrapedStory).where(ScrapedStory.id == story_id)).scalar_one_or_none()
    if story is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Không tìm thấy truyện.")

    pub = _loads_json(story.publication_json, None)
    posts = pub.get("posts") if isinstance(pub, dict) else None
    if not posts:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail="Truyện chưa có bài đăng nào trên CMS."
        )

    provider = str((pub.get("provider") if isinstance(pub, dict) else None) or cfg.cms_provider or "feji")
    target_url = str((pub.get("api_base_url") if isinstance(pub, dict) else None) or cfg.api_base_url)
    deleted = 0

    if provider == "feji_admin":
        if not cfg.cms_login_email or not cfg.encrypted_cms_password:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Chưa cấu hình tài khoản đăng nhập Feji (/admin).")
        password = decrypt_secret(cfg.encrypted_cms_password)
        client_feji = feji_admin_client or get_feji_admin_client()
        post_ids = [int(p.get("postId") or p.get("id")) for p in posts if (p.get("postId") or p.get("id")) is not None]
        if post_ids:
            deleted = await client_feji.delete_posts(target_url, cfg.cms_login_email, password, post_ids)
    elif provider == "ttc_cms":
        if not cfg.cms_login_email or not cfg.encrypted_cms_password:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Chưa cấu hình tài khoản TTC CMS.")
        password = decrypt_secret(cfg.encrypted_cms_password)
        client_ttc = ttc_cms_client or get_ttc_cms_client()
        for p in posts:
            pid = p.get("postId") or p.get("id")
            if pid is not None:
                try:
                    await client_ttc.delete_post(target_url, cfg.cms_login_email, password, int(pid))
                    deleted += 1
                except CmsApiError:
                    pass
    elif provider == "ttc_studio":
        if not cfg.cms_login_email or not cfg.encrypted_cms_password:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Chưa cấu hình tài khoản TTC Studio.")
        password = decrypt_secret(cfg.encrypted_cms_password)
        client_st = ttc_studio_client or get_ttc_studio_client()
        domain_id = str(pub.get("target_site_id") or cfg.cms_target_site_id or "")
        article_ids = [int(p["postId"]) for p in posts if p.get("postId") is not None]
        if domain_id and article_ids:
            deleted = await client_st.delete_articles(
                target_url, cfg.cms_login_email, password, domain_id=domain_id, article_ids=article_ids
            )
    else:
        if not cfg.encrypted_api_token:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST, detail="Chưa cấu hình CMS API Token."
            )
        api_token = decrypt_secret(cfg.encrypted_api_token)
        for p in posts:
            pid = p.get("postId") or p.get("id")
            if pid is not None:
                try:
                    await cms_client.delete_post(cfg.api_base_url, api_token, int(pid))
                    deleted += 1
                except CmsApiError:
                    pass

    story.status = "ready"
    story.cms_series_id = None
    story.cms_series_name = None
    story.cms_series_slug = None
    story.first_chapter_url = None
    story.publication_json = None
    story.error_message = None
    story.progress_message = f"Đã gỡ {deleted} bài khỏi CMS (sẵn sàng đăng lại)."
    db.commit()

    return StoryUnpublishOut(
        story_id=story_id,
        deleted_posts_count=deleted,
        message=f"Đã xóa {deleted} bài viết trên CMS. Truyện đã về trạng thái Sẵn sàng đăng lại.",
    )


def _serialize_story_compact_result(story: ScrapedStory) -> StoryScrapeAndPublishOut:
    pub = _loads_json(story.publication_json, None)
    verified = bool(isinstance(pub, dict) and pub.get("verified"))
    pub_cover = pub.get("cover_image_url") if isinstance(pub, dict) else None
    return StoryScrapeAndPublishOut(
        story_id=story.id,
        status=story.status,
        source_url=story.source_url,
        title=story.title,
        first_chapter_url=story.first_chapter_url,
        total_chapters=story.total_chapters,
        cover_image_url=pub_cover or story.cover_image_url,
        cover_local_path=story.cover_local_path,
        series_id=story.cms_series_id,
        series_name=story.cms_series_name,
        series_slug=story.cms_series_slug,
        detected_language=story.detected_language,
        was_translated=bool(story.was_translated),
        verified=verified,
        progress_message=story.progress_message,
        error_message=story.error_message,
    )


def get_story_compact_result(db: Session, story_id: int) -> StoryScrapeAndPublishOut:
    story = db.execute(select(ScrapedStory).where(ScrapedStory.id == story_id)).scalar_one_or_none()
    if story is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Không tìm thấy truyện.")
    return _serialize_story_compact_result(story)


def require_cms_token_configured(db: Session) -> None:
    cfg = ensure_story_config(db)
    provider = cfg.cms_provider if cfg.cms_provider in ("feji", "ttc_cms", "ttc_studio") else "feji"
    feji_mode = cfg.feji_auth_mode if cfg.feji_auth_mode in ("token", "login") else "token"
    if provider == "feji" and feji_mode == "login":
        if not cfg.cms_login_email or not cfg.encrypted_cms_password:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Chưa cấu hình Tài khoản/Email hoặc Mật khẩu đăng nhập Site Feji (/admin). Hãy mở Cài đặt CMS trước.",
            )
        return
    if provider == "ttc_cms":
        if not cfg.cms_login_email or not cfg.encrypted_cms_password:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Chưa cấu hình Email / Mật khẩu cho TTC CMS Site con. Hãy mở Cài đặt CMS trước.",
            )
        return
    if provider == "ttc_studio":
        if not cfg.cms_login_email or not cfg.encrypted_cms_password or not cfg.cms_target_site_id:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Chưa cấu hình đầy đủ tài khoản và Website đích TTC Studio. Hãy mở Cài đặt CMS trước.",
            )
        return
    if not cfg.encrypted_api_token:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Chưa cấu hình CMS API Token. Hãy mở Cài đặt CMS để nhập Token trước.",
        )


async def run_scrape_and_publish_job_by_id(
    story_id: int,
    payload: StoryScrapeAndPublishRequest,
    fetcher: StoryHttpFetcher,
    cms_client: CmsApiClient,
    *,
    ttc_cms_client: TtcCmsClient | None = None,
    ttc_studio_client: TtcStudioClient | None = None,
    feji_admin_client: FejiAdminClient | None = None,
    session_factory: sessionmaker | None = None,
    raise_on_error: bool = False,
    source_mode: str = "manual",
    auto_item_id: int | None = None,
    external_cancel_event: asyncio.Event | None = None,
) -> StoryScrapeAndPublishOut:
    factory = session_factory or SessionLocal
    scrape_req = StoryScrapeRequest(
        url=payload.url,
        download_images=payload.download_images,
        translate_to_en=payload.translate_to_en,
        delay_seconds=payload.delay_seconds,
        max_chapters=payload.max_chapters,
    )
    await run_scrape_job_by_id(
        story_id,
        scrape_req,
        fetcher,
        session_factory=factory,
        source_mode=source_mode,
        auto_item_id=auto_item_id,
        external_cancel_event=external_cancel_event,
    )

    with factory() as db:
        story = db.execute(select(ScrapedStory).where(ScrapedStory.id == story_id)).scalar_one_or_none()
        if story is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Không tìm thấy truyện sau khi cào.")
        if story.status != "ready":
            if raise_on_error:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail=story.error_message or f"Cào truyện không thành công (status={story.status}).",
                )
            return _serialize_story_compact_result(story)

        publish_req = StoryPublishRequest(
            title=payload.title,
            category_id=payload.category_id,
            tag_ids=payload.tag_ids,
            author=payload.author,
            apply_image_to_all=payload.apply_image_to_all,
            upload_images_to_cdn=payload.upload_images_to_cdn,
        )
        try:
            await publish_story(
                db,
                story_id,
                publish_req,
                cms_client,
                ttc_cms_client,
                ttc_studio_client,
                feji_admin_client,
            )
        except HTTPException as exc:
            if raise_on_error:
                raise
            story = db.execute(select(ScrapedStory).where(ScrapedStory.id == story_id)).scalar_one_or_none()
            if story is not None and not story.error_message:
                story.error_message = str(exc.detail)
                db.commit()
        db.expire_all()
        return get_story_compact_result(db, story_id)
