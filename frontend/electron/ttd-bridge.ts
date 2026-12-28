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
  const safeTimeout = Math.max(20_000, Math.min(300_000, Math.floor(timeoutMs || 120_000)));

  return `
(async () => {
  const REELS_URL = ${safeUrlJson};
  const MODE = ${safeModeJson};
  const MAX_WAIT_MS = ${safeTimeout};
  const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

  const isVisible = (el) => {
    if (!el) return false;
    const st = window.getComputedStyle(el);
    if (!st || st.display === "none" || st.visibility === "hidden" || st.opacity === "0") return false;
    const rect = el.getBoundingClientRect();
    return rect.width > 4 && rect.height > 4;
  };

  // Check if redirected to login screen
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

  // Install lightweight fetch/XHR interceptor to capture prompt payloads from internal API
  const capturedPrompts = [];
  const extractPromptFromObject = (obj, depth = 0) => {
    if (!obj || depth > 5) return null;
    if (typeof obj === "string") {
      const t = obj.trim();
      if (t.length >= 40 && !t.startsWith("http") && !t.startsWith("<!DOCTYPE")) return t;
      return null;
    }
    if (Array.isArray(obj)) {
      for (const item of obj) {
        const found = extractPromptFromObject(item, depth + 1);
        if (found) return found;
      }
      return null;
    }
    if (typeof obj === "object") {
      const priorityKeys = [
        "prompt",
        "video_prompt",
        "videoPrompt",
        "generated_prompt",
        "generatedPrompt",
        "full_prompt",
        "fullPrompt",
        "prompts",
        "parts",
        "scenes",
        "result",
        "data",
        "output",
        "content",
        "text"
      ];
      for (const k of priorityKeys) {
        if (Object.prototype.hasOwnProperty.call(obj, k)) {
          const found = extractPromptFromObject(obj[k], depth + 1);
          if (found) return found;
        }
      }
    }
    return null;
  };

  try {
    const origFetch = window.fetch.bind(window);
    window.fetch = async (...args) => {
      const resp = await origFetch(...args);
      try {
        const urlStr = typeof args[0] === "string" ? args[0] : (args[0] && args[0].url) || "";
        if (urlStr && (urlStr.includes("rip") || urlStr.includes("prompt") || urlStr.includes("/api/"))) {
          const cloned = resp.clone();
          const ctype = (cloned.headers.get("content-type") || "").toLowerCase();
          if (ctype.includes("application/json")) {
            const data = await cloned.json();
            const found = extractPromptFromObject(data);
            if (found) capturedPrompts.push(found);
          } else if (ctype.includes("text/plain") || ctype.includes("text/event-stream")) {
            const rawText = await cloned.text();
            if (rawText && rawText.trim().length >= 40) {
              const lines = rawText.split(/\\r?\\n/);
              for (const ln of lines) {
                if (ln.startsWith("data:")) {
                  try {
                    const parsed = JSON.parse(ln.slice(5).trim());
                    const found = extractPromptFromObject(parsed);
                    if (found) capturedPrompts.push(found);
                  } catch {}
                }
              }
            }
          }
        }
      } catch {}
      return resp;
    };
  } catch {}

  await sleep(1000);

  // 1. Find URL input field
  const findUrlInput = () => {
    const candidates = Array.from(document.querySelectorAll("input, textarea")).filter((el) => {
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
        el.getAttribute("aria-label") || ""
      ].join(" ").toLowerCase();
      let score = 0;
      if (attrs.includes("url") || attrs.includes("link") || attrs.includes("http")) score += 50;
      if (attrs.includes("reel") || attrs.includes("video") || attrs.includes("tiktok") || attrs.includes("facebook") || attrs.includes("douyin")) score += 40;
      if (el.tagName === "INPUT") score += 10;
      return { el, score };
    });
    scored.sort((a, b) => b.score - a.score);
    return scored.length > 0 ? scored[0].el : null;
  };

  const urlInput = findUrlInput();
  if (!urlInput) {
    return {
      ok: false,
      logged_in: true,
      mode_selected: MODE,
      error_code: "TTD_INPUT_NOT_FOUND",
      error: "Không tìm thấy ô nhập link trên trang ttdtools.site/ripper. Hãy bật 'Hiện cửa sổ TTD khi rip' để kiểm tra giao diện."
    };
  }

  // Snapshot initial text areas / code blocks before submitting so we only pick newly generated output
  const initialOutputs = new Set();
  for (const el of document.querySelectorAll("textarea, pre, code")) {
    const t = ((el.value !== undefined ? el.value : el.innerText) || "").trim();
    if (t) initialOutputs.add(t);
  }

  // Fill URL using React-compatible native value setter
  const setNativeValue = (el, val) => {
    const proto = el.tagName === "TEXTAREA"
      ? window.HTMLTextAreaElement.prototype
      : window.HTMLInputElement.prototype;
    const setter = Object.getOwnPropertyDescriptor(proto, "value")?.set;
    if (setter) {
      setter.call(el, val);
    } else {
      el.value = val;
    }
    el.focus();
    el.dispatchEvent(new Event("input", { bubbles: true }));
    el.dispatchEvent(new Event("change", { bubbles: true }));
  };
  setNativeValue(urlInput, REELS_URL);
  await sleep(300);

  // 2. Select "1 part" mode
  let modeSelectedLabel = MODE;
  const part1Re = /(?:^|\\b)1\\s*(?:part|phần)(?:\\b|$)/i;
  // Try <select> first
  for (const sel of Array.from(document.querySelectorAll("select")).filter(isVisible)) {
    const opt = Array.from(sel.options).find((o) =>
      part1Re.test((o.text || "").trim()) || (o.value || "").trim() === "1" || (o.value || "").toLowerCase() === "1_part"
    );
    if (opt) {
      sel.value = opt.value;
      sel.dispatchEvent(new Event("change", { bubbles: true }));
      modeSelectedLabel = (opt.text || opt.value || "1 part").trim();
      break;
    }
  }
  // Try buttons / tabs / radio labels matching "1 part"
  const modeCandidates = Array.from(
    document.querySelectorAll('button, [role="tab"], [role="radio"], [role="option"], label')
  ).filter(isVisible);
  const partBtn = modeCandidates.find((el) => {
    const txt = (el.innerText || el.textContent || "").trim();
    return txt.length <= 40 && part1Re.test(txt);
  });
  if (partBtn) {
    try {
      partBtn.click();
      modeSelectedLabel = (partBtn.innerText || "1 part").trim();
    } catch {}
    await sleep(250);
  }

  // 3. Click Generate / Rip submit button
  const clickSubmit = () => {
    const btns = Array.from(document.querySelectorAll('button, [role="button"]')).filter((el) => {
      if (!isVisible(el) || el.disabled) return false;
      const t = (el.innerText || el.textContent || "").trim().toLowerCase();
      if (!t || t.length > 50) return false;
      if (t.includes("login") || t.includes("sign in") || t.includes("logout") || t.includes("copy") || t.includes("sao chép") || t.includes("clear") || t.includes("xóa") || t.includes("delete")) {
        return false;
      }
      return true;
    });

    const scored = btns.map((el) => {
      const t = (el.innerText || el.textContent || "").trim().toLowerCase();
      let score = 0;
      if (el.getAttribute("type") === "submit") score += 35;
      if (t.includes("rip")) score += 60;
      if (t.includes("prompt") || t.includes("tạo") || t.includes("generate") || t.includes("analyze") || t.includes("phân tích") || t.includes("extract") || t.includes("start") || t.includes("bắt đầu")) {
        score += 45;
      }
      if (part1Re.test(t)) score -= 50;
      return { el, score };
    });
    scored.sort((a, b) => b.score - a.score);
    if (scored.length > 0 && scored[0].score > 0) {
      scored[0].el.click();
      return true;
    }
    return false;
  };

  if (!clickSubmit()) {
    // Fallback: press Enter inside URL input
    urlInput.dispatchEvent(new KeyboardEvent("keydown", { key: "Enter", code: "Enter", bubbles: true }));
    urlInput.dispatchEvent(new KeyboardEvent("keyup", { key: "Enter", code: "Enter", bubbles: true }));
  }

  // 4. Poll for generated prompt (network capture OR stable DOM output)
  const readDomPromptCandidate = () => {
    // Priority A: visible textarea (not the URL input) / pre / code with new long content
    const blocks = Array.from(document.querySelectorAll("textarea, pre, code")).filter((el) => {
      if (el === urlInput || !isVisible(el)) return false;
      return true;
    });
    for (const el of blocks) {
      const txt = ((el.value !== undefined ? el.value : el.innerText) || "").trim();
      if (txt.length >= 40 && !initialOutputs.has(txt) && txt !== REELS_URL) {
        return txt;
      }
    }

    // Priority B: container next to a "Copy" / "Sao chép" button that appeared after submit
    const copyBtns = Array.from(document.querySelectorAll('button, [role="button"]')).filter((el) => {
      if (!isVisible(el)) return false;
      const t = ((el.innerText || "") + " " + (el.getAttribute("aria-label") || "")).toLowerCase();
      return t.includes("copy") || t.includes("sao chép");
    });
    for (const cb of copyBtns) {
      let parent = cb.parentElement;
      for (let hop = 0; hop < 3 && parent; hop++) {
        const textCandidates = Array.from(parent.querySelectorAll("p, div, span, pre, textarea")).filter(isVisible);
        for (const node of textCandidates) {
          if (node.contains(cb) || node === urlInput) continue;
          const txt = ((node.value !== undefined ? node.value : node.innerText) || "").trim();
          if (
            txt.length >= 60 &&
            txt.length <= 10000 &&
            !initialOutputs.has(txt) &&
            txt !== REELS_URL &&
            !txt.toLowerCase().startsWith("http")
          ) {
            return txt;
          }
        }
        parent = parent.parentElement;
      }
    }
    return null;
  };

  const startedAt = Date.now();
  let lastCandidate = "";
  let stableHits = 0;

  while (Date.now() - startedAt < MAX_WAIT_MS) {
    await sleep(1000);

    // Check if redirected back to login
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

    if (capturedPrompts.length > 0) {
      const latest = capturedPrompts[capturedPrompts.length - 1];
      if (latest && latest.length >= 40) {
        return {
          ok: true,
          logged_in: true,
          prompt: latest,
          mode_selected: modeSelectedLabel
        };
      }
    }

    const domCand = readDomPromptCandidate();
    if (domCand) {
      if (domCand === lastCandidate) {
        stableHits += 1;
        if (stableHits >= 2) {
          return {
            ok: true,
            logged_in: true,
            prompt: domCand,
            mode_selected: modeSelectedLabel
          };
        }
      } else {
        lastCandidate = domCand;
        stableHits = 1;
      }
    }
  }

  if (lastCandidate && lastCandidate.length >= 40) {
    return {
      ok: true,
      logged_in: true,
      prompt: lastCandidate,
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
  const timeoutMs = Math.max(25_000, Math.min(300_000, Number(options.timeoutMs || 120_000)));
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
