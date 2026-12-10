from datetime import datetime
from typing import Any, Literal
from pydantic import BaseModel, Field


CmsProviderType = Literal["feji", "ttc_cms", "ttc_studio"]
FejiAuthModeType = Literal["token", "login"]
CmsPublishStatusType = Literal["published", "draft"]
CmsStudioChapterMode = Literal["per_chapter_linked", "single_post"]


class CmsTargetSiteOut(BaseModel):
    id: str
    name: str
    domain: str | None = None


class StoryConfigOut(BaseModel):
    cms_provider: CmsProviderType = "feji"
    feji_auth_mode: FejiAuthModeType = "token"
    api_base_url: str
    website_domain: str | None = None
    has_api_token: bool
    masked_api_token: str | None = None
    has_upload_token: bool
    masked_upload_token: str | None = None
    cms_login_email: str | None = None
    has_cms_password: bool = False
    masked_cms_password: str | None = None
    cms_target_site_id: str | None = None
    cms_publish_status: CmsPublishStatusType = "published"
    cms_studio_chapter_mode: CmsStudioChapterMode = "per_chapter_linked"
    default_author: str | None = None
    default_category_id: int | None = None
    default_tag_ids: list[int] = Field(default_factory=list)
    story_output_dir: str
    auto_download_images: bool
    auto_translate_en: bool
    default_max_chapters: int | None = None
    updated_at: datetime


class StoryConfigUpdate(BaseModel):
    cms_provider: CmsProviderType | None = None
    feji_auth_mode: FejiAuthModeType | None = None
    api_base_url: str | None = None
    website_domain: str | None = None
    api_token: str | None = None
    clear_api_token: bool = False
    upload_token: str | None = None
    clear_upload_token: bool = False
    cms_login_email: str | None = None
    cms_password: str | None = None
    clear_cms_password: bool = False
    cms_target_site_id: str | None = None
    cms_publish_status: CmsPublishStatusType | None = None
    cms_studio_chapter_mode: CmsStudioChapterMode | None = None
    default_author: str | None = None
    default_category_id: int | None = None
    clear_default_category: bool = False
    default_tag_ids: list[int] | None = None
    story_output_dir: str | None = None
    auto_download_images: bool | None = None
    auto_translate_en: bool | None = None
    default_max_chapters: int | None = Field(default=None, ge=1, le=250)
    clear_default_max_chapters: bool = False


class CmsCategoryOut(BaseModel):
    id: int
    name: str


class CmsTagOut(BaseModel):
    id: int
    name: str


class CmsSeriesOut(BaseModel):
    id: int
    name: str
    slug: str | None = None
    category_id: int | None = None
    thumb: str | None = None


class CmsMetadataOut(BaseModel):
    cms_provider: CmsProviderType = "feji"
    feji_auth_mode: FejiAuthModeType | None = None
    api_base_url: str
    categories: list[CmsCategoryOut] = Field(default_factory=list)
    tags: list[CmsTagOut] = Field(default_factory=list)
    series: list[CmsSeriesOut] = Field(default_factory=list)
    sites: list[CmsTargetSiteOut] = Field(default_factory=list)
    selected_site_id: str | None = None


class SiteProfileOut(BaseModel):
    id: int
    domain: str
    parser_type: str
    recipe: dict[str, Any] = Field(default_factory=dict)
    learned_at: datetime
    updated_at: datetime


class StoryElementOut(BaseModel):
    type: str  # "text" | "heading" | "quote" | "image"
    text: str | None = None
    url: str | None = None
    local_path: str | None = None
    alt: str | None = None


class StoryChapterOut(BaseModel):
    id: int
    chapter_number: int
    title: str
    source_url: str | None = None
    featured_image_url: str | None = None
    word_count: int = 0
    elements: list[StoryElementOut] = Field(default_factory=list)


class StoryScrapeRequest(BaseModel):
    url: str = Field(..., min_length=8)
    download_images: bool | None = None
    translate_to_en: bool | None = Field(
        default=None,
        description="Bật/tắt tự dịch sang tiếng Anh (false = giữ nguyên ngôn ngữ gốc, null = theo cấu hình mặc định).",
    )
    delay_seconds: float = Field(default=0.4, ge=0.0, le=10.0)
    max_chapters: int | None = Field(
        default=None,
        ge=1,
        le=250,
        description="Giới hạn tối đa số chương cào (null = lấy theo cấu hình mặc định hoặc cào hết).",
    )


class StorySummaryOut(BaseModel):
    id: int
    source_url: str
    source_domain: str
    parser_used: str
    detected_language: str
    was_translated: bool
    title: str
    slug: str
    cover_image_url: str | None = None
    cover_local_path: str | None = None
    output_dir: str | None = None
    total_chapters: int
    status: str
    progress_message: str | None = None
    error_message: str | None = None
    ai_assisted: bool
    cms_series_name: str | None = None
    cms_series_id: int | None = None
    cms_series_slug: str | None = None
    first_chapter_url: str | None = None
    verified: bool = False
    created_at: datetime
    updated_at: datetime


