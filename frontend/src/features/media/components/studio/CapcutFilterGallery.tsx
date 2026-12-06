import { useEffect, useMemo, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  Check,
  Crown,
  Eye,
  Film,
  FolderOpen,
  Palette,
  RefreshCw,
  Search,
  Sparkles,
  Trash2,
  Upload,
  X,
} from "lucide-react";
import { getBackendBaseUrl } from "../../../../shared/api/client";
import { fetchVideos } from "../../../../shared/components/media";
import {
  deleteColorFilter,
  fetchColorFilters,
  fetchStudioSettings,
  importCustomFilter,
  scanCapcutCachedFilters,
  updateStudioSettings,
} from "./api";
import type { ColorFilterItem } from "./types";

export function CapcutFilterGallery() {
  const queryClient = useQueryClient();
  const [backendUrl, setBackendUrl] = useState("http://127.0.0.1:8766");
  const [sourceTab, setSourceTab] = useState<"all" | "capcut_cache" | "custom" | "builtin">("all");
  const [search, setSearch] = useState("");
  const [selectedFilterId, setSelectedFilterId] = useState<number | null>(null);
  const [intensity, setIntensity] = useState<number>(100);
  const [debouncedIntensity, setDebouncedIntensity] = useState<number>(100);
  const [compareOriginal, setCompareOriginal] = useState(false);
  const [selectedVideoPath, setSelectedVideoPath] = useState<string>("");
  const [banner, setBanner] = useState<{ tone: "ok" | "error"; text: string } | null>(null);
  const [showCachePathInput, setShowCachePathInput] = useState(false);
  const [cacheDirDraft, setCacheDirDraft] = useState("");

  // Custom import modal state
  const [importOpen, setImportOpen] = useState(false);
  const [impName, setImpName] = useState("");
  const [impCategory, setImpCategory] = useState("Custom LUT");
  const [impLutFile, setImpLutFile] = useState<File | null>(null);
  const [impCoverFile, setImpCoverFile] = useState<File | null>(null);

  useEffect(() => {
    void getBackendBaseUrl().then((url) => setBackendUrl(url.replace(/\/+$/, "")));
  }, []);

  useEffect(() => {
    const t = setTimeout(() => setDebouncedIntensity(intensity), 140);
    return () => clearTimeout(t);
  }, [intensity]);

  const settingsQuery = useQuery({
    queryKey: ["studio-settings"],
    queryFn: fetchStudioSettings,
  });

  const filtersQuery = useQuery({
    queryKey: ["studio-filters"],
    queryFn: () => fetchColorFilters(),
  });

  const reelsVideosQuery = useQuery({
    queryKey: ["media-videos", "reels_download_for_filter_preview"],
    queryFn: () => fetchVideos({ folderSlug: "reels_download", sortBy: "newest" }),
  });

  useEffect(() => {
    if (settingsQuery.data?.capcut_cache_dir && !cacheDirDraft) {
      setCacheDirDraft(settingsQuery.data.capcut_cache_dir);
    }
  }, [settingsQuery.data?.capcut_cache_dir, cacheDirDraft]);

  const filters = filtersQuery.data ?? [];
  const sampleVideos = reelsVideosQuery.data?.videos ?? [];

  const filteredList = useMemo(() => {
    const q = search.trim().toLowerCase();
    return filters.filter((f) => {
      if (sourceTab !== "all" && f.source_type !== sourceTab) return false;
      if (q && !f.name.toLowerCase().includes(q) && !(f.category ?? "").toLowerCase().includes(q)) {
        return false;
      }
      return true;
    });
  }, [filters, sourceTab, search]);

  const selectedFilter: ColorFilterItem | null =
    filters.find((f) => f.id === selectedFilterId) ?? null;

  const scanMutation = useMutation({
    mutationFn: (overrideDir?: string) => scanCapcutCachedFilters(overrideDir),
    onSuccess: (res) => {
      setBanner({ tone: "ok", text: res.message });
      void queryClient.invalidateQueries({ queryKey: ["studio-filters"] });
      void queryClient.invalidateQueries({ queryKey: ["studio-settings"] });
      const firstCapcut = res.filters.find((f) => f.source_type === "capcut_cache");
      if (firstCapcut && selectedFilterId === null) {
        setSelectedFilterId(firstCapcut.id);
      }
    },
    onError: (err: Error) => setBanner({ tone: "error", text: err.message }),
  });

  const saveCacheDirMutation = useMutation({
    mutationFn: (dir: string) => updateStudioSettings(dir),
    onSuccess: (st) => {
      setBanner({ tone: "ok", text: `Đã cập nhật thư mục CapCut Cache: ${st.capcut_cache_dir}` });
      setShowCachePathInput(false);
      void queryClient.invalidateQueries({ queryKey: ["studio-settings"] });
      scanMutation.mutate(st.capcut_cache_dir);
    },
    onError: (err: Error) => setBanner({ tone: "error", text: err.message }),
  });

  const importMutation = useMutation({
    mutationFn: importCustomFilter,
    onSuccess: (created) => {
      setBanner({ tone: "ok", text: `Đã import bộ filter '${created.name}' thành công.` });
      setImportOpen(false);
      setImpName("");
      setImpLutFile(null);
      setImpCoverFile(null);
      setSelectedFilterId(created.id);
      void queryClient.invalidateQueries({ queryKey: ["studio-filters"] });
    },
    onError: (err: Error) => setBanner({ tone: "error", text: err.message }),
  });

  const deleteMutation = useMutation({
    mutationFn: deleteColorFilter,
    onSuccess: (_data, deletedId) => {
      if (selectedFilterId === deletedId) setSelectedFilterId(null);
      setBanner({ tone: "ok", text: "Đã xóa bộ filter." });
      void queryClient.invalidateQueries({ queryKey: ["studio-filters"] });
    },
    onError: (err: Error) => setBanner({ tone: "error", text: err.message }),
  });

  const handlePickCacheDir = async () => {
    if (window.desktopApi) {
      const picked = await window.desktopApi.selectDirectory();
      if (picked) {
        setCacheDirDraft(picked);
        saveCacheDirMutation.mutate(picked);
      }
    } else {
      setShowCachePathInput((v) => !v);
    }
  };

  const previewUrl = useMemo(() => {
    const params = new URLSearchParams();
    if (!compareOriginal && selectedFilterId !== null) {
      params.set("filter_id", String(selectedFilterId));
      params.set("intensity", String(debouncedIntensity));
    } else {
      params.set("intensity", "0");
    }
    if (selectedVideoPath) {
      params.set("video_path", selectedVideoPath);
    }
    return `${backendUrl}/api/v1/studio/filters/preview-frame?${params.toString()}`;
  }, [backendUrl, compareOriginal, selectedFilterId, debouncedIntensity, selectedVideoPath]);

  const counts = useMemo(
    () => ({
      all: filters.length,
      capcut: filters.filter((f) => f.source_type === "capcut_cache").length,
      custom: filters.filter((f) => f.source_type === "custom").length,
      builtin: filters.filter((f) => f.source_type === "builtin").length,
    }),
    [filters],
  );

  return (
    <div className="space-y-5">
      {/* Header */}
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <h2 className="text-lg font-semibold text-white">
            Kho Filter Màu (CapCut Cache &amp; LUT .cube)
          </h2>
          <p className="mt-0.5 text-xs text-zinc-400">
            Quét toàn bộ bộ lọc màu đã cache trong CapCut PC (kể cả gói VIP đã cache về máy), hiển thị ảnh minh họa từ CapCut và áp trực tiếp lên video mẫu.
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <button
            type="button"
            onClick={() => scanMutation.mutate(undefined)}
            disabled={scanMutation.isPending}
            className="inline-flex items-center gap-1.5 rounded-lg bg-amber-600 px-3.5 py-2 text-xs font-medium text-white hover:bg-amber-500 disabled:opacity-50"
          >
            <RefreshCw className={`h-3.5 w-3.5 ${scanMutation.isPending ? "animate-spin" : ""}`} />
            {scanMutation.isPending ? "Đang quét CapCut..." : "Quét CapCut Cache"}
          </button>
          <button
            type="button"
            onClick={() => void handlePickCacheDir()}
            className="inline-flex items-center gap-1.5 rounded-lg border border-zinc-700 bg-zinc-900 px-3 py-2 text-xs font-medium text-zinc-200 hover:bg-zinc-800"
            title={settingsQuery.data?.capcut_cache_dir ?? ""}
          >
            <FolderOpen className="h-3.5 w-3.5 text-amber-400" />
            Thư mục CapCut
          </button>
          <button
            type="button"
            onClick={() => {
              importMutation.reset();
              setImportOpen(true);
            }}
            className="inline-flex items-center gap-1.5 rounded-lg bg-indigo-600 px-3.5 py-2 text-xs font-medium text-white hover:bg-indigo-500"
          >
            <Upload className="h-3.5 w-3.5" />
            Import .cube / LUT
          </button>
        </div>
      </div>

      {/* CapCut Cache path tip bar */}
      <div className="rounded-xl border border-zinc-800 bg-zinc-900/40 px-3.5 py-2.5 text-[11px] text-zinc-400">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <span>
            <strong className="text-zinc-200">Mẹo lấy thêm filter từ CapCut:</strong> Mở CapCut PC → chọn tab <em>Filters</em> → bấm vào các bộ màu bạn thích để CapCut cache về ổ cứng → quay lại bấm <strong className="text-amber-300">Quét CapCut Cache</strong>.
          </span>
          <span className="font-mono text-[10px] text-zinc-500">
            {settingsQuery.data?.capcut_cache_dir ?? ""}
          </span>
        </div>

        {showCachePathInput && (
          <div className="mt-2 flex flex-wrap gap-2">
            <input
              type="text"
              value={cacheDirDraft}
              onChange={(e) => setCacheDirDraft(e.target.value)}
              placeholder="C:\Users\...\AppData\Local\CapCut\User Data\Cache"
              className="flex-1 rounded-lg border border-zinc-700 bg-zinc-950 px-2.5 py-1.5 font-mono text-xs text-white focus:border-amber-500 focus:outline-none"
            />
            <button
              type="button"
              onClick={() => saveCacheDirMutation.mutate(cacheDirDraft)}
              disabled={saveCacheDirMutation.isPending}
              className="rounded-lg bg-amber-600 px-3 py-1.5 text-xs font-medium text-white hover:bg-amber-500"
            >
              Lưu &amp; Quét
            </button>
          </div>
        )}
      </div>

      {banner && (
        <div
          className={`flex items-center justify-between gap-3 rounded-xl border p-3 text-xs ${
            banner.tone === "ok"
              ? "border-emerald-500/30 bg-emerald-500/10 text-emerald-200"
              : "border-rose-500/30 bg-rose-500/10 text-rose-200"
          }`}
        >
          <span>{banner.text}</span>
          <button type="button" onClick={() => setBanner(null)} className="opacity-70 hover:opacity-100">
            Đóng
          </button>
        </div>
      )}

      {/* Main Split: Left Filter Grid + Right Live Preview */}
      <div className="grid gap-5 xl:grid-cols-[1fr_340px]">
        {/* Left: Filter Library */}
        <div className="space-y-3 rounded-xl border border-zinc-800 bg-zinc-900/50 p-4">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div className="flex flex-wrap items-center gap-1.5">
              {(
                [
                  { id: "all", label: `Tất cả (${counts.all})` },
                  { id: "capcut_cache", label: `CapCut Cache (${counts.capcut})` },
                  { id: "custom", label: `Import (${counts.custom})` },
                  { id: "builtin", label: `Có sẵn (${counts.builtin})` },
                ] as const
              ).map((t) => (
                <button
                  key={t.id}
                  type="button"
                  onClick={() => setSourceTab(t.id)}
                  className={`rounded-lg px-2.5 py-1.5 text-xs font-medium transition ${
                    sourceTab === t.id
                      ? "bg-amber-600 text-white"
                      : "bg-zinc-950 text-zinc-400 hover:bg-zinc-800 hover:text-zinc-200"
                  }`}
                >
                  {t.label}
                </button>
              ))}
            </div>

            <div className="relative min-w-[180px]">
              <Search className="pointer-events-none absolute left-2.5 top-2 h-3.5 w-3.5 text-zinc-500" />
              <input
                type="text"
                value={search}
                onChange={(e) => setSearch(e.target.value)}
                placeholder="Tìm tên filter..."
                className="w-full rounded-lg border border-zinc-800 bg-zinc-950 py-1.5 pl-8 pr-3 text-xs text-white placeholder-zinc-500 focus:border-amber-500 focus:outline-none"
              />
            </div>
          </div>

          {/* Grid of Filter Cards */}
          <div className="grid grid-cols-2 gap-3 sm:grid-cols-3 md:grid-cols-4">
            {/* None / Original Card */}
            <button
              type="button"
              onClick={() => setSelectedFilterId(null)}
              className={`group relative flex flex-col overflow-hidden rounded-xl border text-left transition ${
                selectedFilterId === null
                  ? "border-amber-500 bg-amber-500/10 ring-1 ring-amber-500/40"
                  : "border-zinc-800 bg-zinc-950 hover:border-zinc-700"
              }`}
            >
              <div className="flex aspect-square w-full items-center justify-center bg-zinc-900">
                <Palette className="h-7 w-7 text-zinc-600" />
              </div>
              <div className="p-2">
                <div className="truncate text-xs font-medium text-white">Gốc (Không filter)</div>
                <div className="text-[10px] text-zinc-500">Màu video nguyên bản</div>
              </div>
            </button>

            {filteredList.map((flt) => {
              const active = selectedFilterId === flt.id;
              const coverSrc = flt.cover_url ? `${backendUrl}${flt.cover_url}` : null;
              return (
                <div
                  key={flt.id}
                  onClick={() => setSelectedFilterId(flt.id)}
                  role="button"
                  tabIndex={0}
                  onKeyDown={(e) => {
                    if (e.key === "Enter" || e.key === " ") {
                      e.preventDefault();
                      setSelectedFilterId(flt.id);
                    }
                  }}
                  className={`group relative flex cursor-pointer flex-col overflow-hidden rounded-xl border text-left transition ${
                    active
                      ? "border-amber-500 bg-amber-500/10 ring-1 ring-amber-500/40"
                      : "border-zinc-800 bg-zinc-950 hover:border-zinc-700"
                  }`}
                >
                  <div className="relative aspect-square w-full overflow-hidden bg-zinc-900">
                    {coverSrc ? (
                      <img
                        src={coverSrc}
                        alt={flt.name}
                        loading="lazy"
                        className="h-full w-full object-cover transition duration-300 group-hover:scale-105"
                      />
                    ) : (
                      <div className="flex h-full w-full items-center justify-center">
                        <Sparkles className="h-6 w-6 text-zinc-600" />
                      </div>
                    )}

                    {/* Source & VIP badges */}
                    <div className="absolute left-1.5 top-1.5 flex flex-wrap gap-1">
                      {flt.source_type === "capcut_cache" && (
                        <span className="rounded bg-black/75 px-1.5 py-0.5 text-[9px] font-semibold text-amber-300 backdrop-blur-sm">
                          CapCut
                        </span>
                      )}
                      {flt.is_vip_tag && (
                        <span className="inline-flex items-center gap-0.5 rounded bg-amber-500/90 px-1.5 py-0.5 text-[9px] font-bold text-black">
                          <Crown className="h-2.5 w-2.5" />
                          VIP
                        </span>
                      )}
                      {flt.source_type === "custom" && (
                        <span className="rounded bg-indigo-600/85 px-1.5 py-0.5 text-[9px] font-semibold text-white">
                          LUT
                        </span>
                      )}
                    </div>

                    {active && (
                      <div className="absolute right-1.5 top-1.5 flex h-5 w-5 items-center justify-center rounded-full bg-amber-500 text-black shadow">
                        <Check className="h-3 w-3 stroke-[3]" />
                      </div>
                    )}

                    {flt.source_type !== "builtin" && (
                      <button
                        type="button"
                        onClick={(e) => {
                          e.stopPropagation();
                          if (window.confirm(`Xóa filter '${flt.name}' khỏi thư viện?`)) {
                            deleteMutation.mutate(flt.id);
                          }
                        }}
                        title="Xóa filter"
                        className="absolute bottom-1.5 right-1.5 rounded-md bg-black/70 p-1 text-zinc-300 opacity-0 transition hover:bg-rose-600 hover:text-white group-hover:opacity-100"
                      >
                        <Trash2 className="h-3 w-3" />
                      </button>
                    )}
                  </div>

                  <div className="p-2">
                    <div className="truncate text-xs font-medium text-white" title={flt.name}>
                      {flt.name}
                    </div>
                    <div className="truncate text-[10px] text-zinc-500">
                      {flt.category ?? flt.source_type} · {flt.lut_size}³ LUT
                    </div>
                  </div>
                </div>
              );
            })}
          </div>
        </div>

        {/* Right: Live Filter Preview on Sample Video Frame */}
        <div className="space-y-3 rounded-xl border border-zinc-800 bg-zinc-900/50 p-4">
          <div className="flex items-center justify-between">
            <h3 className="text-xs font-semibold uppercase tracking-wider text-zinc-300">
              Xem trước màu áp lên Video
            </h3>
            <button
              type="button"
              onMouseDown={() => setCompareOriginal(true)}
              onMouseUp={() => setCompareOriginal(false)}
              onMouseLeave={() => setCompareOriginal(false)}
              onClick={() => setCompareOriginal((v) => !v)}
              className={`inline-flex items-center gap-1 rounded-md px-2 py-1 text-[10px] font-medium transition ${
                compareOriginal
                  ? "bg-indigo-600 text-white"
                  : "border border-zinc-700 bg-zinc-950 text-zinc-300 hover:bg-zinc-800"
              }`}
              title="Nhấn để chuyển nhanh giữa ảnh gốc và ảnh đã áp filter"
            >
              <Eye className="h-3 w-3" />
              {compareOriginal ? "Đang xem Gốc" : "So sánh Gốc"}
            </button>
          </div>

          {/* Sample Video Picker */}
          <div>
            <label className="mb-1 flex items-center gap-1 text-[11px] text-zinc-400">
              <Film className="h-3 w-3 text-indigo-400" />
              Chọn video mẫu từ reels_download
            </label>
            <select
              value={selectedVideoPath}
              onChange={(e) => setSelectedVideoPath(e.target.value)}
              className="w-full rounded-lg border border-zinc-800 bg-zinc-950 px-2.5 py-1.5 text-xs text-white focus:border-amber-500 focus:outline-none"
            >
              <option value="">Ảnh mẫu Studio mặc định</option>
              {sampleVideos.map((v) => (
                <option key={v.path} value={v.path}>
                  {v.name} ({v.width ?? "?"}×{v.height ?? "?"})
                </option>
              ))}
            </select>
          </div>

          {/* 9:16 Preview Frame */}
          <div className="relative mx-auto aspect-[9/16] max-h-[420px] w-full overflow-hidden rounded-xl border border-zinc-800 bg-black">
            <img
              key={previewUrl}
              src={previewUrl}
              alt="Filter preview"
              className="h-full w-full object-contain"
            />
            <div className="absolute bottom-2 left-2 rounded-md bg-black/70 px-2 py-1 text-[10px] font-medium text-white backdrop-blur-sm">
              {compareOriginal || !selectedFilter
                ? "Ảnh gốc (0%)"
                : `${selectedFilter.name} (${intensity}%)`}
            </div>
          </div>

          {/* Intensity Slider */}
          <div className="space-y-1.5">
            <div className="flex items-center justify-between text-xs">
              <span className="text-zinc-400">Cường độ Filter (Intensity)</span>
              <span className="font-mono font-semibold text-amber-300">{intensity}%</span>
            </div>
            <input
              type="range"
              min={0}
              max={100}
              step={5}
              value={intensity}
              disabled={selectedFilterId === null}
              onChange={(e) => setIntensity(Number(e.target.value))}
              className="w-full accent-amber-500 disabled:opacity-40"
            />
          </div>

          {selectedFilter && (
            <div className="rounded-lg border border-zinc-800 bg-zinc-950 p-2.5 text-[11px] text-zinc-400">
              <div className="font-medium text-white">{selectedFilter.name}</div>
              <div className="mt-0.5 truncate font-mono text-[10px] text-zinc-500">
                {selectedFilter.lut_cube_path}
              </div>
            </div>
          )}
        </div>
      </div>

      {/* Custom LUT Import Modal */}
      {importOpen && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/75 p-4">
          <div className="w-full max-w-md rounded-2xl border border-zinc-800 bg-zinc-900 p-5 shadow-2xl">
            <div className="flex items-center justify-between">
              <h3 className="text-sm font-semibold text-white">
                Import bộ Filter màu (.cube hoặc LUT .png 512×512)
              </h3>
              <button
                type="button"
                onClick={() => setImportOpen(false)}
                className="rounded p-1 text-zinc-400 hover:bg-zinc-800 hover:text-white"
              >
                <X className="h-4 w-4" />
              </button>
            </div>

            <div className="mt-4 space-y-3 text-xs">
              <div>
                <label className="block text-zinc-300">Tên bộ filter *</label>
                <input
                  type="text"
                  value={impName}
                  onChange={(e) => setImpName(e.target.value)}
                  placeholder="Ví dụ: Vintage Kodak 2383"
                  className="mt-1 w-full rounded-lg border border-zinc-700 bg-zinc-950 px-3 py-2 text-white focus:border-indigo-500 focus:outline-none"
                />
              </div>

              <div>
                <label className="block text-zinc-300">Nhóm / Danh mục</label>
                <input
                  type="text"
                  value={impCategory}
                  onChange={(e) => setImpCategory(e.target.value)}
                  placeholder="Custom LUT"
                  className="mt-1 w-full rounded-lg border border-zinc-700 bg-zinc-950 px-3 py-2 text-white focus:border-indigo-500 focus:outline-none"
                />
              </div>

              <div>
                <label className="block text-zinc-300">File LUT (.cube hoặc .png 512×512) *</label>
                <input
                  type="file"
                  accept=".cube,.png"
                  onChange={(e) => {
                    const f = e.target.files?.[0] ?? null;
                    setImpLutFile(f);
                    if (f && !impName.trim()) {
                      setImpName(f.name.replace(/\.[^.]+$/, ""));
                    }
                  }}
                  className="mt-1 block w-full text-xs text-zinc-300 file:mr-3 file:rounded-lg file:border-0 file:bg-zinc-800 file:px-3 file:py-1.5 file:text-xs file:font-medium file:text-white hover:file:bg-zinc-700"
                />
              </div>

              <div>
                <label className="block text-zinc-300">Ảnh minh họa (tuỳ chọn — bỏ trống tự sinh)</label>
                <input
                  type="file"
                  accept="image/*"
                  onChange={(e) => setImpCoverFile(e.target.files?.[0] ?? null)}
                  className="mt-1 block w-full text-xs text-zinc-300 file:mr-3 file:rounded-lg file:border-0 file:bg-zinc-800 file:px-3 file:py-1.5 file:text-xs file:font-medium file:text-white hover:file:bg-zinc-700"
                />
              </div>

              {importMutation.isError && (
                <div className="rounded-lg border border-rose-500/30 bg-rose-500/10 p-2.5 text-rose-200">
                  {importMutation.error.message}
                </div>
              )}

              <div className="flex justify-end gap-2 pt-2">
                <button
                  type="button"
                  onClick={() => setImportOpen(false)}
                  className="rounded-lg border border-zinc-700 bg-zinc-950 px-3.5 py-2 text-zinc-300 hover:bg-zinc-800"
                >
                  Hủy
                </button>
                <button
                  type="button"
                  disabled={!impName.trim() || !impLutFile || importMutation.isPending}
                  onClick={() => {
                    if (!impLutFile) return;
                    importMutation.mutate({
                      name: impName.trim(),
                      category: impCategory.trim(),
                      lutFile: impLutFile,
                      coverFile: impCoverFile,
                    });
                  }}
                  className="rounded-lg bg-indigo-600 px-4 py-2 font-medium text-white hover:bg-indigo-500 disabled:opacity-50"
                >
                  {importMutation.isPending ? "Đang import..." : "Import Filter"}
                </button>
              </div>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
