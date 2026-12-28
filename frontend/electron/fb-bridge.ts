import crypto from "node:crypto";
import http from "node:http";
import { BrowserWindow, session } from "electron";
import { getTtdSessionStatus, ripPromptFromTtdQueued } from "./ttd-bridge";

export interface ElectronBridgeInfo {
  url: string;
  token: string;
}

export interface FbCommentExtractResult {
  ok: boolean;
  story_url: string | null;
  comment_excerpt: string | null;
  logged_in: boolean;
  comments_scanned: number;
  error?: string;
}

export interface FbSessionStatus {
  logged_in: boolean;
  cookie_count: number;
}

const IN_APP_PARTITION = "persist:in-app-browser";

let bridgeServer: http.Server | null = null;
let bridgeInfo: ElectronBridgeInfo | null = null;
let extractQueue: Promise<unknown> = Promise.resolve();

function normalizeFacebookUrl(rawUrl: string): string | null {
  try {
    const parsed = new URL(rawUrl.trim());
    if (parsed.protocol !== "http:" && parsed.protocol !== "https:") {
      return null;
    }
    const host = parsed.hostname.toLowerCase();
    if (
      host !== "facebook.com" &&
      !host.endsWith(".facebook.com") &&
      host !== "fb.watch"
    ) {
      return null;
    }
    if (
      host === "web.facebook.com" ||
      host === "m.facebook.com" ||
      host === "mbasic.facebook.com" ||
      host === "touch.facebook.com"
    ) {
      parsed.hostname = "www.facebook.com";
    }
    return parsed.toString();
  } catch {
    return null;
  }
}

export async function getFacebookSessionStatus(): Promise<FbSessionStatus> {
  try {
    const ses = session.fromPartition(IN_APP_PARTITION);
    const cookies = await ses.cookies.get({ domain: "facebook.com" });
    const names = new Set(cookies.map((c) => c.name));
    return {
      logged_in: names.has("c_user") && names.has("xs"),
      cookie_count: cookies.length,
    };
  } catch {
    return { logged_in: false, cookie_count: 0 };
  }
}

async function exportFacebookNetscapeCookies(): Promise<{
  logged_in: boolean;
  netscape_cookies: string | null;
}> {
  try {
    const ses = session.fromPartition(IN_APP_PARTITION);
    const cookies = await ses.cookies.get({ domain: "facebook.com" });
    const names = new Set(cookies.map((c) => c.name));
    const loggedIn = names.has("c_user") && names.has("xs");
    if (!loggedIn || cookies.length === 0) {
      return { logged_in: false, netscape_cookies: null };
    }
    const lines: string[] = [
      "# Netscape HTTP Cookie File",
      "# Exported locally from AutoReel Studio in-app browser session",
    ];
    for (const c of cookies) {
      const domain = c.domain || ".facebook.com";
      const includeSub = domain.startsWith(".") ? "TRUE" : "FALSE";
      const path = c.path || "/";
      const secure = c.secure ? "TRUE" : "FALSE";
      const expiry = c.expirationDate ? Math.floor(c.expirationDate) : 0;
      lines.push(`${domain}\t${includeSub}\t${path}\t${secure}\t${expiry}\t${c.name}\t${c.value}`);
    }
    return { logged_in: true, netscape_cookies: `${lines.join("\n")}\n` };
  } catch {
    return { logged_in: false, netscape_cookies: null };
  }
}

