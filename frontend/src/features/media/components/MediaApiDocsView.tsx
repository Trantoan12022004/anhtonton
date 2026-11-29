import { useEffect, useState } from "react";
import {
  BookOpen,
  Check,
  ChevronDown,
  ChevronUp,
  Code2,
  Copy,
  Download,
  ExternalLink,
  Film,
  Play,
  RefreshCw,
  Terminal,
} from "lucide-react";
import { getBackendBaseUrl } from "../../../shared/api/client";
import { fetchDownloadJob, startVideoDownload } from "../../../shared/components/media";
import { scrapeAndPublishStory } from "./story/api";

type ApiCategory = "all" | "stories" | "downloads" | "library";
type SnippetLang = "curl" | "powershell" | "python" | "javascript";

interface ParamDoc {
  name: string;
  location: "body" | "query" | "path";
  type: string;
  required: boolean;
  description: string;
}

interface EndpointDoc {
  id: string;
  category: Exclude<ApiCategory, "all">;
  method: "GET" | "POST" | "PATCH" | "DELETE";
  path: string;
  title: string;
  badge?: string;
  summary: string;
  usageNotes: string[];
  params: ParamDoc[];
  sampleRequest?: Record<string, unknown>;
  sampleResponse: Record<string, unknown>;
  queryHint?: string;
}

