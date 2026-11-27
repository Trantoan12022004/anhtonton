import asyncio
import json
from pathlib import Path
import re
import subprocess
import tempfile
from typing import Any
from bs4 import BeautifulSoup, Comment

from app.core.config import get_settings

SITE_RECIPE_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "story_title_selector": {"type": ["string", "null"]},
        "chapter_title_selector": {"type": ["string", "null"]},
        "content_container_selector": {"type": ["string", "null"]},
        "remove_selectors": {"type": "array", "items": {"type": "string"}},
        "first_chapter_url": {"type": ["string", "null"]},
        "toc_url": {"type": ["string", "null"]},
        "chapter_link_selector": {"type": ["string", "null"]},
        "prev_chapter_selector": {"type": ["string", "null"]},
        "next_chapter_selector": {"type": ["string", "null"]},
        "next_disabled_selector": {"type": ["string", "null"]},
        "url_pattern": {"type": ["string", "null"]},
    },
    "required": ["content_container_selector", "remove_selectors"],
}

CHAPTER_EXTRACT_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "title": {"type": ["string", "null"]},
        "paragraphs": {"type": "array", "items": {"type": "string"}},
        "image_urls": {"type": "array", "items": {"type": "string"}},
        "next_url": {"type": ["string", "null"]},
    },
    "required": ["paragraphs"],
}

TRANSLATE_BATCH_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "translations": {"type": "array", "items": {"type": "string"}},
    },
    "required": ["translations"],
}


def clean_html_for_ai(html: str, max_chars: int = 24000) -> str:
    soup = BeautifulSoup(html, "lxml")
    for tag in soup(["script", "style", "svg", "noscript", "iframe", "canvas"]):
        tag.decompose()
    for comment in soup.find_all(string=lambda s: isinstance(s, Comment)):
        comment.extract()

    keep_attrs = {"id", "class", "href", "src", "data-src", "rel", "aria-disabled", "data-page"}
    for el in soup.find_all(True):
        attrs = dict(el.attrs)
        el.attrs = {k: v for k, v in attrs.items() if k in keep_attrs}

    text = str(soup)
    text = re.sub(r"\s{2,}", " ", text)
    if len(text) > max_chars:
        head = text[: int(max_chars * 0.7)]
        tail = text[-int(max_chars * 0.3) :]
        return f"{head}\n<!-- TRUNCATED -->\n{tail}"
    return text


def _extract_json_from_cli_output(stdout: str) -> dict[str, Any] | None:
    raw = (stdout or "").strip()
    if not raw:
        return None
    try:
        parsed = json.loads(raw)
    except json.JSONDecodeError:
        match = re.search(r"\{.*\}", raw, re.DOTALL)
        if not match:
            return None
        try:
            parsed = json.loads(match.group(0))
        except json.JSONDecodeError:
            return None

    if isinstance(parsed, dict):
        # Unwrap common CLI JSON envelope if present
        for wrapper_key in ("result", "output", "response", "text"):
            inner = parsed.get(wrapper_key)
            if isinstance(inner, dict):
                return inner
            if isinstance(inner, str):
                inner_clean = inner.strip()
                if inner_clean.startswith("```"):
                    inner_clean = re.sub(r"^```(?:json)?\s*|\s*```$", "", inner_clean, flags=re.DOTALL)
                try:
                    inner_obj = json.loads(inner_clean)
                    if isinstance(inner_obj, dict):
                        return inner_obj
                except json.JSONDecodeError:
                    pass
        return parsed
    return None