const DOM_COMMENT_SCAN_SCRIPT = `
(async () => {
  const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
  const ignoredSuffixes = [
    "facebook.com", "fb.com", "fb.watch", "fb.me", "m.me", "fbcdn.net", "fbsbx.com",
    "messenger.com", "instagram.com", "cdninstagram.com", "tiktok.com", "youtube.com",
    "youtu.be", "threads.net", "threads.com", "twitter.com", "x.com", "wa.me", "t.me",
    "googleapis.com", "gstatic.com", "w3.org", "schema.org", "apple.com", "play.google.com"
  ];
  const assetRe = /\\.(?:js|css|png|jpe?g|webp|gif|svg|ico|woff2?|ttf|mp4|m4a|mp3|webm|avif)(?:\\?|$)/i;
  const urlRe = /\\b(?:https?:\\/\\/[^\\s<>'"()\\[\\]]+|www\\.[a-z0-9.-]+\\.[a-z]{2,}(?:\\/[^\\s<>'"()\\[\\]]*)?)/gi;

  const unwrap = (raw) => {
    let u = String(raw || "").trim().replace(/[.,;:!?…"'”’)]+$/g, "");
    if (/^www\\./i.test(u)) u = "https://" + u;
    try {
      const parsed = new URL(u);
      const h = parsed.hostname.toLowerCase();
      if ((h === "l.facebook.com" || h.endsWith(".facebook.com")) && parsed.pathname.startsWith("/l.php")) {
        const target = parsed.searchParams.get("u");
        if (target && /^https?:\\/\\//i.test(target)) u = target.trim();
      }
    } catch {}
    return u;
  };

  const isValidStoryUrl = (u) => {
    try {
      const parsed = new URL(u);
      if (parsed.protocol !== "http:" && parsed.protocol !== "https:") return false;
      const h = parsed.hostname.toLowerCase();
      if (!h.includes(".")) return false;
      if (ignoredSuffixes.some((s) => h === s || h.endsWith("." + s))) return false;
      if (assetRe.test(parsed.pathname)) return false;
      return true;
    } catch {
      return false;
    }
  };

  const scanContainerForLink = (el) => {
    if (!el) return null;
    const anchors = Array.from(el.querySelectorAll("a[href]"));
    for (const a of anchors) {
      const href = unwrap(a.getAttribute("href") || a.href || "");
      if (isValidStoryUrl(href)) return href;
    }
    const text = (el.innerText || el.textContent || "").trim();
    const matches = text.match(urlRe) || [];
    for (const m of matches) {
      const u = unwrap(m);
      if (isValidStoryUrl(u)) return u;
    }
    return null;
  };

  const findComments = () => {
    return Array.from(document.querySelectorAll('[role="article"]')).filter((el) => {
      const aria = (el.getAttribute("aria-label") || "").toLowerCase();
      const txt = (el.innerText || "").trim();
      return txt.length > 0 && (aria.includes("comment") || aria.includes("bình luận") || el.querySelector('a[href*="l.facebook.com/l.php"]') !== null || txt.includes("http"));
    });
  };

  // Try clicking Comment button on Reels if comments are not visible yet
  await sleep(1400);
  if (findComments().length === 0) {
    const btns = Array.from(document.querySelectorAll('[role="button"], button'));
    const commentBtn = btns.find((b) => {
      const lbl = ((b.getAttribute("aria-label") || "") + " " + (b.innerText || "")).trim().toLowerCase();
      return (
        lbl === "comment" ||
        lbl === "comments" ||
        lbl === "bình luận" ||
        lbl.startsWith("comment") ||
        lbl.startsWith("bình luận") ||
        lbl.includes("leave a comment") ||
        lbl.includes("view comments") ||
        lbl.includes("xem bình luận")
      );
    });
    if (commentBtn) {
      try { commentBtn.click(); } catch {}
    }
  }

  // Poll up to ~4.5s for comments to render
  let comments = [];
  for (let i = 0; i < 9; i++) {
    comments = findComments();
    if (comments.length > 0) break;
    await sleep(500);
  }

  // Expand "See more" / "Xem thêm" inside top 3 comments if present
  for (const c of comments.slice(0, 3)) {
    const moreBtns = Array.from(c.querySelectorAll('[role="button"]')).filter((b) => {
      const t = (b.innerText || "").trim().toLowerCase();
      return t === "see more" || t === "xem thêm";
    });
    for (const mb of moreBtns) {
      try { mb.click(); } catch {}
    }
  }
  if (comments.length > 0) await sleep(350);

  // Score comments: prioritize Pinned > Author > First comments
  const ranked = comments.slice(0, 20).map((el, idx) => {
    const txt = (el.innerText || "").trim();
    const low = txt.toLowerCase();
    let priority = 0;
    if (low.includes("pinned") || low.includes("đã ghim") || low.includes("ghim")) priority += 100;
    if (low.includes("author") || low.includes("tác giả")) priority += 50;
    return { el, txt, idx, priority };
  });
  ranked.sort((a, b) => (b.priority - a.priority) || (a.idx - b.idx));

  for (const item of ranked) {
    const found = scanContainerForLink(item.el);
    if (found) {
      return {
        story_url: found,
        comment_excerpt: item.txt.slice(0, 220),
        comments_scanned: comments.length
      };
    }
  }

  // Fallback: check any outbound l.facebook.com/l.php anchor anywhere in the page (e.g. expanded caption or comment drawer)
  const outboundAnchors = Array.from(document.querySelectorAll('a[href*="l.facebook.com/l.php"]'));
  for (const a of outboundAnchors) {
    const href = unwrap(a.getAttribute("href") || a.href || "");
    if (isValidStoryUrl(href)) {
      return {
        story_url: href,
        comment_excerpt: (a.innerText || "").trim().slice(0, 220) || null,
        comments_scanned: comments.length
      };
    }
  }

  return {
    story_url: null,
    comment_excerpt: null,
    comments_scanned: comments.length
  };
})();
`;