class StoryDetailOut(StorySummaryOut):
    publication: dict[str, Any] | None = None
    chapters: list[StoryChapterOut] = Field(default_factory=list)


class StoryPublishRequest(BaseModel):
    title: str | None = None
    category_id: int | None = None
    tag_ids: list[int] | None = None
    author: str | None = None
    apply_image_to_all: bool = True
    upload_images_to_cdn: bool = True
    target_site_id: str | None = None
    publish_status: CmsPublishStatusType | None = None
    studio_chapter_mode: CmsStudioChapterMode | None = None


class StoryPublishResultOut(BaseModel):
    story: StoryDetailOut
    series_id: int | None = None
    series_name: str | None = None
    series_slug: str | None = None
    first_chapter_url: str | None = None
    published_post_count: int = 0
    uploaded_images_count: int = 0
    verified: bool = False
    message: str


class StoryUnpublishOut(BaseModel):
    story_id: int
    deleted_posts_count: int
    message: str


class StoryScrapeAndPublishRequest(BaseModel):
    url: str = Field(..., min_length=8)
    title: str | None = None
    category_id: int | None = None
    tag_ids: list[int] | None = None
    author: str | None = None
    download_images: bool | None = None
    translate_to_en: bool | None = Field(
        default=None,
        description="Bật/tắt tự dịch sang tiếng Anh (false = giữ nguyên ngôn ngữ gốc, null = theo cấu hình mặc định).",
    )
    apply_image_to_all: bool = True
    upload_images_to_cdn: bool = True
    delay_seconds: float = Field(default=0.4, ge=0.0, le=10.0)
    max_chapters: int | None = Field(
        default=None,
        ge=1,
        le=250,
        description="Giới hạn tối đa số chương cào (null = lấy theo cấu hình mặc định hoặc cào hết).",
    )


class StoryScrapeAndPublishOut(BaseModel):
    story_id: int
    status: str
    source_url: str
    title: str
    first_chapter_url: str | None = None
    total_chapters: int = 0
    cover_image_url: str | None = None
    cover_local_path: str | None = None
    series_id: int | None = None
    series_name: str | None = None
    series_slug: str | None = None
    detected_language: str | None = None
    was_translated: bool = False
    verified: bool = False
    progress_message: str | None = None
    error_message: str | None = None


StorySiteIssueType = Literal["scrape_error", "cms_publish_error", "missing_chapters"]
StorySiteIssueStatus = Literal["unfixed", "in_progress", "fixed"]


class StorySiteIssueCreate(BaseModel):
    url: str | None = Field(default=None, min_length=8)
    issue_type: StorySiteIssueType = "missing_chapters"
    cms_target_domain: str | None = None
    source_mode: Literal["manual", "auto"] = "manual"
    story_id: int | None = None
    auto_item_id: int | None = None
    story_title: str | None = None
    parser_used: str | None = None
    scraped_chapters: int | None = Field(default=None, ge=0)
    expected_chapters: int | None = Field(default=None, ge=1)
    error_message: str | None = None
    user_note: str | None = None


class StorySiteIssueUpdate(BaseModel):
    is_fixed: bool | None = None
    fix_note: str | None = None
    user_note: str | None = None
    expected_chapters: int | None = Field(default=None, ge=1)
    clear_expected_chapters: bool = False


class StorySiteIssueOut(BaseModel):
    id: str | int
    domain: str
    cms_target_domain: str | None = None
    sample_url: str
    issue_type: str
    source_mode: str
    story_id: int | None = None
    auto_item_id: int | None = None
    story_title: str | None = None
    parser_used: str | None = None
    scraped_chapters: int | None = None
    expected_chapters: int | None = None
    error_message: str | None = None
    user_note: str | None = None
    occurrence_count: int = 1
    status: StorySiteIssueStatus = "unfixed"
    status_label: str = "Chưa cập nhật"
    is_fixed: bool = False
    fixed_at: datetime | str | None = None
    fix_note: str | None = None
    first_seen_at: datetime | str | None = None
    last_seen_at: datetime | str | None = None
    created_at: datetime | str | None = None
    updated_at: datetime | str | None = None


class StorySiteIssueStatsOut(BaseModel):
    total: int = 0
    unfixed: int = 0
    in_progress: int = 0
    fixed: int = 0
    scrape_error_unfixed: int = 0
    cms_publish_error_unfixed: int = 0
    missing_chapters_unfixed: int = 0


class StorySiteIssueListOut(BaseModel):
    configured: bool = False
    sheet_url: str | None = None
    sync_error: str | None = None
    items: list[StorySiteIssueOut] = Field(default_factory=list)
    stats: StorySiteIssueStatsOut = Field(default_factory=StorySiteIssueStatsOut)


class IssueSheetConfigOut(BaseModel):
    sheet_url: str | None = None
    has_secret: bool = False
    masked_secret: str | None = None
    configured: bool = False
    using_env_default: bool = False


class IssueSheetConfigUpdate(BaseModel):
    sheet_url: str | None = None
    secret: str | None = None
    clear_secret: bool = False
