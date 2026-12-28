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

  // Wait up to 10s for SPA form ("Link video" textarea / "Tải về" button) to hydrate
  const waitStart = Date.now();
  while (Date.now() - waitStart < 10000) {
    if (document.querySelector("textarea") && document.querySelector("button")) break;
    await sleep(250);
  }
  await sleep(400);

  // Install fetch interceptor — ONLY records prompts AFTER submitTriggered = true
  let submitTriggered = false;
  let lastNetworkPromptAt = 0;
  const capturedPrompts = [];
  const isJunkText = (txt) => {
    const l = normLower(txt);
    if (l.length < 40) return true;
    if (l.startsWith("http://") || l.startsWith("https://") || l.startsWith("<!doctype")) return true;
    if (l.includes("không có nước / ngôn ngữ nào khớp")) return true;
    if (l.includes("tải video ra prompt") && l.includes("thị trường mới")) return true;
    return false;
  };

  const extractPromptFromObject = (obj, depth = 0) => {
    if (!obj || depth > 6) return null;
    if (typeof obj === "string") {
      const t = obj.trim();
      return isJunkText(t) ? null : t;
    }
    if (Array.isArray(obj)) {
      // Combine multiple strings/parts if it's an array of prompt strings/objects
      for (const item of obj) {
        const found = extractPromptFromObject(item, depth + 1);
        if (found) return found;
      }
      return null;
    }
    if (typeof obj === "object") {
      const priorityKeys = [
        "prompt",
        "full_prompt",
        "fullPrompt",
        "video_prompt",
        "videoPrompt",
        "generated_prompt",
        "generatedPrompt",
        "prompts",
        "parts",
        "scenes",
        "result",
        "output",
        "data",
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
      if (!submitTriggered) return resp;
      try {
        const urlStr = (typeof args[0] === "string" ? args[0] : (args[0] && args[0].url) || "").toLowerCase();
        const ignoreUrl =
          !urlStr ||
          urlStr.includes("/auth") ||
          urlStr.includes("/login") ||
          urlStr.includes("/me") ||
          urlStr.includes("/user") ||
          urlStr.includes("/market") ||
          urlStr.includes("/country") ||
          urlStr.includes("/config") ||
          urlStr.includes("/settings");
        if (!ignoreUrl) {
          const cloned = resp.clone();
          const ctype = (cloned.headers.get("content-type") || "").toLowerCase();
          if (ctype.includes("application/json")) {
            const data = await cloned.json();
            const found = extractPromptFromObject(data);
            if (found && !initialOutputs.has(found)) {
              capturedPrompts.push(found);
              lastNetworkPromptAt = Date.now();
            }
          } else if (ctype.includes("text/plain") || ctype.includes("text/event-stream")) {
            const rawText = await cloned.text();
            if (rawText && rawText.trim().length >= 40) {
              const lines = rawText.split(/\\r?\\n/);
              let streamed = "";
              for (const ln of lines) {
                if (ln.startsWith("data:")) {
                  const payloadStr = ln.slice(5).trim();
                  if (!payloadStr || payloadStr === "[DONE]") continue;
                  try {
                    const parsed = JSON.parse(payloadStr);
                    const delta = parsed.delta || parsed.chunk || parsed.token;
                    if (typeof delta === "string") {
                      streamed += delta;
                    } else {
                      const found = extractPromptFromObject(parsed);
                      if (found && !initialOutputs.has(found)) {
                        capturedPrompts.push(found);
                        lastNetworkPromptAt = Date.now();
                      }
                    }
                  } catch {
                    if (payloadStr.length >= 2) streamed += payloadStr;
                  }
                }
              }
              if (streamed.trim().length >= 40 && !isJunkText(streamed) && !initialOutputs.has(streamed.trim())) {
                capturedPrompts.push(streamed.trim());
                lastNetworkPromptAt = Date.now();
              }
            }
          }
        }
      } catch {}
      return resp;
    };
  } catch {}

  // Helper: inspect the nearest label text right above / inside a field wrapper
  const getFieldLabelText = (el) => {
    const pieces = [];
    if (el.id) {
      const explicitLabel = document.querySelector('label[for="' + CSS.escape(el.id) + '"]');
      if (explicitLabel) pieces.push(norm(explicitLabel.textContent));
    }
    let cur = el.parentElement;
    for (let depth = 0; depth < 3 && cur; depth++) {
      // Check label/heading elements directly inside this field container (not the whole page!)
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

  // Snapshot initial outputs & form inputs before touching anything
  const initialOutputs = new Set();
  const initialFormFields = new Set(Array.from(document.querySelectorAll("input, textarea")));
  for (const el of document.querySelectorAll("textarea, pre, code")) {
    const t = ((el.value !== undefined ? el.value : el.innerText) || "").trim();
    if (t) initialOutputs.add(t);
  }

  // 1. Find the EXACT "Link video" textarea (NEVER "Thị trường mới" or "Bối cảnh mới")
  const findLinkVideoInput = () => {
    const candidates = Array.from(document.querySelectorAll("textarea, input")).filter((el) => {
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

      // Hard reject market/language/context inputs ("Thị trường mới", "Bối cảnh mới")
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

      // Strong match for "Link video" label
      if (labelTxt.includes("link video")) score += 300;
      else if (labelTxt.includes("link") || labelTxt.includes("url")) score += 120;

      if (attrs.includes("url") || attrs.includes("link") || attrs.includes("http") || attrs.includes("reel") || attrs.includes("video")) {
        score += 80;
      }

      // On ttdtools.site/ripper, "Link video" is a <textarea> at the top of the card
      if (el.tagName === "TEXTAREA") score += 90;
      // Earlier / higher on page gets a tie-breaker bonus
      score += Math.max(0, 40 - Math.floor(rect.top / 20));

      return { el, score, labelTxt, tag: el.tagName };
    });

    scored.sort((a, b) => b.score - a.score);
    if (scored.length > 0 && scored[0].score > 0) {
      return scored[0].el;
    }
    return null;
  };

  const urlInput = findLinkVideoInput();
  if (!urlInput) {
    return {
      ok: false,
      logged_in: true,
      mode_selected: MODE,
      error_code: "TTD_INPUT_NOT_FOUND",
      error: "Không tìm thấy ô 'Link video' trên trang ttdtools.site/ripper. Hãy bật 'Hiện cửa sổ TTD khi rip' để kiểm tra giao diện."
    };
  }

  // 2. Select "1 part" under "Độ dài part" (match exact "1 part" pill button)
  let modeSelectedLabel = MODE;
  const exactPart1Re = /^1\\s*(?:part|phần)$/i;

  const findPart1Button = () => {
    // First look inside the segmented control near "Độ dài part" (siblings include "Nhiều part" / "Prompt 5")
    const allClickables = Array.from(
      document.querySelectorAll('button, [role="tab"], [role="radio"], [role="button"], label, a, span, div')
    ).filter((el) => {
      if (!isVisible(el)) return false;
      const txt = norm(el.innerText || el.textContent);
      if (!exactPart1Re.test(txt)) return false;
      // Prefer deepest element (skip outer wrappers that contain child buttons)
      if (el.querySelector("button")) return false;
      return true;
    });

    if (allClickables.length === 0) return null;

    const scored = allClickables.map((el) => {
      let score = 0;
      if (el.tagName === "BUTTON") score += 100;
      const role = (el.getAttribute("role") || "").toLowerCase();
      if (role === "tab" || role === "radio" || role === "button") score += 80;
      const parentTxt = normLower(el.parentElement ? el.parentElement.textContent : "");
      if (parentTxt.includes("nhiều part") || parentTxt.includes("prompt 5") || parentTxt.includes("minimax")) {
        score += 150;
      }
      const grandTxt = normLower(
        el.parentElement && el.parentElement.parentElement ? el.parentElement.parentElement.textContent : ""
      );
      if (grandTxt.includes("độ dài part")) score += 120;
      return { el, score };
    });
    scored.sort((a, b) => b.score - a.score);
    return scored[0].el;
  };

  const partBtn = findPart1Button();
  if (partBtn) {
    clickReliably(partBtn);
    modeSelectedLabel = norm(partBtn.innerText || partBtn.textContent) || "1 part";
    await sleep(300);
  } else {
    // Fallback <select>
    for (const sel of Array.from(document.querySelectorAll("select")).filter(isVisible)) {
      const opt = Array.from(sel.options).find((o) =>
        exactPart1Re.test(norm(o.text)) || (o.value || "").trim() === "1" || (o.value || "").toLowerCase() === "1_part"
      );
      if (opt) {
        sel.value = opt.value;
        sel.dispatchEvent(new Event("change", { bubbles: true }));
        modeSelectedLabel = norm(opt.text || opt.value) || "1 part";
        break;
      }
    }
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
  await sleep(450);

  // Re-verify "1 part" is still selected after filling URL (in case form reset anything)
  const partBtnCheck = findPart1Button();
  if (partBtnCheck) {
    const cls = (partBtnCheck.className || "").toString().toLowerCase();
    const ariaSel = partBtnCheck.getAttribute("aria-selected") || partBtnCheck.getAttribute("aria-pressed");
    if (ariaSel !== "true" && !cls.includes("bg-green") && !cls.includes("bg-lime") && !cls.includes("active")) {
      clickReliably(partBtnCheck);
      await sleep(250);
    }
  }

  // Snapshot all visible copy-adjacent text blocks right BEFORE clicking "Tải về"
  for (const el of document.querySelectorAll("textarea, pre, code")) {
    const t = ((el.value !== undefined ? el.value : el.innerText) || "").trim();
    if (t) initialOutputs.add(t);
  }
  const initialCopyTexts = new Set();
  for (const cb of Array.from(document.querySelectorAll('button, [role="button"]')).filter(isVisible)) {
    const t = normLower((cb.innerText || "") + " " + (cb.getAttribute("aria-label") || ""));
    if (t.includes("copy") || t.includes("sao chép")) {
      const box = cb.closest("section, article, div");
      if (box && box.innerText) initialCopyTexts.add(box.innerText.trim());
    }
  }

  // 4. Find & click the exact "Tải về" submit button (wait up to 4s for React to enable it)
  const findSubmitButton = () => {
    const btns = Array.from(document.querySelectorAll('button, [role="button"]')).filter((el) => {
      if (!isVisible(el)) return false;
      const t = normLower(el.innerText || el.textContent);
      if (!t || t.length > 50) return false;
      if (
        t.includes("quét") ||
        t.includes("trending") ||
        t.includes("up video") ||
        t.includes("từ máy") ||
        t.includes("upload") ||
        t.includes("login") ||
        t.includes("sign in") ||
        t.includes("đăng nhập") ||
        t.includes("logout") ||
        t.includes("đăng xuất") ||
        t.includes("copy") ||
        t.includes("sao chép") ||
        t.includes("clear") ||
        t.includes("xóa") ||
        t.includes("delete") ||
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
      if (t === "tải về" || t === "tai ve") score += 250;
      else if (t.includes("tải về") || t.includes("tai ve")) score += 200;
      else if (t.includes("rip") || t.includes("tạo prompt") || t.includes("generate") || t.includes("download")) score += 120;
      if (el.getAttribute("type") === "submit") score += 30;
      // Right next to "Link video" textarea vertically
      if (Math.abs(r.top - urlRect.top) < 80) score += 60;
      return { el, score, t };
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

  submitTriggered = true;
  clickReliably(submitBtn);
  await sleep(500);

  // 5. Poll for NEW generated prompt (network capture OR newly appeared stable DOM output)
  const readDomPromptCandidate = () => {
    // Priority A: newly appeared textarea / pre / code (excluding all original form inputs!)
    const blocks = Array.from(document.querySelectorAll("textarea, pre, code")).filter((el) => {
      if (initialFormFields.has(el) || !isVisible(el)) return false;
      return true;
    });
    for (const el of blocks) {
      const txt = ((el.value !== undefined ? el.value : el.innerText) || "").trim();
      if (!isJunkText(txt) && !initialOutputs.has(txt) && txt !== REELS_URL) {
        return txt;
      }
    }

    // Priority B: container next to a "Copy" / "Sao chép" button that appeared after submit
    const copyBtns = Array.from(document.querySelectorAll('button, [role="button"]')).filter((el) => {
      if (!isVisible(el)) return false;
      const t = normLower((el.innerText || "") + " " + (el.getAttribute("aria-label") || ""));
      return t.includes("copy") || t.includes("sao chép");
    });
    for (const cb of copyBtns) {
      let parent = cb.parentElement;
      for (let hop = 0; hop < 4 && parent; hop++) {
        const boxText = (parent.innerText || "").trim();
        if (boxText && initialCopyTexts.has(boxText)) {
          break;
        }
        const textCandidates = Array.from(parent.querySelectorAll("pre, textarea, p, div")).filter(isVisible);
        for (const node of textCandidates) {
          if (node.contains(cb) || initialFormFields.has(node)) continue;
          // Skip huge wrapper divs containing multiple sections
          if (node.querySelector("button") && node.tagName === "DIV") continue;
          const txt = ((node.value !== undefined ? node.value : node.innerText) || "").trim();
          if (
            !isJunkText(txt) &&
            txt.length <= 15000 &&
            !initialOutputs.has(txt) &&
            txt !== REELS_URL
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

    // Wait 1.5s after last network prompt chunk so streaming completes cleanly
    if (capturedPrompts.length > 0 && Date.now() - lastNetworkPromptAt >= 1500) {
      const latest = capturedPrompts[capturedPrompts.length - 1];
      if (latest && !isJunkText(latest)) {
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

  if (lastCandidate && !isJunkText(lastCandidate)) {
    return {
      ok: true,
      logged_in: true,
      prompt: lastCandidate,
      mode_selected: modeSelectedLabel
    };
  }

  if (capturedPrompts.length > 0) {
    const latest = capturedPrompts[capturedPrompts.length - 1];
    if (latest && !isJunkText(latest)) {
      return {
        ok: true,
        logged_in: true,
        prompt: latest,
        mode_selected: modeSelectedLabel
      };
    }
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
