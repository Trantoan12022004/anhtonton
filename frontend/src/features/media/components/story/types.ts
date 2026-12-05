export interface StoryConfig {
  api_base_url: string;
  website_domain: string | null;
  has_api_token: boolean;
  masked_api_token: string | null;
  has_upload_token: boolean;
  masked_upload_token: string | null;
  default_author: string | null;
  default_category_id: number | null;
  default_tag_ids: number[];
  story_output_dir: string;
  auto_download_images: boolean;
  auto_translate_en: boolean;
  updated_at: string;
}

export interface StoryConfigUpdatePayload {
  api_base_url?: string;
  website_domain?: string | null;
  api_token?: string;
  clear_api_token?: boolean;
  upload_token?: string;
  clear_upload_token?: boolean;
  default_author?: string | null;
  default_category_id?: number | null;
  clear_default_category?: boolean;
  default_tag_ids?: number[];
  story_output_dir?: string;
  auto_download_images?: boolean;
  auto_translate_en?: boolean;
}

export interface CmsCategory {
  id: number;
  name: string;
}

export interface CmsTag {
  id: number;
  name: string;
}

export interface CmsSeries {
  id: number;
  name: string;
  slug: string | null;
  category_id: number | null;
  thumb: string | null;
}

export interface CmsMetadata {
  api_base_url: string;
  categories: CmsCategory[];
  tags: CmsTag[];
  series: CmsSeries[];
}

export interface SiteProfile {
  id: number;
  domain: string;
  parser_type: string;
  recipe: Record<string, unknown>;
  learned_at: string;
  updated_at: string;
}

export interface StoryElement {
  type: "text" | "heading" | "quote" | "image" | string;
  text: string | null;
  url: string | null;
  local_path: string | null;
  alt: string | null;
}

export interface StoryChapterItem {
  id: number;
  chapter_number: number;
  title: string;
  source_url: string | null;
  featured_image_url: string | null;
  word_count: number;
  elements: StoryElement[];
}

export interface StorySummary {
  id: number;
  source_url: string;
  source_domain: string;
  parser_used: string;
  detected_language: string;
  was_translated: boolean;
  title: string;
  slug: string;
  cover_image_url: string | null;
  cover_local_path: string | null;
  output_dir: string | null;
  total_chapters: number;
  status:
    | "extracting"
    | "ready"
    | "publishing"
    | "verifying"
    | "published"
    | "uncertain"
    | "failed"
    | string;
  progress_message: string | null;
  error_message: string | null;
  ai_assisted: boolean;
  cms_series_name: string | null;
  cms_series_id: number | null;
  cms_series_slug: string | null;
  first_chapter_url: string | null;
  verified: boolean;
  created_at: string;
  updated_at: string;
}

export interface StoryDetail extends StorySummary {
  publication: Record<string, unknown> | null;
  chapters: StoryChapterItem[];
}

export interface StoryScrapePayload {
  url: string;
  download_images?: boolean;
  translate_to_en?: boolean;
  delay_seconds?: number;
}

export interface StoryPublishPayload {
  title?: string | null;
  category_id?: number | null;
  tag_ids?: number[] | null;
  author?: string | null;
  apply_image_to_all?: boolean;
  upload_images_to_cdn?: boolean;
}

export interface StoryPublishResult {
  story: StoryDetail;
  series_id: number | null;
  series_name: string | null;
  series_slug: string | null;
  first_chapter_url: string | null;
  published_post_count: number;
  uploaded_images_count: number;
  verified: boolean;
  message: string;
}

export interface StoryUnpublishResult {
  story_id: number;
  deleted_posts_count: number;
  message: string;
}

export interface StoryScrapeAndPublishPayload {
  url: string;
  title?: string | null;
  category_id?: number | null;
  tag_ids?: number[] | null;
  author?: string | null;
  download_images?: boolean;
  translate_to_en?: boolean;
  apply_image_to_all?: boolean;
  upload_images_to_cdn?: boolean;
  delay_seconds?: number;
}

export interface StoryScrapeAndPublishResult {
  story_id: number;
  status: StorySummary["status"];
  source_url: string;
  title: string;
  first_chapter_url: string | null;
  total_chapters: number;
  cover_image_url: string | null;
  cover_local_path: string | null;
  series_id: number | null;
  series_name: string | null;
  series_slug: string | null;
  detected_language?: string | null;
  was_translated?: boolean;
  verified: boolean;
  progress_message: string | null;
  error_message: string | null;
}

export type StorySiteIssueType = "scrape_error" | "cms_publish_error" | "missing_chapters";
export type StorySiteIssueStatus = "unfixed" | "in_progress" | "fixed";
export type StorySiteSourceMode = "manual" | "auto";

export interface StorySiteIssue {
  id: string | number;
  domain: string;
  cms_target_domain: string | null;
  sample_url: string;
  issue_type: StorySiteIssueType | string;
  source_mode: StorySiteSourceMode | string;
  story_id: number | null;
  auto_item_id: number | null;
  story_title: string | null;
  parser_used: string | null;
  scraped_chapters: number | null;
  expected_chapters: number | null;
  error_message: string | null;
  user_note: string | null;
  occurrence_count: number;
  status: StorySiteIssueStatus;
  status_label: string;
  is_fixed: boolean;
  fixed_at: string | null;
  fix_note: string | null;
  first_seen_at: string | null;
  last_seen_at: string | null;
  created_at: string | null;
  updated_at: string | null;
}

export interface StorySiteIssueStats {
  total: number;
  unfixed: number;
  in_progress: number;
  fixed: number;
  scrape_error_unfixed: number;
  cms_publish_error_unfixed: number;
  missing_chapters_unfixed: number;
}

export interface StorySiteIssueList {
  configured: boolean;
  sheet_url: string | null;
  sync_error: string | null;
  items: StorySiteIssue[];
  stats: StorySiteIssueStats;
}

export interface StorySiteIssueCreatePayload {
  url?: string | null;
  issue_type?: StorySiteIssueType;
  cms_target_domain?: string | null;
  source_mode?: StorySiteSourceMode;
  story_id?: number | null;
  auto_item_id?: number | null;
  story_title?: string | null;
  parser_used?: string | null;
  scraped_chapters?: number | null;
  expected_chapters?: number | null;
  error_message?: string | null;
  user_note?: string | null;
}

export interface StorySiteIssueUpdatePayload {
  is_fixed?: boolean;
  fix_note?: string | null;
  user_note?: string | null;
  expected_chapters?: number | null;
  clear_expected_chapters?: boolean;
}
