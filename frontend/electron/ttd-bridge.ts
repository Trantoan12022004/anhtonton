import { BrowserWindow, session } from "electron";

export interface TtdSessionStatus {
  logged_in: boolean;
  cookie_count: number;
}

export interface TtdRipPromptOptions {
  ripperUrl?: string;
  mode?: string;
  timeoutMs?: number;
  showWindow?: boolean;
}

export interface TtdRipPromptResult {
  ok: boolean;
  prompt: string | null;
  logged_in: boolean;
  mode_selected: string;
  error_code?: string;
  error?: string;
}

const IN_APP_PARTITION = "persist:in-app-browser";
const DEFAULT_TTD_RIPPER_URL = "https://ttdtools.site/ripper";

let ttdQueue: Promise<unknown> = Promise.resolve();

function normalizeSafeUrl(raw: string, fallback: string): string {
  try {
    const u = new URL((raw || "").trim() || fallback);
    if (u.protocol === "http:" || u.protocol === "https:") {
      return u.toString();
    }
  } catch {
    // ignore
  }
  return fallback;
}

export async function getTtdSessionStatus(): Promise<TtdSessionStatus> {
  try {
    const ses = session.fromPartition(IN_APP_PARTITION);
    const cookies = await ses.cookies.get({ domain: "ttdtools.site" });
    const authLike = cookies.filter((c) => {
      const name = c.name.toLowerCase();
      if (!c.value || c.value.length < 8) return false;
      if (
        name.startsWith("_ga") ||
        name.startsWith("_gid") ||
        name === "locale" ||
        name === "lang" ||
        name === "theme" ||
        name === "next_locale"
      ) {
        return false;
      }
      return (
        name.includes("session") ||
        name.includes("token") ||
        name.includes("auth") ||
        name.includes("sid") ||
        name.includes("jwt") ||
        name.includes("user") ||
        name.startsWith("sb-") ||
        name.startsWith("__secure-") ||
        name.startsWith("__host-") ||
        name.includes("ttd")
      );
    });
    return {
      logged_in: authLike.length > 0,
      cookie_count: cookies.length,
    };
  } catch {
    return { logged_in: false, cookie_count: 0 };
  }
}

