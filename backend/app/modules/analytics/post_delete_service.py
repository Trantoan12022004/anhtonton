import asyncio
import random
from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from app.core.meta_rate_guard import is_circuit_breaker_error
from app.core.security import decrypt_secret
from app.modules.analytics.models import FbPageState, FbReel
from app.modules.analytics.schemas import BulkDeletePostsResponse, DeletePostItemResultOut
from app.modules.analytics.service import _get_or_create_page_state, _recompute_viral_flags
from app.modules.autopost.models import AutoPostItem
from app.modules.facebook.graph_client import MetaGraphClient, MetaGraphError
from app.modules.facebook.models import FbPage, FbToken, FbTokenPage

DELETE_DELAY_MIN_SECONDS = 0.8
DELETE_DELAY_MAX_SECONDS = 1.8


def _dedupe_int_ids(raw_ids: list[int]) -> list[int]:
    seen: set[int] = set()
    ordered: list[int] = []
    for item_id in raw_ids:
        if item_id not in seen:
            seen.add(item_id)
            ordered.append(item_id)
    return ordered


def _is_not_found_error(exc: MetaGraphError) -> bool:
    msg = (exc.message or "").lower()
    if exc.code == 100 and exc.subcode == 33:
        return True
    if any(
        phrase in msg
        for phrase in (
            "does not exist",
            "has been deleted",
            "already deleted",
            "cannot be found",
            "not found",
        )
    ):
        return True
    return False


def _collect_candidate_page_tokens(
    page: FbPage,
    *,
    preferred_token_id: int | None = None,
) -> list[tuple[FbToken, str]]:
    enabled_links = [
        link
        for link in (page.token_links or [])
        if link.is_enabled and link.token is not None and not link.token.is_locked
    ]
    enabled_links.sort(
        key=lambda lnk: (
            0 if (preferred_token_id is not None and lnk.token_id == preferred_token_id) else 1,
            lnk.priority,
            lnk.token_id,
        )
    )
    candidates: list[tuple[FbToken, str]] = []
    for link in enabled_links:
        raw_page_token = (decrypt_secret(link.encrypted_page_access_token) or "").strip()
        if raw_page_token:
            candidates.append((link.token, raw_page_token))
    return candidates


def recalculate_page_state_kpis(db: Session, page_id: int) -> None:
    state = _get_or_create_page_state(db, page_id)
    remaining_reels = (
        db.execute(select(FbReel).where(FbReel.page_id == page_id)).scalars().all()
    )
    viral_count = _recompute_viral_flags(list(remaining_reels))
    state.reels_count = len(remaining_reels)
    state.total_reel_views = sum(r.views for r in remaining_reels)
    state.total_reel_engagements = sum(r.likes + r.comments + r.shares for r in remaining_reels)
    state.views_delta_24h = sum(r.views_delta_24h for r in remaining_reels)
    state.viral_reels_count = viral_count


async def _delete_fb_object_with_failover(
    graph_client: MetaGraphClient,
    candidate_tokens: list[tuple[FbToken, str]],
    object_ids: list[str],
) -> tuple[bool, str | None, str | None, MetaGraphError | None, bool, bool]:
    """Try deleting one Facebook post/reel using candidate tokens & object IDs.

    Returns:
        (deleted_ok, deleted_object_id, token_name_used, last_error, aborted_by_rate_limit, not_found_on_fb)
    """
    unique_ids = [oid.strip() for oid in dict.fromkeys(object_ids) if oid and oid.strip()]
    if not unique_ids:
        return (
            False,
            None,
            None,
            MetaGraphError("Bài viết không có ID Facebook hợp lệ để xóa."),
            False,
            False,
        )

    last_exc: MetaGraphError | None = None
    saw_not_found = False
    saw_non_not_found = False

    for token_obj, page_token in candidate_tokens:
        for oid in unique_ids:
            try:
                ok = await graph_client.delete_post(page_token, oid)
                if ok:
                    return True, oid, token_obj.name, None, False, False
                last_exc = MetaGraphError(
                    f"Meta Graph API trả về success=false khi xóa bài viết {oid}."
                )
                saw_non_not_found = True
            except MetaGraphError as exc:
                last_exc = exc
                if is_circuit_breaker_error(exc):
                    return False, oid, token_obj.name, exc, True, False
                if _is_not_found_error(exc):
                    saw_not_found = True
                else:
                    saw_non_not_found = True
                continue

    is_missing_only = saw_not_found and not saw_non_not_found
    return False, unique_ids[0], None, last_exc, False, is_missing_only