async function runCommentExtractionSingle(
  rawUrl: string,
  timeoutMs = 20_000,
): Promise<FbCommentExtractResult> {
  const safeUrl = normalizeFacebookUrl(rawUrl);
  const fbStatus = await getFacebookSessionStatus();
  if (!safeUrl) {
    return {
      ok: false,
      story_url: null,
      comment_excerpt: null,
      logged_in: fbStatus.logged_in,
      comments_scanned: 0,
      error: "URL không phải link Facebook hợp lệ.",
    };
  }

  const clampedTimeout = Math.max(8_000, Math.min(35_000, timeoutMs || 20_000));
  let win: BrowserWindow | null = null;
  let timer: NodeJS.Timeout | null = null;

  try {
    win = new BrowserWindow({
      width: 1280,
      height: 900,
      show: false,
      webPreferences: {
        partition: IN_APP_PARTITION,
        contextIsolation: true,
        nodeIntegration: false,
        sandbox: true,
        backgroundThrottling: false,
      },
    });
    win.webContents.setAudioMuted(true);

    const workPromise = (async () => {
      if (!win || win.isDestroyed()) return null;
      await win.loadURL(safeUrl);
      if (!win || win.isDestroyed()) return null;
      const res = (await win.webContents.executeJavaScript(DOM_COMMENT_SCAN_SCRIPT, true)) as {
        story_url: string | null;
        comment_excerpt: string | null;
        comments_scanned: number;
      } | null;
      return res;
    })();

    const timeoutPromise = new Promise<null>((resolve) => {
      timer = setTimeout(() => resolve(null), clampedTimeout);
    });

    const result = await Promise.race([workPromise, timeoutPromise]);
    if (!result) {
      return {
        ok: true,
        story_url: null,
        comment_excerpt: null,
        logged_in: fbStatus.logged_in,
        comments_scanned: 0,
        error: "Hết thời gian quét bình luận Facebook.",
      };
    }
    return {
      ok: true,
      story_url: result.story_url || null,
      comment_excerpt: result.comment_excerpt || null,
      logged_in: fbStatus.logged_in,
      comments_scanned: Number(result.comments_scanned || 0),
    };
  } catch (err) {
    return {
      ok: false,
      story_url: null,
      comment_excerpt: null,
      logged_in: fbStatus.logged_in,
      comments_scanned: 0,
      error: err instanceof Error ? err.message : String(err),
    };
  } finally {
    if (timer) clearTimeout(timer);
    if (win && !win.isDestroyed()) {
      try {
        win.destroy();
      } catch {
        // ignore
      }
    }
  }
}

export function extractFacebookCommentLinkQueued(
  rawUrl: string,
  timeoutMs = 20_000,
): Promise<FbCommentExtractResult> {
  const next = extractQueue.then(() => runCommentExtractionSingle(rawUrl, timeoutMs));
  extractQueue = next.catch(() => undefined);
  return next;
}