const ENDPOINTS: EndpointDoc[] = [
  {
    id: "story-scrape-and-publish",
    category: "stories",
    method: "POST",
    path: "/stories/scrape-and-publish",
    title: "Cào trọn bộ & Đăng truyện (1 lệnh duy nhất)",
    badge: "Khuyên dùng",
    summary:
      "Truyền vào 1 link chương bất kỳ của truyện gốc → hệ thống tự lùi về Chương 1, cào trọn bộ lưu về media/story, tự tạo Series mới (thêm hậu tố nếu trùng tên), đăng lên CMS, xác minh và trả về Link Chap 1, Tổng số chương và Ảnh bìa.",
    usageNotes: [
      "Trước khi gọi cần đã lưu CMS API Token trong nút 'Cấu hình CMS & AI' (chỉ cần lưu 1 lần, các lần sau gọi thẳng bằng mỗi trường url).",
      "Mặc định (background=false) API chạy non-blocking và trả kết quả hoàn chỉnh ngay trong 1 request. Nếu muốn không giữ kết nối lâu, thêm ?background=true rồi poll GET /stories/{story_id}/result.",
      "Nếu đã cấu hình Upload CDN Token (bsu_...), cover_image_url sẽ tự động trả về link CDN bền vững; luôn có thêm cover_local_path là đường dẫn ảnh trên ổ cứng.",
    ],
    params: [
      {
        name: "url",
        location: "body",
        type: "string",
        required: true,
        description: "Link 1 chương bất kỳ của truyện gốc (ví dụ .../chapter-2).",
      },
      {
        name: "background",
        location: "query",
        type: "boolean",
        required: false,
        description: "Mặc định false (chờ hoàn tất). Đặt true để chạy nền và lấy story_id về poll.",
      },
      {
        name: "category_id",
        location: "body",
        type: "integer | null",
        required: false,
        description: "ID danh mục CMS. Bỏ trống sẽ lấy danh mục mặc định trong Cấu hình CMS.",
      },
      {
        name: "tag_ids",
        location: "body",
        type: "integer[] | null",
        required: false,
        description: "Danh sách ID tag CMS. Bỏ trống sẽ lấy tags mặc định.",
      },
      {
        name: "upload_images_to_cdn",
        location: "body",
        type: "boolean",
        required: false,
        description: "Mặc định true (upload ảnh lên CDN blog nếu đã nhập bsu_ token).",
      },
      {
        name: "translate_to_en",
        location: "body",
        type: "boolean | null",
        required: false,
        description:
          "Bật/tắt tự dịch sang tiếng Anh. Đặt false để giữ nguyên ngôn ngữ gốc (không dịch); để null/trống để lấy theo cài đặt mặc định.",
      },
    ],
    sampleRequest: {
      url: "https://corenews.treeiq.biz/blog/my-story-slug/chapter-2",
      translate_to_en: false,
    },
    sampleResponse: {
      story_id: 12,
      status: "published",
      source_url: "https://corenews.treeiq.biz/blog/my-story-slug/chapter-2",
      title: "My Birthday Cake Story",
      first_chapter_url: "https://vmteasyaz.feji.io/my-birthday-cake-story-ch-1",
      total_chapters: 10,
      cover_image_url: "https://cdn.igallery.blog/uploads/cover.jpg",
      cover_local_path: "C:\\anhtonton\\backend\\media\\story\\my-birthday-cake-story\\cover.jpg",
      series_id: 45,
      series_name: "My Birthday Cake Story",
      series_slug: "my-birthday-cake-story",
      detected_language: "en",
      was_translated: false,
      verified: true,
      progress_message: "Đã đăng & xác minh 10 chương thành công.",
      error_message: null,
    },
  },
  {
    id: "story-result",
    category: "stories",
    method: "GET",
    path: "/stories/{story_id}/result",
    title: "Tra kết quả gọn (Link Chap 1, Tổng chương, Ảnh bìa)",
    summary:
      "Lấy lại thông tin tóm tắt gồm first_chapter_url, total_chapters, cover_image_url, cover_local_path và trạng thái tiến độ của một truyện theo story_id (dùng để poll khi gọi ?background=true hoặc tra lại truyện đã đăng).",
    usageNotes: [
      "Khi gọi scrape-and-publish?background=true, poll endpoint này mỗi 2–3 giây cho đến khi status là 'published', 'ready' hoặc 'failed'.",
    ],
    params: [
      {
        name: "story_id",
        location: "path",
        type: "integer",
        required: true,
        description: "ID truyện trả về từ API /stories/scrape-and-publish hoặc /stories/scrape.",
      },
    ],
    sampleResponse: {
      story_id: 12,
      status: "published",
      source_url: "https://corenews.treeiq.biz/blog/my-story-slug/chapter-2",
      title: "My Birthday Cake Story",
      first_chapter_url: "https://vmteasyaz.feji.io/my-birthday-cake-story-ch-1",
      total_chapters: 10,
      cover_image_url: "https://cdn.igallery.blog/uploads/cover.jpg",
      cover_local_path: "C:\\anhtonton\\backend\\media\\story\\my-birthday-cake-story\\cover.jpg",
      series_id: 45,
      series_name: "My Birthday Cake Story",
      series_slug: "my-birthday-cake-story",
      verified: true,
      progress_message: "Đã đăng & xác minh 10 chương thành công.",
      error_message: null,
    },
  },
  {
    id: "story-scrape-only",
    category: "stories",
    method: "POST",
    path: "/stories/scrape",
    title: "Chỉ cào truyện về máy (chưa đăng CMS)",
    summary:
      "Cào toàn bộ các chương của truyện và lưu vào thư mục media/story/<slug>/ cùng SQLite. Phù hợp khi bạn muốn duyệt/kiểm tra nội dung trước rồi mới gọi POST /stories/{story_id}/publish.",
    usageNotes: [
      "Mặc định trả về 202 Accepted và chạy nền; thêm ?inline=true nếu muốn đợi cào xong rồi mới trả response.",
    ],
    params: [
      {
        name: "url",
        location: "body",
        type: "string",
        required: true,
        description: "Link 1 chương bất kỳ của truyện nguồn.",
      },
      {
        name: "inline",
        location: "query",
        type: "boolean",
        required: false,
        description: "Mặc định false (chạy nền). Đặt true để chờ cào xong mới trả về.",
      },
      {
        name: "translate_to_en",
        location: "body",
        type: "boolean | null",
        required: false,
        description:
          "Bật/tắt tự dịch sang tiếng Anh. Đặt false để tắt tự dịch (giữ nguyên ngôn ngữ gốc); để null/trống để lấy theo cài đặt mặc định.",
      },
      {
        name: "force_relearn",
        location: "body",
        type: "boolean",
        required: false,
        description: "Mặc định false. Đặt true để ép Antigravity CLI (agy) học lại cấu trúc domain.",
      },
    ],
    sampleRequest: {
      url: "https://corenews.treeiq.biz/blog/my-story-slug/chapter-2",
      translate_to_en: false,
      force_relearn: false,
    },
    sampleResponse: {
      id: 12,
      title: "My Birthday Cake Story",
      status: "ready",
      total_chapters: 10,
      cover_image_url: "https://cdn.treeiq.biz/cover.jpg",
      cover_local_path: "C:\\anhtonton\\backend\\media\\story\\my-birthday-cake-story\\cover.jpg",
      output_dir: "C:\\anhtonton\\backend\\media\\story\\my-birthday-cake-story",
      detected_language: "en",
      was_translated: false,
    },
  },
  {
    id: "media-downloads-create",
    category: "downloads",
    method: "POST",
    path: "/media/downloads",
    title: "Tải 1 hoặc nhiều Video / Reels Facebook chất lượng cao nhất",
    badge: "API dùng chung",
    summary:
      "Nhận danh sách link Facebook Reels / video, tải chất lượng cao nhất bằng yt-dlp + FFmpeg, tự đặt tên theo STT (1.mp4, 2.mp4...) và lưu vào thư mục media/reels_download (hoặc thư mục tuỳ chỉnh).",
    usageNotes: [
      "Mặc định trả về 202 Accepted cùng job id và tải bất đồng bộ song song ở nền. Poll GET /media/downloads/{job_id} để lấy tiến độ và đường dẫn file đã lưu.",
      "Nếu tính năng khác muốn gọi đồng bộ chờ tải xong 1–2 video rồi dùng ngay, truyền thêm ?inline=true vào URL.",
      "naming_mode hỗ trợ 3 kiểu: 'continue' (đánh STT tiếp nối số lớn nhất đang có), 'batch_folder' (tạo thư mục con theo ngày giờ, đánh từ 1.mp4), 'overwrite' (ghi đè từ 1.mp4).",
    ],
    params: [
      {
        name: "urls",
        location: "body",
        type: "string[]",
        required: true,
        description: "Mảng 1 hoặc nhiều đường dẫn Reels/Video Facebook (thứ tự trong mảng là STT đặt tên file).",
      },
      {
        name: "output_dir",
        location: "body",
        type: "string | null",
        required: false,
        description: "Đường dẫn thư mục lưu tuỳ chỉnh. Bỏ trống sẽ lưu vào reels_download mặc định.",
      },
      {
        name: "naming_mode",
        location: "body",
        type: "\"continue\" | \"batch_folder\" | \"overwrite\"",
        required: false,
        description: "Quy tắc đánh số STT tên video. Bỏ trống sẽ lấy theo cấu hình mặc định.",
      },
      {
        name: "start_index",
        location: "body",
        type: "integer | null",
        required: false,
        description: "Số STT bắt đầu tuỳ chỉnh (>= 1). Bỏ trống hệ thống tự tính theo naming_mode.",
      },
      {
        name: "inline",
        location: "query",
        type: "boolean",
        required: false,
        description: "Mặc định false (chạy nền). Đặt true để chờ tải xong toàn bộ rồi mới trả response.",
      },
    ],
    sampleRequest: {
      urls: [
        "https://www.facebook.com/reel/1793608068422373",
        "https://www.facebook.com/reel/9876543210123456",
      ],
      naming_mode: "continue",
    },
    sampleResponse: {
      id: 7,
      status: "queued",
      output_dir: "C:\\anhtonton\\backend\\media\\reels_download",
      naming_mode: "continue",
      total_items: 2,
      completed_items: 0,
      failed_items: 0,
      items: [
        {
          id: 15,
          index_number: 1,
          source_url: "https://www.facebook.com/reel/1793608068422373",
          status: "queued",
          saved_filename: null,
          saved_path: null,
        },
      ],
    },
  },
  {
    id: "media-downloads-get",
    category: "downloads",
    method: "GET",
    path: "/media/downloads/{job_id}",
    title: "Kiểm tra tiến độ & lấy đường dẫn video đã tải",
    summary:
      "Trả về trạng thái tổng của job tải video (queued / running / completed / partial / failed) kèm chi tiết từng video: progress_percent, saved_filename, saved_path, duration_seconds, width, height, thumbnail_url, stream_url.",
    usageNotes: [
      "Khi item.status === 'done', dùng item.saved_path để truyền tiếp cho các tính năng dựng video hoặc đăng bài Facebook.",
    ],
    params: [
      {
        name: "job_id",
        location: "path",
        type: "integer",
        required: true,
        description: "ID của job tải trả về từ POST /media/downloads.",
      },
    ],
    sampleResponse: {
      id: 7,
      status: "completed",
      output_dir: "C:\\anhtonton\\backend\\media\\reels_download",
      naming_mode: "continue",
      total_items: 1,
      completed_items: 1,
      failed_items: 0,
      items: [
        {
          id: 15,
          index_number: 1,
          source_url: "https://www.facebook.com/reel/1793608068422373",
          status: "done",
          progress_percent: 100.0,
          saved_filename: "1.mp4",
          saved_path: "C:\\anhtonton\\backend\\media\\reels_download\\1.mp4",
          duration_seconds: 28.4,
          width: 1080,
          height: 1920,
          size_bytes: 6421880,
          thumbnail_url: "/api/v1/media/videos/thumbnail?path=...&v=...",
          stream_url: "/api/v1/media/videos/stream?path=...&v=...",
        },
      ],
    },
  },
  {
    id: "media-videos-list",
    category: "library",
    method: "GET",
    path: "/media/videos",
    title: "Lấy danh sách video trong thư mục Media",
    summary:
      "Quét danh sách video cục bộ trong một thư mục (ví dụ folder_slug=reels_download hoặc dir_path cụ thể), trả về metadata đầy đủ (thời lượng, độ phân giải, dung lượng, link ảnh preview frame đầu và link stream).",
    usageNotes: [
      "Truyền 1 trong 3 tham số: folder_slug (ví dụ reels_download), folder_id, hoặc dir_path.",
    ],
    params: [
      {
        name: "folder_slug",
        location: "query",
        type: "string",
        required: false,
        description: "Slug thư mục hệ thống (mặc định có 'reels_download').",
      },
      {
        name: "folder_id",
        location: "query",
        type: "integer",
        required: false,
        description: "ID thư mục đã gắn trong Media Studio.",
      },
      {
        name: "dir_path",
        location: "query",
        type: "string",
        required: false,
        description: "Đường dẫn thư mục tuyệt đối trên máy Windows.",
      },
      {
        name: "sort_by",
        location: "query",
        type: "\"newest\" | \"name\" | \"size\" | \"duration\"",
        required: false,
        description: "Cách sắp xếp danh sách video (mặc định newest).",
      },
    ],
    queryHint: "?folder_slug=reels_download&sort_by=newest",
    sampleResponse: {
      folder_name: "Reels Download",
      dir_path: "C:\\anhtonton\\backend\\media\\reels_download",
      total_count: 2,
      total_size_bytes: 12840000,
      videos: [
        {
          name: "1.mp4",
          path: "C:\\anhtonton\\backend\\media\\reels_download\\1.mp4",
          duration_seconds: 28.4,
          width: 1080,
          height: 1920,
          thumbnail_url: "/api/v1/media/videos/thumbnail?path=...&v=...",
          stream_url: "/api/v1/media/videos/stream?path=...&v=...",
        },
      ],
    },
  },
];