def _build_summary_message(
    *,
    total: int,
    deleted: int,
    failed: int,
    skipped: int,
    aborted_by_rate_limit: bool,
) -> str:
    if aborted_by_rate_limit:
        return (
            f"Đã xóa {deleted}/{total} bài viết, sau đó dừng sớm do Meta giới hạn tần suất "
            f"(lỗi: {failed}, bỏ qua: {skipped})."
        )
    if failed == 0 and skipped == 0:
        return f"Đã xóa thành công {deleted}/{total} bài viết trên Facebook."
    parts = [f"Đã xóa {deleted}/{total} bài viết"]
    if failed > 0:
        parts.append(f"{failed} lỗi")
    if skipped > 0:
        parts.append(f"{skipped} bỏ qua")
    return " · ".join(parts) + "."


def _load_pages_map(db: Session, page_ids: set[int]) -> dict[int, FbPage]:
    if not page_ids:
        return {}
    pages = (
        db.execute(
            select(FbPage)
            .options(selectinload(FbPage.token_links).selectinload(FbTokenPage.token))
            .where(FbPage.id.in_(page_ids))
        )
        .scalars()
        .all()
    )
    return {p.id: p for p in pages}


async def bulk_delete_analytics_reels(
    db: Session,
    reel_ids: list[int],
    graph_client: MetaGraphClient,
    *,
    remove_local_if_missing_on_fb: bool = False,
    skip_delays: bool = False,
) -> BulkDeletePostsResponse:
    ordered_ids = _dedupe_int_ids(reel_ids)
    reels = (
        db.execute(select(FbReel).where(FbReel.id.in_(ordered_ids))).scalars().all()
    )
    reel_by_id = {r.id: r for r in reels}
    pages_by_id = _load_pages_map(db, {r.page_id for r in reels})

    # Preload any linked AutoPostItem rows matching these fb_reel_ids for fallback fb_post_id & status sync
    fb_reel_ids = [r.fb_reel_id for r in reels if r.fb_reel_id]
    linked_items_by_fb_id: dict[str, list[AutoPostItem]] = {}
    if fb_reel_ids:
        linked_items = (
            db.execute(select(AutoPostItem).where(AutoPostItem.fb_reel_id.in_(fb_reel_ids)))
            .scalars()
            .all()
        )
        for item in linked_items:
            if item.fb_reel_id:
                linked_items_by_fb_id.setdefault(item.fb_reel_id, []).append(item)

    results: list[DeletePostItemResultOut] = []
    deleted_count = 0
    failed_count = 0
    skipped_count = 0
    aborted_by_rate_limit = False
    affected_page_ids: set[int] = set()
    remote_calls_made = 0

    for rid in ordered_ids:
        reel = reel_by_id.get(rid)
        if reel is None:
            skipped_count += 1
            results.append(
                DeletePostItemResultOut(
                    target_id=rid,
                    page_id=None,
                    page_name="—",
                    fb_object_id=None,
                    title=f"Reel #{rid}",
                    status="skipped",
                    message="Không tìm thấy bài viết trong cơ sở dữ liệu cục bộ (có thể đã bị xóa trước đó).",
                )
            )
            continue

        page = pages_by_id.get(reel.page_id)
        page_name = page.name if page is not None else f"Page #{reel.page_id}"
        title = (reel.description or f"Reel #{reel.fb_reel_id[-6:]}").strip()

        if aborted_by_rate_limit:
            skipped_count += 1
            results.append(
                DeletePostItemResultOut(
                    target_id=reel.id,
                    page_id=reel.page_id,
                    page_name=page_name,
                    fb_object_id=reel.fb_reel_id,
                    title=title,
                    status="skipped",
                    message="Đã dừng sớm do Meta giới hạn tần suất (Rate Limit / Action Block).",
                )
            )
            continue

        if page is None:
            failed_count += 1
            results.append(
                DeletePostItemResultOut(
                    target_id=reel.id,
                    page_id=reel.page_id,
                    page_name=page_name,
                    fb_object_id=reel.fb_reel_id,
                    title=title,
                    status="failed",
                    message="Không tìm thấy thông tin Fanpage của bài viết này.",
                )
            )
            continue

        linked_items = linked_items_by_fb_id.get(reel.fb_reel_id, [])
        preferred_token_id = next((it.token_id for it in linked_items if it.token_id is not None), None)
        candidate_tokens = _collect_candidate_page_tokens(page, preferred_token_id=preferred_token_id)
        if not candidate_tokens:
            failed_count += 1
            results.append(
                DeletePostItemResultOut(
                    target_id=reel.id,
                    page_id=reel.page_id,
                    page_name=page_name,
                    fb_object_id=reel.fb_reel_id,
                    title=title,
                    status="failed",
                    message=f"Fanpage '{page_name}' chưa có Token hoạt động nào đang bật để xóa bài.",
                )
            )
            continue

        if remote_calls_made > 0 and not skip_delays:
            await asyncio.sleep(random.uniform(DELETE_DELAY_MIN_SECONDS, DELETE_DELAY_MAX_SECONDS))
        remote_calls_made += 1

        candidate_object_ids = [reel.fb_reel_id]
        for it in linked_items:
            if it.fb_post_id and it.fb_post_id not in candidate_object_ids:
                candidate_object_ids.append(it.fb_post_id)

        ok, used_oid, token_name, exc, rate_abort, not_found = await _delete_fb_object_with_failover(
            graph_client, candidate_tokens, candidate_object_ids
        )

        if ok:
            db.delete(reel)
            for it in linked_items:
                if it.status == "published":
                    it.status = "deleted"
            affected_page_ids.add(page.id)
            deleted_count += 1
            results.append(
                DeletePostItemResultOut(
                    target_id=rid,
                    page_id=page.id,
                    page_name=page_name,
                    fb_object_id=used_oid or reel.fb_reel_id,
                    title=title,
                    status="deleted",
                    removed_on_fb=True,
                    removed_locally=True,
                    token_used=token_name,
                    message="Đã xóa bài viết khỏi Facebook và cập nhật danh sách cục bộ.",
                )
            )
            continue

        if rate_abort:
            aborted_by_rate_limit = True
            failed_count += 1
            results.append(
                DeletePostItemResultOut(
                    target_id=rid,
                    page_id=page.id,
                    page_name=page_name,
                    fb_object_id=used_oid or reel.fb_reel_id,
                    title=title,
                    status="failed",
                    token_used=token_name,
                    error_code=exc.code if exc else None,
                    message=(exc.format_short() if exc else "Meta giới hạn tần suất khi xóa bài viết."),
                )
            )
            continue

        if not_found and remove_local_if_missing_on_fb:
            db.delete(reel)
            for it in linked_items:
                if it.status == "published":
                    it.status = "deleted"
            affected_page_ids.add(page.id)
            deleted_count += 1
            results.append(
                DeletePostItemResultOut(
                    target_id=rid,
                    page_id=page.id,
                    page_name=page_name,
                    fb_object_id=used_oid or reel.fb_reel_id,
                    title=title,
                    status="deleted",
                    removed_on_fb=False,
                    removed_locally=True,
                    not_found_on_fb=True,
                    error_code=exc.code if exc else None,
                    message="Facebook báo bài viết không tồn tại — đã dọn khỏi danh sách cục bộ.",
                )
            )
            continue

        failed_count += 1
        err_msg = exc.format_short() if exc else "Không thể xóa bài viết trên Facebook."
        if not_found:
            err_msg += " (Nếu bài đã bị xóa trực tiếp trên Facebook, hãy bật tùy chọn dọn cục bộ.)"
        results.append(
            DeletePostItemResultOut(
                target_id=rid,
                page_id=page.id,
                page_name=page_name,
                fb_object_id=used_oid or reel.fb_reel_id,
                title=title,
                status="failed",
                not_found_on_fb=not_found,
                error_code=exc.code if exc else None,
                message=err_msg,
            )
        )

    if affected_page_ids:
        db.flush()
        for pid in affected_page_ids:
            recalculate_page_state_kpis(db, pid)
        db.commit()

    return BulkDeletePostsResponse(
        total_requested=len(ordered_ids),
        deleted_count=deleted_count,
        failed_count=failed_count,
        skipped_count=skipped_count,
        aborted_by_rate_limit=aborted_by_rate_limit,
        results=results,
        message=_build_summary_message(
            total=len(ordered_ids),
            deleted=deleted_count,
            failed=failed_count,
            skipped=skipped_count,
            aborted_by_rate_limit=aborted_by_rate_limit,
        ),
    )


