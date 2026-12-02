import re
from typing import Any
import httpx

VIETNAMESE_UNIQUE_RE = re.compile(
    r"[ăđơưĂĐƠƯảạằắẳẵặầấẩẫậẻẽẹềếểễệỉĩịỏọồốổỗộờớởỡợủũụừứửữựỳỷỹỵ"
    r"ẢẠẰẮẲẴẶẦẤẨẪẬẺẼẸỀẾỂỄỆỈĨỊỎỌỒỐỔỖỘỜỚỞỠỢỦŨỤỪỨỬỮỰỲỶỸỴ]"
)
CJK_RE = re.compile(r"[\u4e00-\u9fff\u3040-\u30ff\uac00-\ud7af]")
CYRILLIC_RE = re.compile(r"[\u0400-\u04ff]")
ARABIC_RE = re.compile(r"[\u0600-\u06ff]")
THAI_RE = re.compile(r"[\u0e00-\u0e7f]")
ROMANCE_DIACRITICS_RE = re.compile(r"[áéíóúüñ¿¡çãõêîôûàèìòùäöüß]", re.IGNORECASE)

ENGLISH_STOPWORDS = {
    "the", "and", "that", "have", "for", "not", "with", "you", "this", "but",
    "his", "from", "they", "she", "her", "was", "were", "are", "had", "my",
    "into", "when", "what", "about", "there", "their", "would", "could", "been",
    "before", "after", "said", "chapter", "into", "over", "just", "like", "then",
}

SPANISH_STOPWORDS = {
    "que", "los", "las", "para", "como", "pero", "por", "una", "con", "del",
    "cuando", "había", "estaba", "entonces", "capítulo", "ella", "porque",
}

PORTUGUESE_STOPWORDS = {
    "não", "uma", "com", "para", "como", "mas", "por", "dos", "das", "seu",
    "sua", "ele", "ela", "estava", "quando", "capítulo", "tinha", "disse",
    "pelo", "pela", "sem", "mais", "também", "você", "então", "ainda",
}


def detect_language(text: str) -> str:
    sample = (text or "").strip()
    if len(sample) < 12:
        return "en"

    length = len(sample)
    if len(VIETNAMESE_UNIQUE_RE.findall(sample)) >= max(2, int(length * 0.01)):
        return "vi"
    if len(CJK_RE.findall(sample)) >= max(4, int(length * 0.05)):
        return "zh"
    if len(CYRILLIC_RE.findall(sample)) >= max(4, int(length * 0.05)):
        return "ru"
    if len(ARABIC_RE.findall(sample)) >= max(4, int(length * 0.05)):
        return "ar"
    if len(THAI_RE.findall(sample)) >= max(4, int(length * 0.05)):
        return "th"

    words = re.findall(r"[a-zA-Záéíóúüñçãõêîôûàèìòùäöüß]+", sample.lower())
    if not words:
        return "en"

    en_hits = sum(1 for w in words if w in ENGLISH_STOPWORDS)
    es_hits = sum(1 for w in words if w in SPANISH_STOPWORDS)
    pt_hits = sum(1 for w in words if w in PORTUGUESE_STOPWORDS)
    diacritic_hits = len(ROMANCE_DIACRITICS_RE.findall(sample))

    if pt_hits > en_hits and pt_hits >= es_hits and (pt_hits >= 3 or diacritic_hits >= 3):
        return "pt"
    if es_hits > en_hits and (es_hits >= 3 or diacritic_hits >= 3):
        return "es"
    if diacritic_hits >= max(5, int(length * 0.025)) and en_hits / max(1, len(words)) < 0.06:
        return "other"
    if en_hits / max(1, len(words)) >= 0.05:
        return "en"

    # Fallback: mostly ASCII words -> assume English
    ascii_ratio = sum(1 for ch in sample if ord(ch) < 128) / max(1, length)
    return "en" if ascii_ratio >= 0.94 else "other"


async def _google_translate_fallback(text: str, target_lang: str = "en") -> str:
    cleaned = text.strip()
    if not cleaned:
        return text
    try:
        async with httpx.AsyncClient(timeout=15.0) as client:
            resp = await client.get(
                "https://translate.googleapis.com/translate_a/single",
                params={"client": "gtx", "sl": "auto", "tl": target_lang, "dt": "t", "q": cleaned},
            )
            if resp.status_code != 200:
                return text
            payload = resp.json()
            if isinstance(payload, list) and payload and isinstance(payload[0], list):
                translated = "".join(
                    str(seg[0]) for seg in payload[0] if isinstance(seg, list) and seg and seg[0]
                )
                return translated.strip() or text
    except Exception:
        pass
    return text


async def translate_batch_to_english(
    texts: list[str],
    *,
    agy_helper: Any | None = None,
    use_ai: bool = True,
    model: str | None = None,
) -> list[str]:
    if not texts:
        return []

    if use_ai and agy_helper is not None:
        ai_translated = await agy_helper.translate_batch_to_english(texts, model=model)
        if ai_translated and len(ai_translated) == len(texts):
            return ai_translated

    # Best-effort fallback preserving paragraph order
    out: list[str] = []
    for t in texts:
        out.append(await _google_translate_fallback(t, target_lang="en"))
    return out