class AgyCliHelper:
    def __init__(self, binary: str | None = None) -> None:
        settings = get_settings()
        self.binary = binary or settings.agy_cli_path

    def check_status(self) -> dict[str, Any]:
        try:
            proc = subprocess.run(
                [self.binary, "--version"],
                capture_output=True,
                text=True,
                timeout=5,
                check=False,
            )
            if proc.returncode == 0:
                ver = (proc.stdout or "").strip().splitlines()[0] if proc.stdout else None
                return {"available": True, "binary": self.binary, "version": ver, "error": None}
            return {
                "available": False,
                "binary": self.binary,
                "version": None,
                "error": (proc.stderr or f"Exit code {proc.returncode}").strip(),
            }
        except FileNotFoundError:
            return {
                "available": False,
                "binary": self.binary,
                "version": None,
                "error": f"Không tìm thấy '{self.binary}' trong PATH.",
            }
        except Exception as exc:
            return {"available": False, "binary": self.binary, "version": None, "error": str(exc)}

    async def _run_structured_prompt(
        self,
        prompt: str,
        schema: dict[str, Any],
        *,
        model: str | None = None,
        timeout_seconds: int = 60,
    ) -> dict[str, Any] | None:
        with tempfile.NamedTemporaryFile(
            mode="w", suffix=".json", encoding="utf-8", delete=False
        ) as tf:
            json.dump(schema, tf)
            schema_path = Path(tf.name)

        try:
            cmd = [
                self.binary,
                "-p",
                prompt,
                "--output-format",
                "json",
                "--json-schema",
                str(schema_path),
                "--disable-slash-commands",
                "--effort",
                "low",
                "--print-timeout",
                f"{timeout_seconds}s",
            ]
            if model and model.strip():
                cmd.extend(["--model", model.strip()])

            proc = await asyncio.create_subprocess_exec(
                *cmd,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
            )
            try:
                stdout_b, _stderr_b = await asyncio.wait_for(
                    proc.communicate(), timeout=timeout_seconds + 10
                )
            except asyncio.TimeoutError:
                proc.kill()
                return None

            if proc.returncode != 0:
                return None
            return _extract_json_from_cli_output(stdout_b.decode("utf-8", errors="ignore"))
        except FileNotFoundError:
            return None
        finally:
            schema_path.unlink(missing_ok=True)

    async def learn_site_recipe(
        self, url: str, html: str, *, model: str | None = None
    ) -> dict[str, Any] | None:
        cleaned = clean_html_for_ai(html, max_chars=22000)
        prompt = (
            "You are a web DOM structure analyzer. Analyze the HTML of this story/chapter page "
            "and return ONLY valid CSS selectors and URLs matching the JSON schema so a Python BeautifulSoup "
            "scraper can extract ALL chapters from Chapter 1 to the end.\n"
            f"Current URL: {url}\n"
            "Rules:\n"
            "- content_container_selector: the main CSS selector holding the chapter story paragraphs and story images.\n"
            "- remove_selectors: CSS selectors inside content_container to remove (ads, share buttons, related posts, comments, nav).\n"
            "- first_chapter_url: absolute URL to Chapter 1 if detectable (especially if Current URL is Chapter 2+).\n"
            "- chapter_link_selector: CSS selector for links in the chapter list/TOC if present.\n"
            "- next_chapter_selector / prev_chapter_selector: CSS selector for Next/Prev chapter <a> link.\n"
            "- url_pattern: template like 'https://host/slug/chapter-{n}' if URLs follow a sequential number pattern.\n\n"
            f"HTML:\n{cleaned}"
        )
        return await self._run_structured_prompt(prompt, SITE_RECIPE_SCHEMA, model=model)

    async def extract_chapter_fallback(
        self, url: str, html: str, *, model: str | None = None
    ) -> dict[str, Any] | None:
        cleaned = clean_html_for_ai(html, max_chars=22000)
        prompt = (
            "Extract the clean story chapter title, ordered story paragraphs (excluding ads, menus, "
            "comments, and navigation), story content image URLs, and the Next chapter absolute URL if present.\n"
            f"URL: {url}\n\nHTML:\n{cleaned}"
        )
        return await self._run_structured_prompt(prompt, CHAPTER_EXTRACT_SCHEMA, model=model)

    async def translate_batch_to_english(
        self, texts: list[str], *, model: str | None = None
    ) -> list[str] | None:
        payload = json.dumps(texts, ensure_ascii=False)
        prompt = (
            "Translate every item in the following JSON array into natural, fluent English storytelling prose. "
            "Return a JSON object with 'translations' array having the EXACT same length and order as the input array.\n\n"
            f"Input JSON array:\n{payload}"
        )
        res = await self._run_structured_prompt(
            prompt, TRANSLATE_BATCH_SCHEMA, model=model, timeout_seconds=90
        )
        if res and isinstance(res.get("translations"), list):
            return [str(x) for x in res["translations"]]
        return None


def get_agy_helper() -> AgyCliHelper:
    return AgyCliHelper()
