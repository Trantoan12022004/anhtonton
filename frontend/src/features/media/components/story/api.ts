import { apiDelete, apiGet, apiPatch, apiPost } from "../../../../shared/api/client";
import type {
  CmsMetadata,
  SiteProfile,
  StoryConfig,
  StoryConfigUpdatePayload,
  StoryDetail,
  StoryPublishPayload,
  StoryPublishResult,
  StoryScrapeAndPublishPayload,
  StoryScrapeAndPublishResult,
  StoryScrapePayload,
  StorySummary,
  StoryUnpublishResult,
} from "./types";

export function fetchStoryConfig(): Promise<StoryConfig> {
  return apiGet<StoryConfig>("/stories/config");
}

export function updateStoryConfig(payload: StoryConfigUpdatePayload): Promise<StoryConfig> {
  return apiPatch<StoryConfig>("/stories/config", payload);
}

export function connectCmsMetadata(): Promise<CmsMetadata> {
  return apiPost<CmsMetadata>("/stories/cms/connect");
}

export function fetchSiteProfiles(): Promise<SiteProfile[]> {
  return apiGet<SiteProfile[]>("/stories/site-profiles");
}

export function deleteSiteProfile(profileId: number): Promise<void> {
  return apiDelete(`/stories/site-profiles/${profileId}`);
}

export function startStoryScrape(payload: StoryScrapePayload): Promise<StoryDetail> {
  return apiPost<StoryDetail>("/stories/scrape", payload);
}

export function cancelStoryScrape(storyId: number): Promise<{ cancelled: boolean }> {
  return apiPost<{ cancelled: boolean }>(`/stories/${storyId}/cancel`);
}

export function fetchStories(limit = 50): Promise<StorySummary[]> {
  return apiGet<StorySummary[]>(`/stories?limit=${limit}`);
}

export function fetchStoryDetail(storyId: number): Promise<StoryDetail> {
  return apiGet<StoryDetail>(`/stories/${storyId}`);
}

export function deleteStory(storyId: number): Promise<void> {
  return apiDelete(`/stories/${storyId}`);
}

export function publishStory(
  storyId: number,
  payload: StoryPublishPayload,
): Promise<StoryPublishResult> {
  return apiPost<StoryPublishResult>(`/stories/${storyId}/publish`, payload);
}

export function verifyStoryPublication(storyId: number): Promise<StoryPublishResult> {
  return apiPost<StoryPublishResult>(`/stories/${storyId}/verify`);
}

export function unpublishStory(storyId: number): Promise<StoryUnpublishResult> {
  return apiPost<StoryUnpublishResult>(`/stories/${storyId}/unpublish`);
}

export function scrapeAndPublishStory(
  payload: StoryScrapeAndPublishPayload,
  options?: { background?: boolean },
): Promise<StoryScrapeAndPublishResult> {
  const query = options?.background ? "?background=true" : "";
  return apiPost<StoryScrapeAndPublishResult>(`/stories/scrape-and-publish${query}`, payload);
}

export function fetchStoryCompactResult(storyId: number): Promise<StoryScrapeAndPublishResult> {
  return apiGet<StoryScrapeAndPublishResult>(`/stories/${storyId}/result`);
}