async def bulk_delete_autopost_items(
    db: Session,
    item_ids: list[int],
    graph_client: MetaGraphClient,
    *,
    remove_local_if_missing_on_fb: bool = False,
    skip_delays: bool = False,
) -> BulkDeletePostsResponse:
    ordered_ids = _dedupe_int_ids(item_ids)
    items = (
        db.execute(select(AutoPostItem).where(AutoPostItem.id.in_(ordered_ids)))
        .scalars()
        .all()
    )
    item_by_id = {it.id: it for it in items}
    pages_by_id = _load_pages_map(db, {it.page_id for it in items if it.page_id is not None})

    fb_reel_ids = [it.fb_reel_id for it in items if it.fb_reel_id]
    reels_by_fb_id: dict[str, FbReel] = {}
    if fb_reel_ids:
        matched_reels = (
            db.execute(select(FbReel).where(FbReel.fb_reel_id.in_(fb_reel_ids)))
            .scalars()
            .all()
        )
        reels_by_fb_id = {r.fb_reel_id: r for r in matched_reels}

    results: list[DeletePostItemResultOut] = []
    deleted_count = 0
    failed_count = 0
    skipped_count = 0
    aborted_by_rate_limit = False
    affected_page_ids: set[int] = set()
    dirty = False
    remote_calls_made = 0

    for item_id in ordered_ids:
        item = item_by_id.get(item_id)
        if item is None:
            skipped_count += 1
            results.append(
                DeletePostItemResultOut(
                    target_id=item_id,
                    page_id=None,
                    page_name="—",
                    fb_object_id=None,
                    title=f"Bài đăng #{item_id}",
                    status="skipped",
                    message="Không tìm thấy mục bài đăng trong lịch sử Auto Post.",
                )
            )
            continue

        page = pages_by_id.get(item.page_id) if item.page_id is not None else None
        page_name = page.name if page is not None else f"Page #{item.page_id}"
        title = (item.caption_used or f"Bài đăng #{item.id}").strip()
        if len(title) > 100:
            title = title[:97] + "..."
        primary_fb_id = item.fb_reel_id or item.fb_post_id

        if item.status == "deleted":
            skipped_count += 1
            results.append(
                DeletePostItemResultOut(
                    target_id=item.id,
                    page_id=item.page_id,
                    page_name=page_name,
                    fb_object_id=primary_fb_id,
                    title=title,
                    status="skipped",
                    message="Bài viết này đã được xóa trước đó.",
                )
            )
            continue

        if item.status != "published" or not primary_fb_id:
            skipped_count += 1
            results.append(
                DeletePostItemResultOut(
                    target_id=item.id,
                    page_id=item.page_id,
                    page_name=page_name,
                    fb_object_id=primary_fb_id,
                    title=title,
                    status="skipped",
                    message="Chỉ có thể xóa các bài viết đã đăng thành công lên Facebook.",
                )
            )
            continue

        if aborted_by_rate_limit:
            skipped_count += 1
            results.append(
                DeletePostItemResultOut(
                    target_id=item.id,
                    page_id=item.page_id,
                    page_name=page_name,
                    fb_object_id=primary_fb_id,
                    title=title,
                    status="skipped",
                    message="Đã dừng sớm do Meta giới hạn tần suất (Rate Limit / Action Block).",
                )
            )
            continue

        if page is None:
            failed_count += 1
            results.append(
                DeletePostItemResultOut(
                    target_id=item.id,
                    page_id=item.page_id,
                    page_name=page_name,
                    fb_object_id=primary_fb_id,
                    title=title,
                    status="failed",
                    message="Fanpage không còn tồn tại trong hệ thống nên không lấy được Page Token.",
                )
            )
            continue

        candidate_tokens = _collect_candidate_page_tokens(page, preferred_token_id=item.token_id)
        if not candidate_tokens:
            failed_count += 1
            results.append(
                DeletePostItemResultOut(
                    target_id=item.id,
                    page_id=page.id,
                    page_name=page_name,
                    fb_object_id=primary_fb_id,
                    title=title,
                    status="failed",
                    message=f"Fanpage '{page_name}' chưa có Token hoạt động nào đang bật để xóa bài.",
                )
            )
            continue

        if remote_calls_made > 0 and not skip_delays:
            await asyncio.sleep(random.uniform(DELETE_DELAY_MIN_SECONDS, DELETE_DELAY_MAX_SECONDS))
        remote_calls_made += 1

        candidate_object_ids = [oid for oid in (item.fb_reel_id, item.fb_post_id) if oid]
        ok, used_oid, token_name, exc, rate_abort, not_found = await _delete_fb_object_with_failover(
            graph_client, candidate_tokens, candidate_object_ids
        )

        if ok:
            item.status = "deleted"
            dirty = True
            matched_reel = reels_by_fb_id.pop(item.fb_reel_id, None) if item.fb_reel_id else None
            if matched_reel is not None:
                affected_page_ids.add(matched_reel.page_id)
                db.delete(matched_reel)
            deleted_count += 1
            results.append(
                DeletePostItemResultOut(
                    target_id=item.id,
                    page_id=page.id,
                    page_name=page_name,
                    fb_object_id=used_oid or primary_fb_id,
                    title=title,
                    status="deleted",
                    removed_on_fb=True,
                    removed_locally=True,
                    token_used=token_name,
                    message="Đã xóa bài viết khỏi Facebook và đồng bộ trạng thái.",
                )
            )
            continue

        if rate_abort:
            aborted_by_rate_limit = True
            failed_count += 1
            results.append(
                DeletePostItemResultOut(
                    target_id=item.id,
                    page_id=page.id,
                    page_name=page_name,
                    fb_object_id=used_oid or primary_fb_id,
                    title=title,
                    status="failed",
                    token_used=token_name,
                    error_code=exc.code if exc else None,
                    message=(exc.format_short() if exc else "Meta giới hạn tần suất khi xóa bài viết."),
                )
            )
            continue

        if not_found and remove_local_if_missing_on_fb:
            item.status = "deleted"
            dirty = True
            matched_reel = reels_by_fb_id.pop(item.fb_reel_id, None) if item.fb_reel_id else None
            if matched_reel is not None:
                affected_page_ids.add(matched_reel.page_id)
                db.delete(matched_reel)
            deleted_count += 1
            results.append(
                DeletePostItemResultOut(
                    target_id=item.id,
                    page_id=page.id,
                    page_name=page_name,
                    fb_object_id=used_oid or primary_fb_id,
                    title=title,
                    status="deleted",
                    removed_on_fb=False,
                    removed_locally=True,
                    not_found_on_fb=True,
                    error_code=exc.code if exc else None,
                    message="Facebook báo bài viết không tồn tại — đã đánh dấu đã xóa ở cục bộ.",
                )
            )
            continue

        failed_count += 1
        err_msg = exc.format_short() if exc else "Không thể xóa bài viết trên Facebook."
        if not_found:
            err_msg += " (Nếu bài đã bị xóa trực tiếp trên Facebook, hãy bật tùy chọn dọn cục bộ.)"
        results.append(
            DeletePostItemResultOut(
                target_id=item.id,
                page_id=page.id,
                page_name=page_name,
                fb_object_id=used_oid or primary_fb_id,
                title=title,
                status="failed",
                not_found_on_fb=not_found,
                error_code=exc.code if exc else None,
                message=err_msg,
            )
        )

    if dirty or affected_page_ids:
        db.flush()
        for pid in affected_page_ids:
            recalculate_page_state_kpis(db, pid)
        db.commit()

    return BulkDeletePostsResponse(
        total_requested=len(ordered_ids),
        deleted_count=deleted_count,
        failed_count=failed_count,
        skipped_count=skipped_count,
        aborted_by_rate_limit=aborted_by_rate_limit,
        results=results,
        message=_build_summary_message(
            total=len(ordered_ids),
            deleted=deleted_count,
            failed=failed_count,
            skipped=skipped_count,
            aborted_by_rate_limit=aborted_by_rate_limit,
        ),
    )