function buildTtdRipperAutomationScript(
  reelsUrl: string,
  mode: string,
  timeoutMs: number,
): string {
  const safeUrlJson = JSON.stringify(reelsUrl);
  const safeModeJson = JSON.stringify(mode);
  const safeTimeout = Math.max(30_000, Math.min(360_000, Math.floor(timeoutMs || 240_000)));

  return `
(async () => {
  const REELS_URL = ${safeUrlJson};
  const MODE = ${safeModeJson};
  const MAX_WAIT_MS = ${safeTimeout};
  const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
  const norm = (s) => String(s || "").replace(/\\s+/g, " ").trim();
  const normLower = (s) => norm(s).toLowerCase();

  const normalizeUrlKey = (raw) => {
    try {
      const u = new URL(String(raw || "").trim());
      return (u.hostname.replace(/^www\\./i, "") + u.pathname.replace(/\\/+$/, "")).toLowerCase();
    } catch {
      return String(raw || "").trim().replace(/\\/+$/, "").toLowerCase();
    }
  };

  const extractMediaId = (raw) => {
    const s = String(raw || "");
    const m = s.match(/(?:reel|reels|videos|video|watch\\?v=|shorts)\\/([A-Za-z0-9_-]{6,})/i)
      || s.match(/[?&]v=([A-Za-z0-9_-]{6,})/i)
      || s.match(/\\/(\\d{8,})(?:\\/|\\?|$)/);
    return m ? m[1] : null;
  };

  const TARGET_URL_KEY = normalizeUrlKey(REELS_URL);
  const TARGET_MEDIA_ID = extractMediaId(REELS_URL);

  const matchesTargetUrl = (candidateUrl) => {
    const raw = String(candidateUrl || "").trim();
    if (!raw) return false;
    if (TARGET_MEDIA_ID && raw.includes(TARGET_MEDIA_ID)) return true;
    const candKey = normalizeUrlKey(raw);
    return Boolean(candKey && TARGET_URL_KEY && (candKey === TARGET_URL_KEY || candKey.includes(TARGET_URL_KEY) || TARGET_URL_KEY.includes(candKey)));
  };

  const isVisible = (el) => {
    if (!el || !el.isConnected) return false;
    const st = window.getComputedStyle(el);
    if (!st || st.display === "none" || st.visibility === "hidden" || parseFloat(st.opacity || "1") === 0) {
      return false;
    }
    const rect = el.getBoundingClientRect();
    return rect.width > 4 && rect.height > 4;
  };

  const clickReliably = (el) => {
    if (!el) return;
    try { el.scrollIntoView({ block: "center", inline: "nearest" }); } catch {}
    try { el.focus(); } catch {}
    const opts = { bubbles: true, cancelable: true, view: window };
    try { el.dispatchEvent(new PointerEvent("pointerdown", opts)); } catch {}
    try { el.dispatchEvent(new MouseEvent("mousedown", opts)); } catch {}
    try { el.dispatchEvent(new PointerEvent("pointerup", opts)); } catch {}
    try { el.dispatchEvent(new MouseEvent("mouseup", opts)); } catch {}
    try { el.click(); } catch {}
  };

  const curPath = (window.location.pathname || "").toLowerCase();
  if (curPath.includes("/login") || curPath.includes("/signin")) {
    return {
      ok: false,
      logged_in: false,
      mode_selected: MODE,
      error_code: "TTD_AUTH_REQUIRED",
      error: "Phiên đăng nhập ttdtools.site chưa sẵn sàng hoặc đã hết hạn. Hãy bấm 'Đăng nhập TTD Ripper' rồi thử lại."
    };
  }

  // Wait up to 10s for Laravel/Inertia form to mount
  const waitStart = Date.now();
  while (Date.now() - waitStart < 10000) {
    if (document.querySelector("textarea") && document.querySelector("button")) break;
    await sleep(250);
  }
  await sleep(400);

  // Read initial Inertia page props from #app[data-page] (Laravel + Inertia embeds exact props.downloads here)
  const readInitialInertiaDownloads = () => {
    try {
      const appEl = document.getElementById("app");
      const raw = appEl && appEl.getAttribute("data-page");
      if (!raw) return [];
      const page = JSON.parse(raw);
      return Array.isArray(page && page.props && page.props.downloads) ? page.props.downloads : [];
    } catch {
      return [];
    }
  };

  const initialDownloads = readInitialInertiaDownloads();
  const initialDownloadIds = new Set(initialDownloads.map((d) => String(d && d.id)));
  let latestDownloads = initialDownloads.slice();
  let latestInertiaErrors = {};
  let submitTriggered = false;
  let postResponseReceivedAt = 0;
  let lastDownloadsUpdateAt = 0;

  const ingestInertiaPayload = (data, wasPost) => {
    if (!data || typeof data !== "object") return;
    const props = data.props;
    if (!props || typeof props !== "object") return;
    if (Array.isArray(props.downloads)) {
      latestDownloads = props.downloads;
      lastDownloadsUpdateAt = Date.now();
      if (wasPost) postResponseReceivedAt = Date.now();
    }
    if (props.errors && typeof props.errors === "object") {
      latestInertiaErrors = props.errors;
      if (wasPost) postResponseReceivedAt = Date.now();
    }
  };

  // Hook XMLHttpRequest (Inertia uses Axios -> XMLHttpRequest for POST /ripper & 4s polling GET /ripper!)
  try {
    const origOpen = XMLHttpRequest.prototype.open;
    const origSend = XMLHttpRequest.prototype.send;
    XMLHttpRequest.prototype.open = function(method, url, ...rest) {
      this.__ttdMethod = String(method || "GET").toUpperCase();
      this.__ttdUrl = String(url || "");
      return origOpen.call(this, method, url, ...rest);
    };
    XMLHttpRequest.prototype.send = function(...args) {
      this.addEventListener("load", () => {
        if (!submitTriggered) return;
        try {
          if (this.status >= 200 && this.status < 400 && typeof this.responseText === "string") {
            const ct = (this.getResponseHeader("content-type") || "").toLowerCase();
            if (ct.includes("application/json") || this.responseText.trim().startsWith("{")) {
              const parsed = JSON.parse(this.responseText);
              const isPost = this.__ttdMethod === "POST";
              ingestInertiaPayload(parsed, isPost);
            }
          }
        } catch {}
      });
      return origSend.apply(this, args);
    };
  } catch {}

  // Also hook window.fetch as secondary network capture
  try {
    const origFetch = window.fetch.bind(window);
    window.fetch = async (...args) => {
      const resp = await origFetch(...args);
      if (!submitTriggered) return resp;
      try {
        const method = String((args[1] && args[1].method) || "GET").toUpperCase();
        const cloned = resp.clone();
        const ct = (cloned.headers.get("content-type") || "").toLowerCase();
        if (ct.includes("application/json")) {
          const parsed = await cloned.json();
          ingestInertiaPayload(parsed, method === "POST");
        }
      } catch {}
      return resp;
    };
  } catch {}

  // Helper: extract exact prompt string from a TTD download object (matches video-analysis-fxvi4_7h.js)
  const extractPromptFromDownload = (dl) => {
    if (!dl || typeof dl !== "object") return null;
    const a = dl.analysis;
    if (!a || typeof a !== "object") return null;
    if (typeof a.prompt === "string" && a.prompt.trim().length >= 20) {
      return a.prompt.trim();
    }
    if (Array.isArray(a.parts) && a.parts.length > 0) {
      const joined = a.parts
        .map((p) => (typeof p === "string" ? p.trim() : ""))
        .filter(Boolean)
        .join("\\n\\n");
      if (joined.length >= 20) return joined;
    }
    return null;
  };

  // Helper: inspect the nearest label text right above / inside a field wrapper
  const getFieldLabelText = (el) => {
    const pieces = [];
    if (el.id) {
      const explicitLabel = document.querySelector('label[for="' + CSS.escape(el.id) + '"]');
      if (explicitLabel) pieces.push(norm(explicitLabel.textContent));
    }
    let cur = el.parentElement;
    for (let depth = 0; depth < 3 && cur; depth++) {
      const lbls = Array.from(cur.querySelectorAll(":scope > label, :scope > p, :scope > span, :scope > div > label"));
      for (const l of lbls) {
        if (l.contains(el)) continue;
        const t = norm(l.textContent);
        if (t && t.length <= 60) pieces.push(t);
      }
      if (cur.previousElementSibling) {
        const prevT = norm(cur.previousElementSibling.textContent);
        if (prevT && prevT.length <= 60) pieces.push(prevT);
      }
      if (pieces.length > 0) break;
      cur = cur.parentElement;
    }
    return pieces.join(" | ").toLowerCase();
  };

  // 1. Find the EXACT "Link video" textarea (NEVER "Thị trường mới" or "Bối cảnh mới")
  const findLinkVideoInput = () => {
    const form = document.querySelector("form");
    const root = form || document;
    const candidates = Array.from(root.querySelectorAll("textarea, input")).filter((el) => {
      if (!isVisible(el) || el.disabled || el.readOnly) return false;
      const type = (el.getAttribute("type") || "text").toLowerCase();
      if (["checkbox", "radio", "hidden", "file", "submit", "button", "password", "number"].includes(type)) {
        return false;
      }
      return true;
    });

    const scored = candidates.map((el) => {
      const attrs = [
        el.getAttribute("type") || "",
        el.getAttribute("name") || "",
        el.getAttribute("id") || "",
        el.getAttribute("placeholder") || "",
        el.getAttribute("aria-label") || "",
        el.getAttribute("role") || ""
      ].join(" ").toLowerCase();
      const labelTxt = getFieldLabelText(el);
      const combined = attrs + " " + labelTxt;
      const rect = el.getBoundingClientRect();

      let score = 0;
      if (
        combined.includes("thị trường") ||
        combined.includes("thi truong") ||
        combined.includes("market") ||
        combined.includes("ngôn ngữ") ||
        combined.includes("bối cảnh") ||
        combined.includes("boi canh") ||
        combined.includes("context") ||
        combined.includes("mặc định") ||
        combined.includes("usa") ||
        combined.includes("combobox") ||
        el.getAttribute("aria-autocomplete") === "list"
      ) {
        score -= 500;
      }
      if (labelTxt.includes("link video")) score += 300;
      else if (labelTxt.includes("link") || labelTxt.includes("url")) score += 120;
      if (attrs.includes("url") || attrs.includes("link") || attrs.includes("http") || attrs.includes("reel") || attrs.includes("video")) {
        score += 80;
      }
      if (el.tagName === "TEXTAREA") score += 90;
      score += Math.max(0, 40 - Math.floor(rect.top / 20));
      return { el, score };
    });

    scored.sort((a, b) => b.score - a.score);
    return scored.length > 0 && scored[0].score > 0 ? scored[0].el : null;
  };

  const urlInput = findLinkVideoInput();
  if (!urlInput) {
    return {
      ok: false,
      logged_in: true,
      mode_selected: MODE,
      error_code: "TTD_INPUT_NOT_FOUND",
      error: "Không tìm thấy ô 'Link video' trên trang ttdtools.site/ripper. Hãy kiểm tra gói cước hoặc bật 'Hiện cửa sổ TTD khi rip'."
    };
  }

  // 2. Select "1 part" under "Độ dài part" (has aria-pressed="true" when active!)
  let modeSelectedLabel = MODE;
  const exactPart1Re = /^1\\s*(?:part|phần)$/i;

  const findPart1Button = () => {
    const allClickables = Array.from(
      document.querySelectorAll('button, [role="tab"], [role="radio"], [role="button"], label, a, span, div')
    ).filter((el) => {
      if (!isVisible(el)) return false;
      const txt = norm(el.innerText || el.textContent);
      if (!exactPart1Re.test(txt)) return false;
      if (el.querySelector("button")) return false;
      return true;
    });
    if (allClickables.length === 0) return null;
    const scored = allClickables.map((el) => {
      let score = 0;
      if (el.tagName === "BUTTON") score += 100;
      if (el.hasAttribute("aria-pressed")) score += 90;
      const parentTxt = normLower(el.parentElement ? el.parentElement.textContent : "");
      if (parentTxt.includes("nhiều part") || parentTxt.includes("prompt 5") || parentTxt.includes("minimax")) {
        score += 150;
      }
      return { el, score };
    });
    scored.sort((a, b) => b.score - a.score);
    return scored[0].el;
  };

  const partBtn = findPart1Button();
  if (partBtn) {
    if (partBtn.getAttribute("aria-pressed") !== "true") {
      clickReliably(partBtn);
      await sleep(250);
    }
    modeSelectedLabel = norm(partBtn.innerText || partBtn.textContent) || "1 part";
  }

  // 3. Fill the "Link video" textarea using React-compatible native setter
  const setNativeValue = (el, val) => {
    const proto = el.tagName === "TEXTAREA"
      ? window.HTMLTextAreaElement.prototype
      : window.HTMLInputElement.prototype;
    const setter = Object.getOwnPropertyDescriptor(proto, "value")?.set;
    el.focus();
    if (setter) {
      setter.call(el, val);
    } else {
      el.value = val;
    }
    try {
      el.dispatchEvent(new InputEvent("input", { bubbles: true, data: val, inputType: "insertFromPaste" }));
    } catch {
      el.dispatchEvent(new Event("input", { bubbles: true }));
    }
    el.dispatchEvent(new Event("change", { bubbles: true }));
  };
  setNativeValue(urlInput, REELS_URL);
  await sleep(350);

  // Confirm "1 part" is active right before submitting
  const partBtn2 = findPart1Button();
  if (partBtn2 && partBtn2.getAttribute("aria-pressed") !== "true") {
    clickReliably(partBtn2);
    await sleep(250);
  }

  // 4. Find & click the exact "Tải về" submit button
  const findSubmitButton = () => {
    const form = urlInput.closest("form") || document;
    const btns = Array.from(form.querySelectorAll('button, [role="button"]')).filter((el) => {
      if (!isVisible(el)) return false;
      const t = normLower(el.innerText || el.textContent);
      if (!t || t.length > 50) return false;
      if (
        t.includes("quét") ||
        t.includes("trending") ||
        t.includes("up video") ||
        t.includes("từ máy") ||
        t.includes("upload") ||
        t.includes("copy") ||
        t.includes("sao chép") ||
        t.includes("chép link") ||
        exactPart1Re.test(t) ||
        t.includes("nhiều part") ||
        t === "admin" ||
        t === "minimax" ||
        t === "15s" ||
        t.includes("prompt 5")
      ) {
        return false;
      }
      return true;
    });

    const urlRect = urlInput.getBoundingClientRect();
    const scored = btns.map((el) => {
      const t = normLower(el.innerText || el.textContent);
      const r = el.getBoundingClientRect();
      let score = 0;
      if (el.getAttribute("type") === "submit") score += 200;
      if (t === "tải về" || t === "tai ve") score += 250;
      else if (t.includes("tải về") || t.includes("tải 1 video") || t.includes("download")) score += 180;
      if (Math.abs(r.top - urlRect.top) < 80) score += 60;
      return { el, score };
    });
    scored.sort((a, b) => b.score - a.score);
    return scored.length > 0 && scored[0].score > 0 ? scored[0].el : null;
  };

  let submitBtn = null;
  const btnWaitStart = Date.now();
  while (Date.now() - btnWaitStart < 4000) {
    const cand = findSubmitButton();
    if (cand && !cand.disabled && cand.getAttribute("aria-disabled") !== "true") {
      submitBtn = cand;
      break;
    }
    await sleep(200);
  }

  if (!submitBtn) {
    return {
      ok: false,
      logged_in: true,
      mode_selected: modeSelectedLabel,
      error_code: "TTD_SUBMIT_NOT_READY",
      error: "Không tìm thấy hoặc nút 'Tải về' chưa sẵn sàng sau khi điền link Reels trên ttdtools.site/ripper."
    };
  }

  const initialCardCount = document.querySelectorAll(".cv-auto.grid").length;
  submitTriggered = true;
  const submittedAt = Date.now();
  clickReliably(submitBtn);

  // 5. DOM fallback specifically matched to VideoCard (button[title=source_url]) + Ge (p.whitespace-pre-wrap)
  const readExactTtdDomPrompt = (allowExistingCard) => {
    // Scroll "Tải gần đây" / first card into view so content-visibility:auto renders it
    const cards = Array.from(document.querySelectorAll(".cv-auto.grid"));
    if (cards.length === 0) return null;

    // Pick card matching TARGET_MEDIA_ID / TARGET_URL_KEY via VideoCard's "Chép link" button[title=source_url]
    let matchedCard = cards.find((card) => {
      const linkBtn = card.querySelector("button[title]");
      return linkBtn && matchesTargetUrl(linkBtn.getAttribute("title") || "");
    });
    if (!matchedCard && (cards.length > initialCardCount || allowExistingCard)) {
      matchedCard = cards[0];
    }
    if (!matchedCard) return null;

    // Check if this card is still actively loading/processing
    const cardTextLower = normLower(matchedCard.textContent || "");
    const hasSpinner = Boolean(matchedCard.querySelector(".animate-spin"));
    if (hasSpinner && (cardTextLower.includes("đang xử lý") || cardTextLower.includes("đang phân tích video"))) {
      return null;
    }

    // Read the exact Ge prompt <p class="text-sm whitespace-pre-wrap ..."> using textContent (ignores line-clamp!)
    const promptBoxes = Array.from(matchedCard.querySelectorAll("div.rounded-xl.border p.whitespace-pre-wrap, p.whitespace-pre-wrap"));
    for (const p of promptBoxes) {
      const txt = String(p.textContent || "").trim();
      if (txt.length >= 25 && !txt.startsWith("http") && !txt.includes("Prompt đã sẵn sàng, bấm Tạo video")) {
        return txt;
      }
    }
    return null;
  };

  let trackedDownloadId = null;
  let clickedAnalyzeFallback = false;

  // Poll loop: primary = Inertia XHR props.downloads JSON; secondary = exact DOM VideoCard/Ge reader
  while (Date.now() - submittedAt < MAX_WAIT_MS) {
    await sleep(1000);

    const nowPath = (window.location.pathname || "").toLowerCase();
    if (nowPath.includes("/login") || nowPath.includes("/signin")) {
      return {
        ok: false,
        logged_in: false,
        mode_selected: modeSelectedLabel,
        error_code: "TTD_AUTH_REQUIRED",
        error: "Phiên đăng nhập ttdtools.site đã hết hạn."
      };
    }

    // Immediate validation error returned by Inertia POST /ripper
    if (postResponseReceivedAt > 0 && latestInertiaErrors && typeof latestInertiaErrors === "object") {
      const errMsg = latestInertiaErrors.url || latestInertiaErrors.part_size || latestInertiaErrors.market || latestInertiaErrors.file;
      if (typeof errMsg === "string" && errMsg.trim()) {
        return {
          ok: false,
          logged_in: true,
          mode_selected: modeSelectedLabel,
          error_code: "TTD_VALIDATION_ERROR",
          error: "TTD Ripper báo lỗi: " + errMsg.trim()
        };
      }
    }

    // Primary check: structured Inertia props.downloads
    let targetStillBusy = false;
    if (Array.isArray(latestDownloads) && latestDownloads.length > 0) {
      let target = null;

      if (trackedDownloadId !== null) {
        target = latestDownloads.find((d) => String(d && d.id) === trackedDownloadId) || null;
      }

      if (!target) {
        // Priority 1: brand-new download matching our URL
        const brandNewMatching = latestDownloads.find(
          (d) => d && !initialDownloadIds.has(String(d.id)) && matchesTargetUrl(d.source_url)
        );
        // Priority 2: any brand-new download (e.g. Facebook redirected canonical URL)
        const brandNewAny = latestDownloads.find(
          (d) => d && !initialDownloadIds.has(String(d.id))
        );
        if (brandNewMatching) {
          target = brandNewMatching;
          trackedDownloadId = String(brandNewMatching.id);
        } else if (brandNewAny) {
          target = brandNewAny;
          trackedDownloadId = String(brandNewAny.id);
        } else if (postResponseReceivedAt > 0 || Date.now() - submittedAt >= 4000) {
          // Priority 3: TTD reused/deduplicated an existing download with matching URL
          const existingMatching = latestDownloads.find((d) => d && matchesTargetUrl(d.source_url));
          if (existingMatching) {
            target = existingMatching;
            trackedDownloadId = String(existingMatching.id);
          }
        }
      }

      if (target) {
        const dlStatus = String(target.status || "").toLowerCase();
        const an = target.analysis && typeof target.analysis === "object" ? target.analysis : null;
        const anStatus = String((an && an.status) || "").toLowerCase();
        targetStillBusy =
          dlStatus === "pending" ||
          dlStatus === "processing" ||
          anStatus === "pending" ||
          anStatus === "processing";

        if (dlStatus === "failed") {
          return {
            ok: false,
            logged_in: true,
            mode_selected: modeSelectedLabel,
            error_code: "TTD_DOWNLOAD_FAILED",
            error: "TTD Ripper không tải được video Reels này: " + String(target.error || "Tải thất bại")
          };
        }

        if (an && anStatus === "failed") {
          return {
            ok: false,
            logged_in: true,
            mode_selected: modeSelectedLabel,
            error_code: "TTD_ANALYSIS_FAILED",
            error: "TTD Ripper không phân tích được video thành prompt: " + String(an.error || "Phân tích thất bại")
          };
        }

        if (an && an.hidden === true && anStatus === "ready") {
          return {
            ok: false,
            logged_in: true,
            mode_selected: modeSelectedLabel,
            error_code: "TTD_PROMPT_HIDDEN",
            error: "Tài khoản TTD hiện tại đang ẩn nội dung prompt (chỉ cho bấm Tạo video trực tiếp trên TTD)."
          };
        }

        if (dlStatus === "ready" && an && anStatus === "ready") {
          const extracted = extractPromptFromDownload(target);
          if (extracted) {
            return {
              ok: true,
              logged_in: true,
              prompt: extracted,
              mode_selected: modeSelectedLabel
            };
          }
        }

        // Edge case: video finished downloading (status=ready) but analysis never started automatically -> click "Chuyển thành prompt" once
        if (dlStatus === "ready" && !an && !clickedAnalyzeFallback && Date.now() - submittedAt >= 8000) {
          const cards = Array.from(document.querySelectorAll(".cv-auto.grid"));
          const matchedCard = cards.find((card) => {
            const linkBtn = card.querySelector("button[title]");
            return linkBtn && matchesTargetUrl(linkBtn.getAttribute("title") || "");
          }) || cards[0];
          if (matchedCard) {
            const analyzeBtn = Array.from(matchedCard.querySelectorAll("button")).find((b) =>
              normLower(b.textContent).includes("chuyển thành prompt")
            );
            if (analyzeBtn && !analyzeBtn.disabled) {
              clickedAnalyzeFallback = true;
              clickReliably(analyzeBtn);
            }
          }
        }
      }
    }

    // Secondary check: scroll top card into view & read exact Ge <p.whitespace-pre-wrap> from DOM
    if (!targetStillBusy && Date.now() - submittedAt >= 3500) {
      const firstCard = document.querySelector(".cv-auto.grid");
      if (firstCard && (Date.now() - submittedAt) % 4000 < 1200) {
        try { firstCard.scrollIntoView({ block: "nearest" }); } catch {}
      }
      const allowExisting = postResponseReceivedAt > 0 || Date.now() - submittedAt >= 6000;
      const domPrompt = readExactTtdDomPrompt(allowExisting);
      if (domPrompt) {
        return {
          ok: true,
          logged_in: true,
          prompt: domPrompt,
          mode_selected: modeSelectedLabel
        };
      }
    }
  }

  // Final fallback check before timeout
  const finalDomPrompt = readExactTtdDomPrompt(true);
  if (finalDomPrompt) {
    return {
      ok: true,
      logged_in: true,
      prompt: finalDomPrompt,
      mode_selected: modeSelectedLabel
    };
  }

  return {
    ok: false,
    logged_in: true,
    mode_selected: modeSelectedLabel,
    error_code: "TTD_TIMEOUT",
    error: "Hết thời gian chờ TTD Ripper trả prompt (mode 1 part). Bạn có thể bật 'Hiện cửa sổ TTD khi rip' hoặc dán Prompt thủ công."
  };
})();
`;
}