function readJsonBody(req: http.IncomingMessage): Promise<Record<string, unknown>> {
  return new Promise((resolve) => {
    const chunks: Buffer[] = [];
    req.on("data", (chunk: Buffer) => {
      chunks.push(chunk);
    });
    req.on("end", () => {
      try {
        const text = Buffer.concat(chunks).toString("utf-8").trim();
        const parsed = text ? JSON.parse(text) : {};
        resolve(typeof parsed === "object" && parsed !== null ? parsed : {});
      } catch {
        resolve({});
      }
    });
    req.on("error", () => resolve({}));
  });
}

export async function startElectronBridgeServer(): Promise<ElectronBridgeInfo> {
  if (bridgeInfo && bridgeServer) {
    return bridgeInfo;
  }

  const token = crypto.randomBytes(24).toString("hex");
  const server = http.createServer(async (req, res) => {
    const reqToken = String(req.headers["x-bridge-token"] || "");
    if (!reqToken || reqToken !== token) {
      res.writeHead(403, { "Content-Type": "application/json" });
      res.end(JSON.stringify({ ok: false, error: "Forbidden" }));
      return;
    }

    const reqUrl = req.url || "/";
    if (req.method === "GET" && reqUrl === "/fb-cookies") {
      const payload = await exportFacebookNetscapeCookies();
      res.writeHead(200, { "Content-Type": "application/json" });
      res.end(JSON.stringify(payload));
      return;
    }

    if (req.method === "GET" && reqUrl === "/fb-status") {
      const payload = await getFacebookSessionStatus();
      res.writeHead(200, { "Content-Type": "application/json" });
      res.end(JSON.stringify(payload));
      return;
    }

    if (req.method === "POST" && reqUrl === "/extract-fb-comment-link") {
      const body = await readJsonBody(req);
      const targetUrl = typeof body.url === "string" ? body.url : "";
      const timeoutMs = typeof body.timeout_ms === "number" ? body.timeout_ms : 20_000;
      const result = await extractFacebookCommentLinkQueued(targetUrl, timeoutMs);
      res.writeHead(200, { "Content-Type": "application/json" });
      res.end(JSON.stringify(result));
      return;
    }

    if (req.method === "GET" && reqUrl === "/ttd/session") {
      const payload = await getTtdSessionStatus();
      res.writeHead(200, { "Content-Type": "application/json" });
      res.end(JSON.stringify(payload));
      return;
    }

    if (req.method === "POST" && reqUrl === "/ttd/rip-prompt") {
      req.setTimeout(360_000);
      res.setTimeout(360_000);
      const body = await readJsonBody(req);
      const reelsUrl = typeof body.reels_url === "string" ? body.reels_url : "";
      const ripperUrl = typeof body.ripper_url === "string" ? body.ripper_url : undefined;
      const mode = typeof body.mode === "string" ? body.mode : "1_part";
      const timeoutMs = typeof body.timeout_ms === "number" ? body.timeout_ms : 240_000;
      const showWindow = Boolean(body.show_window);
      const result = await ripPromptFromTtdQueued(reelsUrl, {
        ripperUrl,
        mode,
        timeoutMs,
        showWindow,
      });
      res.writeHead(200, { "Content-Type": "application/json" });
      res.end(JSON.stringify(result));
      return;
    }

    res.writeHead(404, { "Content-Type": "application/json" });
    res.end(JSON.stringify({ ok: false, error: "Not found" }));
  });

  await new Promise<void>((resolve, reject) => {
    server.once("error", reject);
    server.listen(0, "127.0.0.1", () => resolve());
  });

  const addr = server.address();
  const port = typeof addr === "object" && addr ? addr.port : 0;
  bridgeServer = server;
  bridgeInfo = {
    url: `http://127.0.0.1:${port}`,
    token,
  };
  return bridgeInfo;
}

export function getElectronBridgeInfo(): ElectronBridgeInfo | null {
  return bridgeInfo;
}

export function stopElectronBridgeServer(): void {
  if (bridgeServer) {
    try {
      bridgeServer.close();
    } catch {
      // ignore
    }
    bridgeServer = null;
  }
  bridgeInfo = null;
}
