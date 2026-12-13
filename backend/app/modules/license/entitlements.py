import json
from typing import Any, Literal

TierName = Literal["trial", "basic", "pro", "studio"]

VALID_TIERS: tuple[str, ...] = ("trial", "basic", "pro", "studio")

TIER_RANK: dict[str, int] = {
    "trial": 1,
    "basic": 2,
    "pro": 3,
    "studio": 4,
}

TIER_LABELS: dict[str, str] = {
    "trial": "Trial",
    "basic": "Basic",
    "pro": "Pro",
    "studio": "Studio",
}

ENTITLEMENT_SORTED_KEYS: tuple[str, ...] = (
    "allow_ai_subtitles",
    "allow_enhance_hd_fast",
    "allow_full_features",
    "auto_reels_daily_limit",
    "auto_reels_max_presets_per_job",
    "auto_reels_max_urls_per_job",
    "max_concurrency",
    "offline_grace_hours",
    "stories_daily_limit",
)

TIER_DEFAULT_ENTITLEMENTS: dict[str, dict[str, Any]] = {
    "trial": {
        "auto_reels_daily_limit": 5,
        "auto_reels_max_urls_per_job": 3,
        "auto_reels_max_presets_per_job": 1,
        "max_concurrency": 1,
        "allow_enhance_hd_fast": True,
        "allow_ai_subtitles": False,
        "allow_full_features": False,
        "stories_daily_limit": 5,
        "offline_grace_hours": 0,
    },
    "basic": {
        "auto_reels_daily_limit": 50,
        "auto_reels_max_urls_per_job": 8,
        "auto_reels_max_presets_per_job": 2,
        "max_concurrency": 2,
        "allow_enhance_hd_fast": True,
        "allow_ai_subtitles": True,
        "allow_full_features": False,
        "stories_daily_limit": 50,
        "offline_grace_hours": 24,
    },
    "pro": {
        "auto_reels_daily_limit": 150,
        "auto_reels_max_urls_per_job": 20,
        "auto_reels_max_presets_per_job": 5,
        "max_concurrency": 5,
        "allow_enhance_hd_fast": True,
        "allow_ai_subtitles": True,
        "allow_full_features": False,
        "stories_daily_limit": 150,
        "offline_grace_hours": 48,
    },
    "studio": {
        "auto_reels_daily_limit": -1,
        "auto_reels_max_urls_per_job": -1,
        "auto_reels_max_presets_per_job": -1,
        "max_concurrency": 8,
        "allow_enhance_hd_fast": True,
        "allow_ai_subtitles": True,
        "allow_full_features": True,
        "stories_daily_limit": -1,
        "offline_grace_hours": 72,
    },
}


def _to_bool(val: Any, default: bool = False) -> bool:
    if isinstance(val, bool):
        return val
    if val is None:
        return default
    if isinstance(val, (int, float)):
        return val != 0
    s = str(val).strip().lower()
    if s in {"true", "1", "yes"}:
        return True
    if s in {"false", "0", "no"}:
        return False
    return default


def _to_int_with_unlimited(val: Any, fallback: int, min_positive: int = 0) -> int:
    if val is None or val == "":
        return fallback
    try:
        n = int(float(val))
    except (TypeError, ValueError):
        return fallback
    if n < 0:
        return -1
    return max(min_positive, n)


def normalize_tier(raw_tier: Any = None, plan_code: Any = None) -> str:
    t = str(raw_tier or "").strip().lower()
    if t in VALID_TIERS:
        return t
    code = str(plan_code or "").strip().lower()
    if code.startswith("trial"):
        return "trial"
    if code.startswith("pro"):
        return "pro"
    if code.startswith("studio"):
        return "studio"
    return "basic"


def migrate_legacy_plan_code(
    plan_code: str | None,
    plan_name: str | None = None,
) -> tuple[str | None, str | None, str | None]:
    """Map legacy plan_30d records seamlessly to basic_30d (basic tier)."""
    code = str(plan_code or "").strip()
    name = str(plan_name or "").strip()
    if code.lower() == "plan_30d":
        new_name = "Basic · 1 Tháng" if (not name or name == "Gói 30 ngày") else name
        return "basic_30d", new_name, "basic"
    if not code:
        return None, (name or None), None
    return code, (name or None), normalize_tier(None, code)


def resolve_entitlements_dict(
    tier: str | None,
    raw_entitlements: Any = None,
) -> dict[str, Any]:
    norm_tier = normalize_tier(tier)
    base = TIER_DEFAULT_ENTITLEMENTS.get(norm_tier, TIER_DEFAULT_ENTITLEMENTS["basic"])

    parsed: dict[str, Any] = {}
    if isinstance(raw_entitlements, str):
        s = raw_entitlements.strip()
        if s:
            try:
                loaded = json.loads(s)
                if isinstance(loaded, dict):
                    parsed = loaded
            except ValueError:
                parsed = {}
    elif isinstance(raw_entitlements, dict):
        parsed = raw_entitlements

    raw_conc = parsed.get("max_concurrency", base["max_concurrency"])
    try:
        conc_int = int(float(raw_conc))
    except (TypeError, ValueError):
        conc_int = int(base["max_concurrency"])

    raw_grace = parsed.get("offline_grace_hours", base["offline_grace_hours"])
    try:
        grace_int = int(float(raw_grace))
    except (TypeError, ValueError):
        grace_int = int(base["offline_grace_hours"])

    normalized = {
        "allow_ai_subtitles": _to_bool(
            parsed.get("allow_ai_subtitles", base["allow_ai_subtitles"]),
            bool(base["allow_ai_subtitles"]),
        ),
        "allow_enhance_hd_fast": _to_bool(
            parsed.get("allow_enhance_hd_fast", base["allow_enhance_hd_fast"]),
            bool(base["allow_enhance_hd_fast"]),
        ),
        # Strict rule: Full mode is ONLY available on Studio tier; lower tiers stay locked to Lite.
        "allow_full_features": (
            _to_bool(
                parsed.get("allow_full_features", base["allow_full_features"]),
                bool(base["allow_full_features"]),
            )
            if norm_tier == "studio"
            else False
        ),
        "auto_reels_daily_limit": _to_int_with_unlimited(
            parsed.get("auto_reels_daily_limit"),
            int(base["auto_reels_daily_limit"]),
            min_positive=0,
        ),
        "auto_reels_max_presets_per_job": _to_int_with_unlimited(
            parsed.get("auto_reels_max_presets_per_job"),
            int(base["auto_reels_max_presets_per_job"]),
            min_positive=1,
        ),
        "auto_reels_max_urls_per_job": _to_int_with_unlimited(
            parsed.get("auto_reels_max_urls_per_job"),
            int(base["auto_reels_max_urls_per_job"]),
            min_positive=1,
        ),
        "max_concurrency": max(1, min(8, conc_int)),
        "offline_grace_hours": max(0, grace_int),
        "stories_daily_limit": _to_int_with_unlimited(
            parsed.get("stories_daily_limit"),
            int(base["stories_daily_limit"]),
            min_positive=0,
        ),
    }
    return {k: normalized[k] for k in ENTITLEMENT_SORTED_KEYS}


def canonicalize_entitlements_json(tier: str | None, raw_entitlements: Any = None) -> str:
    resolved = resolve_entitlements_dict(tier, raw_entitlements)
    return json.dumps(resolved, separators=(",", ":"), sort_keys=True)