function buildCodeSnippet(apiBaseUrl: string, ep: EndpointDoc, lang: SnippetLang): string {
  const fullUrl = `${apiBaseUrl}${ep.path.replace("{story_id}", "12").replace("{job_id}", "7")}${ep.queryHint ?? ""}`;
  const bodyJson = ep.sampleRequest ? JSON.stringify(ep.sampleRequest, null, 2) : null;

  if (lang === "curl") {
    if (ep.method === "GET") {
      return `curl -X GET "${fullUrl}" \\\n  -H "Accept: application/json"`;
    }
    return `curl -X ${ep.method} "${fullUrl}" \\\n  -H "Content-Type: application/json" \\\n  -d '${bodyJson ?? "{}"}'`;
  }

  if (lang === "powershell") {
    if (ep.method === "GET") {
      return `Invoke-RestMethod -Method Get -Uri "${fullUrl}"`;
    }
    return `$body = @'\n${bodyJson ?? "{}"}\n'@\nInvoke-RestMethod -Method ${ep.method} \`\n  -Uri "${fullUrl}" \`\n  -ContentType "application/json" \`\n  -Body $body`;
  }

  if (lang === "python") {
    if (ep.method === "GET") {
      return `import httpx\n\nresp = httpx.get("${fullUrl}", timeout=60)\nresp.raise_for_status()\nprint(resp.json())`;
    }
    return `import httpx\n\npayload = ${bodyJson ?? "{}"}\nresp = httpx.${ep.method.toLowerCase()}("${fullUrl}", json=payload, timeout=180)\nresp.raise_for_status()\nprint(resp.json())`;
  }

  // javascript
  if (ep.method === "GET") {
    return `const res = await fetch("${fullUrl}");\nconst data = await res.json();\nconsole.log(data);`;
  }
  return `const res = await fetch("${fullUrl}", {\n  method: "${ep.method}",\n  headers: { "Content-Type": "application/json" },\n  body: JSON.stringify(${bodyJson ?? "{}"}),\n});\nconst data = await res.json();\nconsole.log(data);`;
}