async function runTtdRipPromptSingle(
  reelsUrl: string,
  options: TtdRipPromptOptions = {},
): Promise<TtdRipPromptResult> {
  const cleanReels = (reelsUrl || "").trim();
  if (!cleanReels || !/^https?:\/\//i.test(cleanReels)) {
    return {
      ok: false,
      prompt: null,
      logged_in: false,
      mode_selected: options.mode || "1_part",
      error_code: "INVALID_URL",
      error: "Link Reels đầu vào không hợp lệ.",
    };
  }

  const ripperUrl = normalizeSafeUrl(options.ripperUrl || "", DEFAULT_TTD_RIPPER_URL);
  const mode = options.mode || "1_part";
  const timeoutMs = Math.max(30_000, Math.min(360_000, Number(options.timeoutMs || 240_000)));
  const showWindow = Boolean(options.showWindow);

  const win = new BrowserWindow({
    width: 1180,
    height: 820,
    show: showWindow,
    title: "TTD Ripper (Auto Prompt 1 Part)",
    autoHideMenuBar: true,
    webPreferences: {
      contextIsolation: true,
      nodeIntegration: false,
      sandbox: true,
      partition: IN_APP_PARTITION,
    },
  });

  if (!showWindow) {
    win.webContents.setAudioMuted(true);
  }

  let finished = false;
  const finishCleanup = () => {
    if (finished) return;
    finished = true;
    try {
      if (!win.isDestroyed()) win.destroy();
    } catch {
      // ignore
    }
  };

  try {
    await new Promise<void>((resolve, reject) => {
      const loadTimer = setTimeout(() => {
        reject(new Error("Quá thời gian tải trang ttdtools.site/ripper."));
      }, 25_000);

      win.webContents.once("did-finish-load", () => {
        clearTimeout(loadTimer);
        resolve();
      });
      win.webContents.once("did-fail-load", (_ev, code, desc) => {
        clearTimeout(loadTimer);
        reject(new Error(`Không tải được ttdtools.site/ripper (${code}: ${desc}).`));
      });
      void win.loadURL(ripperUrl).catch((err) => {
        clearTimeout(loadTimer);
        reject(err);
      });
    });

    const currentUrl = win.webContents.getURL();
    if (/\/(login|signin)\b/i.test(currentUrl)) {
      return {
        ok: false,
        prompt: null,
        logged_in: false,
        mode_selected: mode,
        error_code: "TTD_AUTH_REQUIRED",
        error: "Chưa đăng nhập ttdtools.site — hãy bấm 'Đăng nhập TTD Ripper' trong app rồi thử lại.",
      };
    }

    const script = buildTtdRipperAutomationScript(cleanReels, mode, timeoutMs - 5000);
    const rawResult = await Promise.race([
      win.webContents.executeJavaScript(script, true),
      new Promise<TtdRipPromptResult>((resolve) =>
        setTimeout(
          () =>
            resolve({
              ok: false,
              prompt: null,
              logged_in: true,
              mode_selected: mode,
              error_code: "TTD_TIMEOUT",
              error: "Quá thời gian chờ TTD Ripper sinh prompt.",
            }),
          timeoutMs,
        ),
      ),
    ]);

    if (rawResult && typeof rawResult === "object") {
      const r = rawResult as Record<string, unknown>;
      return {
        ok: Boolean(r.ok),
        prompt: typeof r.prompt === "string" && r.prompt.trim() ? r.prompt.trim() : null,
        logged_in: Boolean(r.logged_in),
        mode_selected: typeof r.mode_selected === "string" ? r.mode_selected : mode,
        error_code: typeof r.error_code === "string" ? r.error_code : undefined,
        error: typeof r.error === "string" ? r.error : undefined,
      };
    }

    return {
      ok: false,
      prompt: null,
      logged_in: true,
      mode_selected: mode,
      error_code: "TTD_UNKNOWN",
      error: "Không đọc được phản hồi từ TTD Ripper.",
    };
  } catch (err) {
    return {
      ok: false,
      prompt: null,
      logged_in: false,
      mode_selected: mode,
      error_code: "TTD_LOAD_ERROR",
      error: err instanceof Error ? err.message : String(err),
    };
  } finally {
    finishCleanup();
  }
}

export function ripPromptFromTtdQueued(
  reelsUrl: string,
  options: TtdRipPromptOptions = {},
): Promise<TtdRipPromptResult> {
  const next = ttdQueue.then(() => runTtdRipPromptSingle(reelsUrl, options));
  ttdQueue = next.catch(() => undefined);
  return next;
}