export function MediaApiDocsView() {
  const [backendOrigin, setBackendOrigin] = useState("http://127.0.0.1:8765");
  const [category, setCategory] = useState<ApiCategory>("all");
  const [expandedId, setExpandedId] = useState<string>("story-scrape-and-publish");
  const [snippetLang, setSnippetLang] = useState<SnippetLang>("curl");
  const [copiedKey, setCopiedKey] = useState<string | null>(null);

  useEffect(() => {
    void getBackendBaseUrl().then((origin) => {
      if (origin) setBackendOrigin(origin.replace(/\/+$/, ""));
    });
  }, []);

  const apiBaseUrl = `${backendOrigin}/api/v1`;
  const swaggerUrl = `${backendOrigin}/docs`;

  // Quick Try-It: Story scrape-and-publish
  const [tryStoryUrl, setTryStoryUrl] = useState("");
  const [tryStoryTranslateEn, setTryStoryTranslateEn] = useState(true);
  const [tryStoryLoading, setTryStoryLoading] = useState(false);
  const [tryStoryOutput, setTryStoryOutput] = useState<string | null>(null);
  const [tryStoryError, setTryStoryError] = useState<string | null>(null);

  // Quick Try-It: Video download
  const [tryVideoUrls, setTryVideoUrls] = useState("");
  const [tryNamingMode, setTryNamingMode] = useState<"continue" | "batch_folder" | "overwrite">("continue");
  const [tryVideoLoading, setTryVideoLoading] = useState(false);
  const [tryVideoJobId, setTryVideoJobId] = useState<number | null>(null);
  const [tryVideoOutput, setTryVideoOutput] = useState<string | null>(null);
  const [tryVideoError, setTryVideoError] = useState<string | null>(null);

  const copyText = (key: string, text: string) => {
    void navigator.clipboard.writeText(text);
    setCopiedKey(key);
    setTimeout(() => setCopiedKey((prev) => (prev === key ? null : prev)), 1800);
  };

  const openSwaggerInApp = () => {
    if (window.desktopApi?.openInAppBrowser) {
      void window.desktopApi.openInAppBrowser(swaggerUrl, {
        title: "Anhtonton Studio — OpenAPI Swagger Docs",
        width: 1180,
        height: 820,
      });
    } else {
      window.open(swaggerUrl, "_blank", "noopener,noreferrer");
    }
  };

  const handleTryStoryApi = async () => {
    const trimmed = tryStoryUrl.trim();
    if (!trimmed) return;
    setTryStoryLoading(true);
    setTryStoryError(null);
    setTryStoryOutput(null);
    try {
      const res = await scrapeAndPublishStory({
        url: trimmed,
        translate_to_en: tryStoryTranslateEn,
      });
      setTryStoryOutput(JSON.stringify(res, null, 2));
    } catch (err) {
      setTryStoryError(err instanceof Error ? err.message : String(err));
    } finally {
      setTryStoryLoading(false);
    }
  };

  const handleTryDownloadApi = async () => {
    const urls = tryVideoUrls
      .split(/\r?\n/)
      .map((l) => l.trim())
      .filter(Boolean);
    if (urls.length === 0) return;
    setTryVideoLoading(true);
    setTryVideoError(null);
    setTryVideoOutput(null);
    try {
      const job = await startVideoDownload({ urls, naming_mode: tryNamingMode });
      setTryVideoJobId(job.id);
      setTryVideoOutput(JSON.stringify(job, null, 2));
    } catch (err) {
      setTryVideoError(err instanceof Error ? err.message : String(err));
    } finally {
      setTryVideoLoading(false);
    }
  };

  const handleRefreshVideoJob = async () => {
    if (tryVideoJobId == null) return;
    setTryVideoLoading(true);
    setTryVideoError(null);
    try {
      const job = await fetchDownloadJob(tryVideoJobId);
      setTryVideoOutput(JSON.stringify(job, null, 2));
    } catch (err) {
      setTryVideoError(err instanceof Error ? err.message : String(err));
    } finally {
      setTryVideoLoading(false);
    }
  };

  const visibleEndpoints =
    category === "all" ? ENDPOINTS : ENDPOINTS.filter((e) => e.category === category);

  return (
    <div className="space-y-5">
      {/* Header */}
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <h2 className="text-lg font-semibold text-white">
            API Nội Bộ — Media Studio (Truyện &amp; Video)
          </h2>
          <p className="mt-0.5 text-xs text-zinc-400">
            Tài liệu tích hợp nhanh cho các tính năng tự động hoá, script PowerShell/Python hoặc tool gọi cục bộ trên máy.
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <div className="flex items-center gap-1.5 rounded-lg border border-zinc-800 bg-zinc-950 px-2.5 py-1.5 text-xs">
            <span className="text-zinc-500">Base URL:</span>
            <code className="font-mono text-sky-300">{apiBaseUrl}</code>
            <button
              type="button"
              onClick={() => copyText("base-url", apiBaseUrl)}
              className="rounded p-1 text-zinc-400 hover:bg-zinc-800 hover:text-white"
              title="Copy Base URL"
            >
              {copiedKey === "base-url" ? (
                <Check className="h-3.5 w-3.5 text-emerald-400" />
              ) : (
                <Copy className="h-3.5 w-3.5" />
              )}
            </button>
          </div>
          <button
            type="button"
            onClick={openSwaggerInApp}
            className="inline-flex items-center gap-1.5 rounded-lg border border-zinc-700 bg-zinc-900 px-3 py-1.5 text-xs font-medium text-zinc-200 hover:bg-zinc-800"
          >
            <ExternalLink className="h-3.5 w-3.5 text-sky-400" />
            Mở Swagger UI
          </button>
        </div>
      </div>

      {/* Category Filter + Language Picker */}
      <div className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-zinc-800 bg-zinc-900/50 p-3">
        <div className="flex flex-wrap items-center gap-1.5">
          {(
            [
              { id: "all", label: "Tất cả API", icon: Code2 },
              { id: "stories", label: "Cào & Đăng Truyện", icon: BookOpen },
              { id: "downloads", label: "Tải Video / Reels", icon: Download },
              { id: "library", label: "Thư viện Video", icon: Film },
            ] as const
          ).map((tab) => {
            const Icon = tab.icon;
            const active = category === tab.id;
            return (
              <button
                key={tab.id}
                type="button"
                onClick={() => setCategory(tab.id)}
                className={`inline-flex items-center gap-1.5 rounded-lg px-3 py-1.5 text-xs font-medium transition ${
                  active
                    ? "bg-sky-600 text-white"
                    : "bg-zinc-950 text-zinc-400 hover:bg-zinc-800 hover:text-zinc-200"
                }`}
              >
                <Icon className="h-3.5 w-3.5" />
                {tab.label}
              </button>
            );
          })}
        </div>

        <div className="flex items-center gap-1 text-[11px]">
          <span className="mr-1 text-zinc-500">Code mẫu:</span>
          {(["curl", "powershell", "python", "javascript"] as const).map((lang) => (
            <button
              key={lang}
              type="button"
              onClick={() => setSnippetLang(lang)}
              className={`rounded-md px-2 py-1 font-medium uppercase transition ${
                snippetLang === lang
                  ? "bg-zinc-700 text-white"
                  : "bg-zinc-950 text-zinc-400 hover:text-zinc-200"
              }`}
            >
              {lang === "javascript" ? "JS" : lang}
            </button>
          ))}
        </div>
      </div>

      {/* Endpoint Cards */}
      <div className="space-y-3">
        {visibleEndpoints.map((ep) => {
          const isOpen = expandedId === ep.id;
          const fullEndpointUrl = `${apiBaseUrl}${ep.path}`;
          const codeText = buildCodeSnippet(apiBaseUrl, ep, snippetLang);

          return (
            <div
              key={ep.id}
              className="overflow-hidden rounded-xl border border-zinc-800 bg-zinc-900/50"
            >
              {/* Card Header */}
              <div
                role="button"
                tabIndex={0}
                onClick={() => setExpandedId(isOpen ? "" : ep.id)}
                onKeyDown={(e) => {
                  if (e.key === "Enter" || e.key === " ") {
                    e.preventDefault();
                    setExpandedId(isOpen ? "" : ep.id);
                  }
                }}
                className="flex flex-wrap items-center justify-between gap-3 px-4 py-3 hover:bg-zinc-800/40"
              >
                <div className="flex min-w-0 flex-wrap items-center gap-2.5">
                  <MethodBadge method={ep.method} />
                  <code className="font-mono text-xs font-semibold text-white">{ep.path}</code>
                  <span className="text-xs text-zinc-400">— {ep.title}</span>
                  {ep.badge && (
                    <span className="rounded-full bg-emerald-500/15 px-2 py-0.5 text-[10px] font-medium text-emerald-300">
                      {ep.badge}
                    </span>
                  )}
                </div>

                <div className="flex items-center gap-2">
                  <button
                    type="button"
                    onClick={(e) => {
                      e.stopPropagation();
                      copyText(`ep-${ep.id}`, fullEndpointUrl);
                    }}
                    className="inline-flex items-center gap-1 rounded-md border border-zinc-700 bg-zinc-950 px-2 py-1 text-[11px] text-zinc-300 hover:bg-zinc-800"
                  >
                    {copiedKey === `ep-${ep.id}` ? (
                      <>
                        <Check className="h-3 w-3 text-emerald-400" />
                        Đã copy URL
                      </>
                    ) : (
                      <>
                        <Copy className="h-3 w-3" />
                        Copy URL
                      </>
                    )}
                  </button>
                  {isOpen ? (
                    <ChevronUp className="h-4 w-4 text-zinc-500" />
                  ) : (
                    <ChevronDown className="h-4 w-4 text-zinc-500" />
                  )}
                </div>
              </div>

              {/* Card Body */}
              {isOpen && (
                <div className="space-y-4 border-t border-zinc-800 px-4 py-4 text-xs">
                  <p className="leading-relaxed text-zinc-300">{ep.summary}</p>

                  {/* Usage Notes */}
                  {ep.usageNotes.length > 0 && (
                    <div className="rounded-lg border border-sky-500/20 bg-sky-500/5 p-3">
                      <div className="mb-1 text-[11px] font-semibold text-sky-300">
                        Hướng dẫn sử dụng &amp; Lưu ý
                      </div>
                      <ul className="list-disc space-y-1 pl-4 text-[11px] text-zinc-300">
                        {ep.usageNotes.map((note, idx) => (
                          <li key={idx}>{note}</li>
                        ))}
                      </ul>
                    </div>
                  )}

                  {/* Parameters Table */}
                  <div>
                    <div className="mb-1.5 text-[11px] font-semibold uppercase tracking-wider text-zinc-400">
                      Tham số (Parameters)
                    </div>
                    <div className="overflow-x-auto rounded-lg border border-zinc-800">
                      <table className="w-full text-left text-[11px]">
                        <thead className="bg-zinc-950 text-zinc-400">
                          <tr>
                            <th className="px-3 py-2 font-medium">Trường</th>
                            <th className="px-3 py-2 font-medium">Vị trí</th>
                            <th className="px-3 py-2 font-medium">Kiểu</th>
                            <th className="px-3 py-2 font-medium">Bắt buộc</th>
                            <th className="px-3 py-2 font-medium">Mô tả</th>
                          </tr>
                        </thead>
                        <tbody className="divide-y divide-zinc-800/80 text-zinc-300">
                          {ep.params.map((p) => (
                            <tr key={`${p.location}-${p.name}`}>
                              <td className="px-3 py-2 font-mono text-sky-300">{p.name}</td>
                              <td className="px-3 py-2 text-zinc-400">{p.location}</td>
                              <td className="px-3 py-2 font-mono text-amber-300">{p.type}</td>
                              <td className="px-3 py-2">
                                {p.required ? (
                                  <span className="rounded bg-rose-500/15 px-1.5 py-0.5 text-[10px] font-medium text-rose-300">
                                    Có
                                  </span>
                                ) : (
                                  <span className="text-zinc-500">Tuỳ chọn</span>
                                )}
                              </td>
                              <td className="px-3 py-2 text-zinc-300">{p.description}</td>
                            </tr>
                          ))}
                        </tbody>
                      </table>
                    </div>
                  </div>

                  {/* Code Example + Sample Response */}
                  <div className="grid gap-3 lg:grid-cols-2">
                    <div className="rounded-lg border border-zinc-800 bg-zinc-950">
                      <div className="flex items-center justify-between border-b border-zinc-800 px-3 py-1.5">
                        <span className="inline-flex items-center gap-1.5 text-[11px] font-medium text-zinc-400">
                          <Terminal className="h-3.5 w-3.5 text-sky-400" />
                          Ví dụ gọi ({snippetLang.toUpperCase()})
                        </span>
                        <button
                          type="button"
                          onClick={() => copyText(`code-${ep.id}`, codeText)}
                          className="inline-flex items-center gap-1 rounded px-2 py-0.5 text-[10px] text-zinc-300 hover:bg-zinc-800"
                        >
                          {copiedKey === `code-${ep.id}` ? (
                            <>
                              <Check className="h-3 w-3 text-emerald-400" />
                              Đã copy
                            </>
                          ) : (
                            <>
                              <Copy className="h-3 w-3" />
                              Copy
                            </>
                          )}
                        </button>
                      </div>
                      <pre className="max-h-64 overflow-auto p-3 font-mono text-[11px] leading-relaxed text-zinc-200">
                        {codeText}
                      </pre>
                    </div>

                    <div className="rounded-lg border border-zinc-800 bg-zinc-950">
                      <div className="flex items-center justify-between border-b border-zinc-800 px-3 py-1.5">
                        <span className="text-[11px] font-medium text-zinc-400">
                          Phản hồi mẫu (JSON)
                        </span>
                        <button
                          type="button"
                          onClick={() =>
                            copyText(`res-${ep.id}`, JSON.stringify(ep.sampleResponse, null, 2))
                          }
                          className="inline-flex items-center gap-1 rounded px-2 py-0.5 text-[10px] text-zinc-300 hover:bg-zinc-800"
                        >
                          {copiedKey === `res-${ep.id}` ? (
                            <>
                              <Check className="h-3 w-3 text-emerald-400" />
                              Đã copy
                            </>
                          ) : (
                            <>
                              <Copy className="h-3 w-3" />
                              Copy
                            </>
                          )}
                        </button>
                      </div>
                      <pre className="max-h-64 overflow-auto p-3 font-mono text-[11px] leading-relaxed text-emerald-300/90">
                        {JSON.stringify(ep.sampleResponse, null, 2)}
                      </pre>
                    </div>
                  </div>

                  {/* Interactive Try-It for Story Scrape & Publish */}
                  {ep.id === "story-scrape-and-publish" && (
                    <div className="space-y-2.5 rounded-lg border border-violet-500/30 bg-violet-500/5 p-3">
                      <div className="text-[11px] font-semibold text-violet-300">
                        Chạy thử trực tiếp: POST /stories/scrape-and-publish
                      </div>
                      <div className="flex flex-wrap gap-2">
                        <input
                          type="url"
                          value={tryStoryUrl}
                          onChange={(e) => setTryStoryUrl(e.target.value)}
                          placeholder="Dán link chương bất kỳ của truyện gốc..."
                          className="min-w-[260px] flex-1 rounded-lg border border-zinc-700 bg-zinc-950 px-3 py-1.5 text-xs text-white placeholder-zinc-500 focus:border-violet-500 focus:outline-none"
                        />
                        <button
                          type="button"
                          disabled={tryStoryLoading || !tryStoryUrl.trim()}
                          onClick={() => void handleTryStoryApi()}
                          className="inline-flex items-center gap-1.5 rounded-lg bg-violet-600 px-3.5 py-1.5 text-xs font-medium text-white hover:bg-violet-500 disabled:opacity-50"
                        >
                          {tryStoryLoading ? (
                            <RefreshCw className="h-3.5 w-3.5 animate-spin" />
                          ) : (
                            <Play className="h-3.5 w-3.5" />
                          )}
                          {tryStoryLoading ? "Đang cào & đăng..." : "Gọi thử API"}
                        </button>
                      </div>
                      <label className="inline-flex cursor-pointer items-center gap-2 text-[11px] text-zinc-300">
                        <input
                          type="checkbox"
                          checked={tryStoryTranslateEn}
                          onChange={(e) => setTryStoryTranslateEn(e.target.checked)}
                        />
                        <span>
                          Tự dịch sang Tiếng Anh (<code>translate_to_en</code>:{" "}
                          <strong className="text-violet-300">
                            {tryStoryTranslateEn ? "true" : "false"}
                          </strong>
                          )
                        </span>
                      </label>
                      {tryStoryError && (
                        <div className="rounded-lg border border-rose-500/30 bg-rose-500/10 p-2 text-[11px] text-rose-200">
                          {tryStoryError}
                        </div>
                      )}
                      {tryStoryOutput && (
                        <pre className="max-h-64 overflow-auto rounded-lg border border-zinc-800 bg-zinc-950 p-3 font-mono text-[11px] text-emerald-300">
                          {tryStoryOutput}
                        </pre>
                      )}
                    </div>
                  )}

                  {/* Interactive Try-It for Video Download */}
                  {ep.id === "media-downloads-create" && (
                    <div className="space-y-2.5 rounded-lg border border-emerald-500/30 bg-emerald-500/5 p-3">
                      <div className="text-[11px] font-semibold text-emerald-300">
                        Chạy thử trực tiếp: POST /media/downloads
                      </div>
                      <textarea
                        rows={2}
                        value={tryVideoUrls}
                        onChange={(e) => setTryVideoUrls(e.target.value)}
                        placeholder="Dán 1 hoặc nhiều link Reels Facebook (mỗi dòng 1 link)..."
                        className="w-full rounded-lg border border-zinc-700 bg-zinc-950 px-3 py-1.5 text-xs text-white placeholder-zinc-500 focus:border-emerald-500 focus:outline-none"
                      />
                      <div className="flex flex-wrap items-center justify-between gap-2">
                        <div className="flex items-center gap-2">
                          <span className="text-[11px] text-zinc-400">naming_mode:</span>
                          <select
                            value={tryNamingMode}
                            onChange={(e) =>
                              setTryNamingMode(
                                e.target.value as "continue" | "batch_folder" | "overwrite",
                              )
                            }
                            className="rounded-lg border border-zinc-700 bg-zinc-950 px-2.5 py-1 text-xs text-white focus:border-emerald-500 focus:outline-none"
                          >
                            <option value="continue">continue (nối tiếp STT)</option>
                            <option value="batch_folder">batch_folder (thư mục mới)</option>
                            <option value="overwrite">overwrite (ghi đè từ 1.mp4)</option>
                          </select>
                        </div>
                        <div className="flex items-center gap-2">
                          {tryVideoJobId != null && (
                            <button
                              type="button"
                              disabled={tryVideoLoading}
                              onClick={() => void handleRefreshVideoJob()}
                              className="inline-flex items-center gap-1 rounded-lg border border-zinc-700 bg-zinc-900 px-3 py-1.5 text-xs font-medium text-zinc-200 hover:bg-zinc-800 disabled:opacity-50"
                            >
                              <RefreshCw className="h-3.5 w-3.5" />
                              Kiểm tra Job #{tryVideoJobId}
                            </button>
                          )}
                          <button
                            type="button"
                            disabled={tryVideoLoading || !tryVideoUrls.trim()}
                            onClick={() => void handleTryDownloadApi()}
                            className="inline-flex items-center gap-1.5 rounded-lg bg-emerald-600 px-3.5 py-1.5 text-xs font-medium text-white hover:bg-emerald-500 disabled:opacity-50"
                          >
                            {tryVideoLoading ? (
                              <RefreshCw className="h-3.5 w-3.5 animate-spin" />
                            ) : (
                              <Play className="h-3.5 w-3.5" />
                            )}
                            Gọi thử API
                          </button>
                        </div>
                      </div>
                      {tryVideoError && (
                        <div className="rounded-lg border border-rose-500/30 bg-rose-500/10 p-2 text-[11px] text-rose-200">
                          {tryVideoError}
                        </div>
                      )}
                      {tryVideoOutput && (
                        <pre className="max-h-64 overflow-auto rounded-lg border border-zinc-800 bg-zinc-950 p-3 font-mono text-[11px] text-emerald-300">
                          {tryVideoOutput}
                        </pre>
                      )}
                    </div>
                  )}
                </div>
              )}
            </div>
          );
        })}
      </div>
    </div>
  );
}

function MethodBadge({ method }: { method: EndpointDoc["method"] }) {
  const styles: Record<EndpointDoc["method"], string> = {
    GET: "bg-sky-500/15 text-sky-300 border-sky-500/30",
    POST: "bg-emerald-500/15 text-emerald-300 border-emerald-500/30",
    PATCH: "bg-amber-500/15 text-amber-300 border-amber-500/30",
    DELETE: "bg-rose-500/15 text-rose-300 border-rose-500/30",
  };
  return (
    <span
      className={`inline-flex w-14 justify-center rounded border px-1.5 py-0.5 font-mono text-[10px] font-semibold ${styles[method]}`}
    >
      {method}
    </span>
  );
}
