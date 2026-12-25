"""
backend/llm_router.py

Intelligent, capability-aware LLM router and model registry.
Persists model metadata, cooldowns, and operational health in Redis with 24-hour cache retention
so server restarts retain rate-limit and quota state across Google Gemini and Groq.
"""

import os
import json
import logging
import time
import threading
import contextvars
from datetime import datetime, timezone
import requests
from dataclasses import dataclass, field
from enum import Enum
from typing import Callable, Dict, List, Optional, Any

logger = logging.getLogger("lecturescribe.llm_router")

_last_call_meta_var: contextvars.ContextVar[Optional[Dict[str, Any]]] = contextvars.ContextVar(
    "ls_llm_router_last_call_meta",
    default=None,
)
try:
    from dotenv import load_dotenv
    load_dotenv()
except ImportError:
    pass

REDIS_MODELS_METADATA_KEY = "ls:llm_router:models_metadata"
REDIS_MODELS_CACHE_TTL = 86400  # 24 hours retention
DEFAULT_CONNECT_TIMEOUT_SEC = 5.0


def _supports_gemini_thinking_budget(model_name: str) -> bool:
    """Return True for Gemini reasoning models that accept thinkingConfig.thinkingBudget."""
    low = (model_name or "").strip().lower()
    if not low or "flash-lite" in low:
        return False
    return low.startswith(("gemini-4-", "gemini-3.", "gemini-3-", "gemini-2.5-", "gemini-helium"))


def _resolve_attempt_timeout(per_attempt: float, remaining: float, *, use_tuple: bool) -> Any:
    """Bound per-attempt timeout by remaining global deadline and split connect/read when using requests."""
    read_sec = max(2.0, min(float(per_attempt), float(remaining)))
    if use_tuple:
        connect_sec = min(DEFAULT_CONNECT_TIMEOUT_SEC, read_sec)
        return (connect_sec, read_sec)
    return read_sec


class TaskType(str, Enum):
    COMPREHENSIVE_SUMMARY = "comprehensive_summary"  # 8k - 20k tokens: requires massive context & high TPM
    SUBMISSION = "submission"                        # 1k - 4k tokens: clean prose, student voice, pseudo-math
    SUMMARY_SECTIONS = "summary_sections"            # 2k - 5k tokens: structured JSON breakdown
    QUIZ = "quiz"                                    # 2k - 4k tokens: multiple choice JSON
    CORRECTION = "correction"                        # multimodal audio + transcript text proofreading
    ASSIGNMENT = "assignment"                        # code + markdown generation with RAG context
    TOPIC_TAGS = "topic_tags"                        # < 2k tokens: ultra-fast SLM generation of 2-4 concept tags
    QUICK_SOLVE = "quick_solve"                      # < 500 tokens: ultra-fast multimodal vision exam & MCQ solving


@dataclass
class ModelSpec:
    name: str
    provider: str  # "gemini" | "groq"
    context_window: int
    tpm_limit: int
    rpm_limit: int = 60
    supports_multimodal: bool = False
    supports_json: bool = True
    priority: int = 1
    display_name: str = ""
    cooldown_until: float = 0.0
    consecutive_errors: int = 0
    last_error: str = ""
    last_status: int = 200

    def is_available(self, required_tokens: int = 0) -> bool:
        """Check if model is off cooldown and can physically fit required tokens."""
        now = time.time()
        if self.cooldown_until > now:
            return False
        if required_tokens > 0:
            if required_tokens > self.context_window:
                return False
            # For TPM-constrained on-demand tiers (e.g. Groq 8k TPM), prompt must fit well below TPM
            if self.tpm_limit < 50000 and required_tokens > (self.tpm_limit - 1000):
                return False
        return True


class LLMRouter:
    """Capability-aware router backed by Redis with 24-hour retention across server restarts."""

    GEMINI_EXCLUDED_SUBSTRINGS = (
        "embedding",
        "aqa",
        "imagen",
        "tts",
        "image",
        "nano-banana",
        "lyria",
        "transcribe",
        "robotics",
        "computer-use",
        "deep-research",
        "antigravity",
        "customtools",
    )
    GROQ_EXCLUDED_SUBSTRINGS = (
        "whisper",
        "embedding",
        "tts",
        "orpheus",
        "prompt-guard",
        "safeguard",
    )
    ASSIGNMENT_RECOMMENDED_MODELS = (
        "gemini-4-hydrogen",
        "gemini-4-carbon",
        "gemini-4-neon",
        "gemini-pro-latest",
        "gemini-3.8-flash",
        "gemini-flash-latest",
    )
    TELEMETRY_TTL_SEC = 300.0
    TELEMETRY_MIN_CALLS_FOR_DEMOTION = 3
    TELEMETRY_DEMOTION_SUCCESS_RATE = 0.45
    QUIZ_TELEMETRY_TTL_SEC = 300.0
    QUIZ_MIN_CALLS_FOR_DEMOTION = 5
    QUIZ_DEMOTION_SUCCESS_RATE = 0.40
    QUIZ_CONVENTION_ORDER = (
        "gemini-flash-lite-latest",
        "openai/gpt-oss-120b",
        "gemini-3.5-flash-lite",
        "gemini-3.1-flash-lite-preview",
    )

    def __init__(self):
        self._lock = threading.Lock()
        self._last_redis_sync = 0.0
        self._quiz_telemetry_cache: Dict[str, Dict[str, Any]] = {}
        self._quiz_telemetry_loaded_at: float = 0.0
        self._general_telemetry_cache: Dict[str, Dict[str, Any]] = {}
        self._general_telemetry_loaded_at: float = 0.0
        self._http_session = requests.Session()
        self._models: Dict[str, ModelSpec] = {
            # --- Google Gemini Active Models (1M Context, Massive Throughput) ---
            "gemini-3.8-flash": ModelSpec(
                name="gemini-3.8-flash",
                provider="gemini",
                context_window=1048576,
                tpm_limit=1000000,
                supports_multimodal=True,
                supports_json=True,
                priority=1,
                display_name="Gemini 3.8 Flash",
            ),
            "gemini-4-hydrogen": ModelSpec(
                name="gemini-4-hydrogen",
                provider="gemini",
                context_window=1048576,
                tpm_limit=1000000,
                supports_multimodal=True,
                supports_json=True,
                priority=1,
                display_name="Gemini 4 Hydrogen",
            ),
            "gemini-4-carbon": ModelSpec(
                name="gemini-4-carbon",
                provider="gemini",
                context_window=1048576,
                tpm_limit=1000000,
                supports_multimodal=True,
                supports_json=True,
                priority=1,
                display_name="Gemini 4 Carbon",
            ),
            "gemini-4-argon": ModelSpec(
                name="gemini-4-argon",
                provider="gemini",
                context_window=1048576,
                tpm_limit=1000000,
                supports_multimodal=True,
                supports_json=True,
                priority=1,
                display_name="Gemini 4 Argon",
            ),
            "gemini-4-neon": ModelSpec(
                name="gemini-4-neon",
                provider="gemini",
                context_window=1048576,
                tpm_limit=1000000,
                supports_multimodal=True,
                supports_json=True,
                priority=1,
                display_name="Gemini 4 Neon",
            ),
            "gemini-flash-lite-latest": ModelSpec(
                name="gemini-flash-lite-latest",
                provider="gemini",
                context_window=1048576,
                tpm_limit=1000000,
                supports_multimodal=True,
                supports_json=True,
                priority=2,
                display_name="Gemini Flash-Lite Latest",
            ),
            "gemini-3.5-flash-lite": ModelSpec(
                name="gemini-3.5-flash-lite",
                provider="gemini",
                context_window=1048576,
                tpm_limit=1000000,
                supports_multimodal=True,
                supports_json=True,
                priority=2,
                display_name="Gemini 3.5 Flash Lite",
            ),
            "gemini-3.1-flash-lite-preview": ModelSpec(
                name="gemini-3.1-flash-lite-preview",
                provider="gemini",
                context_window=1048576,
                tpm_limit=1000000,
                supports_multimodal=True,
                supports_json=True,
                priority=3,
                display_name="Gemini 3.1 Flash Lite Preview",
            ),
            "gemini-flash-latest": ModelSpec(
                name="gemini-flash-latest",
                provider="gemini",
                context_window=1048576,
                tpm_limit=1000000,
                supports_multimodal=True,
                supports_json=True,
                priority=3,
                display_name="Gemini Flash Latest",
            ),
            "gemma-4-31b-it": ModelSpec(
                name="gemma-4-31b-it",
                provider="gemini",
                context_window=262144,
                tpm_limit=1000000,
                supports_multimodal=False,
                supports_json=True,
                priority=6,
                display_name="Gemma 4 31B IT",
            ),
            "gemma-4-26b-a4b-it": ModelSpec(
                name="gemma-4-26b-a4b-it",
                provider="gemini",
                context_window=262144,
                tpm_limit=1000000,
                supports_multimodal=False,
                supports_json=True,
                priority=6,
                display_name="Gemma 4 26B A4B IT",
            ),

            # --- Groq Models (Ultra-fast SLM/LLM inference, 8k TPM On-Demand Tier) ---
            "openai/gpt-oss-120b": ModelSpec(
                name="openai/gpt-oss-120b",
                provider="groq",
                context_window=131072,
                tpm_limit=int(os.getenv("GROQ_TPM_LIMIT", "8000")),
                supports_multimodal=False,
                supports_json=True,
                priority=1,
                display_name="Groq GPT-OSS 120B",
            ),
            "qwen/qwen3.8-27b": ModelSpec(
                name="qwen/qwen3.8-27b",
                provider="groq",
                context_window=131072,
                tpm_limit=int(os.getenv("GROQ_ITPM_LIMIT_QWEN", "7000")),
                supports_multimodal=False,
                supports_json=True,
                priority=2,
                display_name="Groq Qwen 3.8 27B",
            ),
            "openai/gpt-oss-20b": ModelSpec(
                name="openai/gpt-oss-20b",
                provider="groq",
                context_window=131072,
                tpm_limit=int(os.getenv("GROQ_TPM_LIMIT", "8000")),
                supports_multimodal=False,
                supports_json=True,
                priority=3,
                display_name="Groq GPT-OSS 20B",
            ),
        }
        # Hydrate dynamic state from Redis on startup
        self._load_from_redis()

    @classmethod
    def _is_supported_gemini_model(cls, model_name: str, methods: List[str]) -> bool:
        """Return True when a Gemini API entry is a usable text/multimodal chat model."""
        if "generateContent" not in methods:
            return False
        low = model_name.lower()
        return not any(tok in low for tok in cls.GEMINI_EXCLUDED_SUBSTRINGS)

    @classmethod
    def _is_supported_groq_model(cls, model_id: str, active: bool, ctx: int) -> bool:
        """Return True when a Groq API entry is an active text-generation LLM."""
        if not active or ctx < 2048:
            return False
        low = model_id.lower()
        return not any(tok in low for tok in cls.GROQ_EXCLUDED_SUBSTRINGS)

    @staticmethod
    def _gemini_priority(model_name: str) -> int:
        low = model_name.lower()
        if "3.8-flash" in low or low.startswith("gemini-4-"):
            return 1
        if "flash-lite" in low:
            return 2
        if "gemini-3." in low or "gemini-3-" in low or "flash-latest" in low:
            return 3
        if "pro" in low:
            return 4
        if "gemini-2.5" in low or "omni" in low:
            return 5
        if low.startswith("gemma-"):
            return 6
        return 7

    @staticmethod
    def _groq_priority(model_id: str) -> int:
        low = model_id.lower()
        if "120b" in low:
            return 1
        if "27b" in low or "70b" in low:
            return 2
        if "20b" in low:
            return 3
        return 4

    @staticmethod
    def _format_display_name(spec: ModelSpec, is_recommended: bool = False) -> str:
        """Build a clean human-readable model label for UI selectors."""
        name = spec.name
        if spec.display_name:
            base = spec.display_name
        elif spec.provider == "groq":
            known_groq = {
                "openai/gpt-oss-120b": "Groq GPT-OSS 120B",
                "qwen/qwen3.8-27b": "Groq Qwen 3.8 27B",
                "openai/gpt-oss-20b": "Groq GPT-OSS 20B",
                "allam-2-7b": "Groq Allam 2 7B",
            }
            base = known_groq.get(name) or f"Groq {name.split('/')[-1].replace('-', ' ').title()}"
        else:
            known_gemini = {
                "gemini-3.8-flash": "Gemini 3.8 Flash",
                "gemini-flash-lite-latest": "Gemini Flash-Lite Latest",
                "gemini-3.5-flash-lite": "Gemini 3.5 Flash Lite",
            }
            base = known_gemini.get(name) or name.replace("-", " ").title()

        if is_recommended and "(Recommended)" not in base:
            return f"{base} (Recommended)"
        return base

    @classmethod
    def _assignment_preference_chain(cls) -> List[str]:
        """Ordered model preference chain for assignment synthesis, honoring ASSIGNMENT_RECOMMENDED_MODEL."""
        override = os.getenv("ASSIGNMENT_RECOMMENDED_MODEL", "").strip()
        chain: List[str] = []
        if override:
            chain.append(override)
        for m in cls.ASSIGNMENT_RECOMMENDED_MODELS:
            if m not in chain:
                chain.append(m)
        return chain

    def get_recommended_assignment_model(self) -> str:
        """Return the highest-priority active, non-cooled-down model for Assignment Studio."""
        now = time.time()
        gemini_key = bool(os.getenv("GEMINI_API_KEY", "").strip())
        groq_key = bool(os.getenv("GROQ_API_KEY", "").strip())
        chain = self._assignment_preference_chain()

        with self._lock:
            available: Dict[str, ModelSpec] = {}
            for spec in self._models.values():
                if (gemini_key or groq_key):
                    if spec.provider == "gemini" and not gemini_key:
                        continue
                    if spec.provider == "groq" and not groq_key:
                        continue
                if spec.provider == "gemini" and not self._is_supported_gemini_model(spec.name, ["generateContent"]):
                    continue
                if spec.provider == "groq" and not self._is_supported_groq_model(spec.name, True, spec.context_window):
                    continue
                if spec.cooldown_until > now:
                    continue
                available[spec.name] = spec

            for candidate_name in chain:
                if candidate_name in available:
                    return candidate_name

            if available:
                best = min(
                    available.values(),
                    key=lambda s: (0 if s.provider == "gemini" else 10, s.priority, s.name),
                )
                return best.name

        return chain[0] if chain else "gemini-4-hydrogen"

    def _get_redis_client(self):
        """Safely retrieve Redis client from redis_service if available."""
        try:
            from backend.redis_service import redis_cache
            if redis_cache and redis_cache.enabled and redis_cache.client:
                return redis_cache.client
        except Exception:
            pass
        return None

    def _load_from_redis(self):
        """Restore model metadata, error history, and cooldowns from Redis."""
        client = self._get_redis_client()
        if not client:
            return

        try:
            raw = client.get(REDIS_MODELS_METADATA_KEY)
            if not raw:
                # Seed initial baseline into Redis with 24h retention
                self._save_to_redis()
                return

            data = json.loads(raw)
            if isinstance(data, dict):
                with self._lock:
                    for name, saved in data.items():
                        if not isinstance(saved, dict):
                            continue
                        spec = self._models.get(name)
                        if spec:
                            spec.cooldown_until = float(saved.get("cooldown_until", 0.0))
                            spec.consecutive_errors = int(saved.get("consecutive_errors", 0))
                            spec.last_error = str(saved.get("last_error", ""))
                            spec.last_status = int(saved.get("last_status", 200))
                            if saved.get("display_name"):
                                spec.display_name = str(saved["display_name"])
                            if saved.get("context_window"):
                                spec.context_window = int(saved["context_window"])
                            if saved.get("priority") is not None:
                                spec.priority = int(saved["priority"])
                        else:
                            # Dynamically restore discovered models saved in Redis
                            provider = saved.get("provider", "gemini")
                            ctx = int(saved.get("context_window", 1048576))
                            if provider == "gemini" and not self._is_supported_gemini_model(name, ["generateContent"]):
                                continue
                            if provider == "groq" and not self._is_supported_groq_model(name, True, ctx):
                                continue
                            default_prio = self._gemini_priority(name) if provider == "gemini" else self._groq_priority(name)
                            saved_prio = saved.get("priority")
                            prio = int(saved_prio) if saved_prio is not None else default_prio
                            self._models[name] = ModelSpec(
                                name=name,
                                provider=provider,
                                context_window=ctx,
                                tpm_limit=int(saved.get("tpm_limit", 1000000)),
                                supports_multimodal=bool(saved.get("supports_multimodal", provider == "gemini" and not name.startswith("gemma-"))),
                                supports_json=bool(saved.get("supports_json", True)),
                                priority=prio,
                                display_name=str(saved.get("display_name", "")),
                                cooldown_until=float(saved.get("cooldown_until", 0.0)),
                                consecutive_errors=int(saved.get("consecutive_errors", 0)),
                                last_error=str(saved.get("last_error", "")),
                                last_status=int(saved.get("last_status", 200))
                            )
                self._last_redis_sync = time.time()
                print(f"⚡ [LLMRouter] Restored {len(data)} models and cooldowns from Redis (TTL: 24h).")
        except Exception as e:
            print(f"⚠️ [LLMRouter] Could not load model metadata from Redis ({e}). Using in-memory defaults.")

    def sync_available_models_to_redis(self) -> List[Dict[str, Any]]:
        """
        Probe provider endpoints (Gemini & Groq), register live available models,
        prune deprecated or non-chat models, and persist metadata to Redis.
        """
        gemini_key = os.getenv("GEMINI_API_KEY", "").strip()
        groq_key = os.getenv("GROQ_API_KEY", "").strip()

        # 1. Probe Google Gemini Models
        if gemini_key and requests:
            try:
                r = requests.get(
                    f"https://generativelanguage.googleapis.com/v1beta/models?key={gemini_key}",
                    timeout=20
                )
                if r.status_code == 200:
                    g_models = r.json().get("models", [])
                    discovered_gemini: set = set()
                    with self._lock:
                        for gm in g_models:
                            m_name = gm.get("name", "").replace("models/", "").strip()
                            methods = gm.get("supportedGenerationMethods", [])
                            if not m_name or not self._is_supported_gemini_model(m_name, methods):
                                continue
                            discovered_gemini.add(m_name)
                            ctx = int(gm.get("inputTokenLimit", 1048576))
                            disp = str(gm.get("displayName", "")).strip()
                            prio = self._gemini_priority(m_name)
                            multimodal = not m_name.lower().startswith("gemma-")
                            if m_name in self._models:
                                self._models[m_name].context_window = ctx
                                self._models[m_name].priority = prio
                                self._models[m_name].supports_multimodal = multimodal
                                if disp:
                                    self._models[m_name].display_name = disp
                            else:
                                self._models[m_name] = ModelSpec(
                                    name=m_name,
                                    provider="gemini",
                                    context_window=ctx,
                                    tpm_limit=1000000,
                                    supports_multimodal=multimodal,
                                    supports_json=True,
                                    priority=prio,
                                    display_name=disp,
                                )
                        if discovered_gemini:
                            stale = [
                                k for k, v in self._models.items()
                                if v.provider == "gemini" and k not in discovered_gemini
                            ]
                            for k in stale:
                                del self._models[k]
                    print(f"✅ [LLMRouter] Synced {len(discovered_gemini)} active Gemini models from Google API.")
                else:
                    print(f"⚠️ [LLMRouter] Gemini models API returned HTTP {r.status_code}. Keeping cached models.")
            except Exception as e:
                print(f"⚠️ [LLMRouter] Could not probe Gemini models API ({e}). Keeping cached models.")

        # 2. Probe Groq Models
        if groq_key and requests:
            try:
                r = requests.get(
                    "https://api.groq.com/openai/v1/models",
                    headers={"Authorization": f"Bearer {groq_key}"},
                    timeout=20
                )
                if r.status_code == 200:
                    q_models = r.json().get("data", [])
                    discovered_groq: set = set()
                    with self._lock:
                        for qm in q_models:
                            qid = qm.get("id", "").strip()
                            active = bool(qm.get("active", True))
                            ctx = int(qm.get("context_window", 131072))
                            if not qid or not self._is_supported_groq_model(qid, active, ctx):
                                continue
                            discovered_groq.add(qid)
                            prio = self._groq_priority(qid)
                            if qid in self._models:
                                self._models[qid].context_window = ctx
                                self._models[qid].priority = prio
                            else:
                                self._models[qid] = ModelSpec(
                                    name=qid,
                                    provider="groq",
                                    context_window=ctx,
                                    tpm_limit=int(os.getenv("GROQ_TPM_LIMIT", "8000")),
                                    supports_multimodal=False,
                                    supports_json=True,
                                    priority=prio,
                                )
                        if discovered_groq:
                            stale = [
                                k for k, v in self._models.items()
                                if v.provider == "groq" and k not in discovered_groq
                            ]
                            for k in stale:
                                del self._models[k]
                    print(f"✅ [LLMRouter] Synced {len(discovered_groq)} active Groq models from Groq API.")
                else:
                    print(f"⚠️ [LLMRouter] Groq models API returned HTTP {r.status_code}. Keeping cached models.")
            except Exception as e:
                print(f"⚠️ [LLMRouter] Could not probe Groq models API ({e}). Keeping cached models.")

        # 3. Persist to Redis
        self._save_to_redis()
        return self.get_available_models_for_client()

    def get_available_models_for_client(self) -> List[Dict[str, Any]]:
        """
        Return the list of active models directly from Redis/memory formatted for UI selection.
        """
        self._load_from_redis()
        rec_model = self.get_recommended_assignment_model()
        out = []
        now = time.time()
        gemini_key = bool(os.getenv("GEMINI_API_KEY", "").strip())
        groq_key = bool(os.getenv("GROQ_API_KEY", "").strip())

        with self._lock:
            for spec in self._models.values():
                # Filter out models if provider key is absent (unless in test mode where neither key is present)
                if (gemini_key or groq_key):
                    if spec.provider == "gemini" and not gemini_key:
                        continue
                    if spec.provider == "groq" and not groq_key:
                        continue

                # Filter out non-chat models that may exist in stale caches
                if spec.provider == "gemini" and not self._is_supported_gemini_model(spec.name, ["generateContent"]):
                    continue
                if spec.provider == "groq" and not self._is_supported_groq_model(spec.name, True, spec.context_window):
                    continue

                # Filter out models currently on cooldown
                if spec.cooldown_until > now:
                    continue

                provider_display = "Google Gemini" if spec.provider == "gemini" else "Groq"
                is_recommended = (spec.name == rec_model)
                display_name = self._format_display_name(spec, is_recommended=is_recommended)

                out.append({
                    "id": spec.name,
                    "displayName": display_name,
                    "provider": provider_display,
                    "contextWindow": spec.context_window,
                    "isRecommended": is_recommended,
                    "supportsJson": spec.supports_json,
                    "priority": 0 if is_recommended else (spec.priority if spec.provider == "gemini" else 10 + spec.priority)
                })

        out.sort(key=lambda x: (x["priority"], x["displayName"]))
        return out

    def _save_to_redis(self):
        """Persist model metadata and cooldown state to Redis with a 24-hour TTL."""
        client = self._get_redis_client()
        if not client:
            return

        try:
            payload = {}
            for name, m in self._models.items():
                payload[name] = {
                    "name": m.name,
                    "provider": m.provider,
                    "context_window": m.context_window,
                    "tpm_limit": m.tpm_limit,
                    "priority": m.priority,
                    "display_name": m.display_name,
                    "supports_multimodal": m.supports_multimodal,
                    "cooldown_until": m.cooldown_until,
                    "consecutive_errors": m.consecutive_errors,
                    "last_error": m.last_error,
                    "last_status": m.last_status,
                    "last_updated": time.time(),
                }
            client.set(REDIS_MODELS_METADATA_KEY, json.dumps(payload), ex=REDIS_MODELS_CACHE_TTL)
            self._last_redis_sync = time.time()
        except Exception as e:
            print(f"⚠️ [LLMRouter] Could not persist model metadata to Redis ({e}).")

    def record_success(
        self,
        model_name: str,
        *,
        _skip_audit: bool = False,
        audit_meta: Optional[Dict[str, Any]] = None,
    ):
        """Reset consecutive error counts on successful generation and sync to Redis."""
        provider = "unknown"
        with self._lock:
            spec = self._models.get(model_name)
            if spec:
                provider = spec.provider
                spec.consecutive_errors = 0
                spec.last_status = 200
                spec.cooldown_until = 0.0
            self._save_to_redis()

        if not _skip_audit:
            from backend.llm_audit import record_llm_event

            meta = dict(audit_meta or {})
            meta.setdefault("provider", provider)
            meta.setdefault("model_name", model_name)
            meta.setdefault("status", "success")
            meta.setdefault("http_status_code", 200)
            record_llm_event(**meta)

    def record_error(
        self,
        model_name: str,
        status_code: int = 500,
        error_msg: str = "",
        *,
        _skip_audit: bool = False,
        audit_meta: Optional[Dict[str, Any]] = None,
    ) -> float:
        """Mark model with temporary cooldown according to error severity and sync to Redis."""
        cooldown_sec = 0.0
        provider = "unknown"
        with self._lock:
            spec = self._models.get(model_name)
            if spec:
                provider = spec.provider
                spec.consecutive_errors += 1
                spec.last_status = status_code
                spec.last_error = str(error_msg)[:200]
                now = time.time()

                err_low = str(error_msg or "").lower()
                if status_code == 429:
                    is_quota_exhausted = any(
                        tok in err_low for tok in ("exceeded your current quota", "billing", "daily limit", "quota exceeded")
                    )
                    if is_quota_exhausted:
                        cooldown_sec = 3600.0
                        spec.cooldown_until = now + cooldown_sec
                        logger.warning(
                            "[LLMRouter] state=quota_429_cooldown model=%s cooldown_sec=%s consecutive_errors=%s",
                            model_name,
                            int(cooldown_sec),
                            spec.consecutive_errors,
                        )
                    else:
                        cooldown_sec = 60.0 * min(spec.consecutive_errors, 5)
                        spec.cooldown_until = now + cooldown_sec
                        logger.warning(
                            "[LLMRouter] state=burst_429_cooldown model=%s cooldown_sec=%s consecutive_errors=%s",
                            model_name,
                            int(cooldown_sec),
                            spec.consecutive_errors,
                        )
                elif status_code == 404:
                    cooldown_sec = 86400.0 if "no longer available" in err_low else 3600.0
                    spec.cooldown_until = now + cooldown_sec
                    logger.warning(
                        "[LLMRouter] state=deprecated_404_cooldown model=%s cooldown_sec=%s",
                        model_name,
                        int(cooldown_sec),
                    )
                elif status_code == 0 or "timed out" in err_low or "timeout" in err_low:
                    cooldown_sec = min(1800.0, 60.0 * (3 ** min(spec.consecutive_errors - 1, 3)))
                    spec.cooldown_until = now + cooldown_sec
                    logger.warning(
                        "[LLMRouter] state=timeout_cooldown model=%s cooldown_sec=%s consecutive_errors=%s",
                        model_name,
                        int(cooldown_sec),
                        spec.consecutive_errors,
                    )
                elif status_code in (500, 502, 503, 504):
                    cooldown_sec = 20.0 * min(spec.consecutive_errors, 3)
                    spec.cooldown_until = now + cooldown_sec
                    logger.warning(
                        "[LLMRouter] state=server_err_cooldown model=%s status=%s cooldown_sec=%s",
                        model_name,
                        status_code,
                        int(cooldown_sec),
                    )
                elif status_code == 413:
                    cooldown_sec = 5.0
                    spec.cooldown_until = now + cooldown_sec
                    logger.warning("[LLMRouter] state=payload_413_cooldown model=%s cooldown_sec=5", model_name)
                elif status_code == 400 and spec.consecutive_errors >= 2:
                    cooldown_sec = 120.0 * min(spec.consecutive_errors, 5)
                    spec.cooldown_until = now + cooldown_sec
                    logger.warning(
                        "[LLMRouter] state=repeated_400_cooldown model=%s cooldown_sec=%s consecutive_errors=%s",
                        model_name,
                        int(cooldown_sec),
                        spec.consecutive_errors,
                    )

                self._save_to_redis()

        if not _skip_audit:
            from backend.llm_audit import classify_http_status, record_llm_event

            meta = dict(audit_meta or {})
            err_low = str(error_msg or "").lower()
            default_status = (
                "timeout"
                if ("timed out" in err_low or "timeout" in err_low)
                else classify_http_status(status_code)
            )
            meta.setdefault("provider", provider)
            meta.setdefault("model_name", model_name)
            meta.setdefault("status", default_status)
            meta.setdefault("http_status_code", status_code)
            meta.setdefault("error_message", str(error_msg))
            if cooldown_sec:
                meta.setdefault("cooldown_triggered_sec", cooldown_sec)
            record_llm_event(**meta)

        return cooldown_sec

    def _get_quiz_telemetry_snapshot(self) -> Dict[str, Dict[str, Any]]:
        """Load cached rolling quiz + 7d LLM audit telemetry (5-min TTL, safe DB fallback)."""
        now = time.time()
        with self._lock:
            if now - self._quiz_telemetry_loaded_at < self.QUIZ_TELEMETRY_TTL_SEC:
                return dict(self._quiz_telemetry_cache)
        merged: Dict[str, Dict[str, Any]] = {}
        try:
            from backend.llm_audit import fetch_llm_pulse_dashboard
            quiz_dash = fetch_llm_pulse_dashboard(window="30d", task_type="quiz") or {}
            all_dash = fetch_llm_pulse_dashboard(window="7d") or {}
            for weight, dash in ((0.75, quiz_dash), (0.25, all_dash)):
                for row in dash.get("models") or []:
                    name = str(row.get("model_name") or "").strip()
                    calls = int(row.get("total_calls") or 0)
                    if not name or calls <= 0:
                        continue
                    rate = float(row.get("success_rate") or 0.0) / 100.0
                    avg_ms = float(row["avg_latency_ms"]) if row.get("avg_latency_ms") is not None else None
                    slot = merged.setdefault(name, {"calls": 0, "w_sum": 0.0, "w_rate": 0.0, "w_lat": 0.0, "w_lat_sum": 0.0})
                    slot["calls"] += calls
                    eff_w = weight * min(calls, 50)
                    slot["w_sum"] += eff_w
                    slot["w_rate"] += eff_w * rate
                    if avg_ms is not None and rate > 0.0:
                        slot["w_lat"] += eff_w * avg_ms
                        slot["w_lat_sum"] += eff_w
            snapshot = {
                name: {
                    "calls": s["calls"],
                    "success_rate": (s["w_rate"] / s["w_sum"]) if s["w_sum"] > 0 else 0.0,
                    "avg_latency_ms": (s["w_lat"] / s["w_lat_sum"]) if s["w_lat_sum"] > 0 else None,
                }
                for name, s in merged.items()
            }
            with self._lock:
                self._quiz_telemetry_cache = snapshot
                self._quiz_telemetry_loaded_at = now
            return snapshot
        except Exception as exc:
            logger.warning("[LLMRouter] state=quiz_telemetry_fallback error=%s", exc)
            return {}

    def _load_db_audit_telemetry(self, window_days: int = 7) -> Dict[str, Dict[str, Any]]:
        """Fallback: aggregate rolling model reliability directly from lecturescribe_llm_audit_logs."""
        try:
            from backend.database import db_manager

            conn = db_manager._get_connection()
            if not conn:
                return {}
            try:
                with conn.cursor() as cur:
                    cur.execute(
                        """
                        SELECT model_name,
                               COUNT(*) AS total_calls,
                               SUM(CASE WHEN status = 'success' THEN 1 ELSE 0 END) AS ok_calls,
                               AVG(CASE WHEN status = 'success' THEN latency_ms END) AS avg_ms
                        FROM lecturescribe_llm_audit_logs
                        WHERE created_at >= NOW() - (%s || ' days')::interval
                        GROUP BY model_name
                        """,
                        (int(window_days),),
                    )
                    rows = cur.fetchall()
            finally:
                conn.close()

            snapshot: Dict[str, Dict[str, Any]] = {}
            for row in rows:
                if isinstance(row, dict):
                    model_name = row.get("model_name")
                    total_calls = row.get("total_calls")
                    ok_calls = row.get("ok_calls")
                    avg_ms = row.get("avg_ms")
                else:
                    model_name, total_calls, ok_calls, avg_ms = row
                name = str(model_name or "").strip()
                calls = int(total_calls or 0)
                if not name or calls <= 0:
                    continue
                snapshot[name] = {
                    "calls": calls,
                    "success_rate": float(ok_calls or 0) / float(calls),
                    "avg_latency_ms": float(avg_ms) if avg_ms is not None else None,
                }
            return snapshot
        except Exception as exc:
            logger.debug("[LLMRouter] state=db_telemetry_unavailable error=%s", exc)
            return {}

    def _get_general_telemetry_snapshot(self) -> Dict[str, Dict[str, Any]]:
        """Load cached 7d model reliability from LLM-Pulse first, falling back to Postgres audit logs."""
        now = time.time()
        with self._lock:
            if now - self._general_telemetry_loaded_at < self.TELEMETRY_TTL_SEC:
                return dict(self._general_telemetry_cache)

        snapshot: Dict[str, Dict[str, Any]] = {}
        source = "none"
        try:
            from backend.llm_audit import fetch_llm_pulse_dashboard

            dash = fetch_llm_pulse_dashboard(window="7d") or {}
            for row in dash.get("models") or []:
                name = str(row.get("model_name") or "").strip()
                calls = int(row.get("total_calls") or 0)
                if not name or calls <= 0:
                    continue
                snapshot[name] = {
                    "calls": calls,
                    "success_rate": float(row.get("success_rate") or 0.0) / 100.0,
                    "avg_latency_ms": float(row["avg_latency_ms"]) if row.get("avg_latency_ms") is not None else None,
                }
            if snapshot:
                source = "llm_pulse"
        except Exception as exc:
            logger.warning("[LLMRouter] state=llm_pulse_telemetry_error error=%s", exc)

        if not snapshot:
            snapshot = self._load_db_audit_telemetry(window_days=7)
            if snapshot:
                source = "postgres_audit"

        with self._lock:
            self._general_telemetry_cache = snapshot
            self._general_telemetry_loaded_at = now
        if snapshot:
            logger.info("[LLMRouter] state=telemetry_loaded source=%s models=%s", source, len(snapshot))
        return snapshot

    def _is_model_degraded(self, model_name: str, telemetry: Dict[str, Dict[str, Any]]) -> bool:
        stats = telemetry.get(model_name) or {}
        calls = int(stats.get("calls") or 0)
        rate = float(stats.get("success_rate") or 0.0)
        return calls >= self.TELEMETRY_MIN_CALLS_FOR_DEMOTION and rate < self.TELEMETRY_DEMOTION_SUCCESS_RATE

    def _score_quiz_candidate(
        self,
        spec: ModelSpec,
        est_tokens: int,
        telemetry: Dict[str, Dict[str, Any]],
    ) -> tuple[int, float, int]:
        """Rank a TaskType.QUIZ candidate using saved telemetry + convention priors."""
        stats = telemetry.get(spec.name) or {}
        calls = int(stats.get("calls") or 0)
        obs_rate = float(stats.get("success_rate") or 0.0)
        avg_ms = stats.get("avg_latency_ms")

        degraded = calls >= self.QUIZ_MIN_CALLS_FOR_DEMOTION and obs_rate < self.QUIZ_DEMOTION_SUCCESS_RATE
        tpm_tight = spec.provider == "groq" and est_tokens > int(spec.tpm_limit * 0.70)
        tier = 2 if degraded else (1 if tpm_tight else 0)

        # Bayesian-smoothed reliability so low-sample models blend smoothly with priors
        prior_calls = 4.0
        prior_rate = 0.78 if spec.name in self.QUIZ_CONVENTION_ORDER else 0.65
        smoothed_rate = ((calls * obs_rate) + (prior_calls * prior_rate)) / (calls + prior_calls)

        if avg_ms is not None and not degraded:
            speed_score = max(0.0, 1.0 - min(float(avg_ms), 15000.0) / 15000.0)
        else:
            speed_score = 0.75 if (spec.provider == "groq" or "flash-lite" in spec.name.lower()) else 0.45

        conv_idx = self.QUIZ_CONVENTION_ORDER.index(spec.name) if spec.name in self.QUIZ_CONVENTION_ORDER else len(self.QUIZ_CONVENTION_ORDER)
        conv_fit = max(0.2, 1.0 - (conv_idx * 0.18))
        if not spec.supports_json:
            conv_fit *= 0.5
        composite = (0.55 * smoothed_rate) + (0.30 * speed_score) + (0.15 * conv_fit)
        return (tier, -round(composite, 4), spec.priority)

    def get_quiz_race_pair(self, est_tokens: int = 0, exclude_lite: bool = False) -> List[str]:
        """Return up to 2 top healthy QUIZ models, preferring distinct providers for sharding/hedging."""
        candidates = self.get_candidate_models(TaskType.QUIZ, est_tokens=est_tokens)
        if not candidates:
            return []
        telemetry = self._get_quiz_telemetry_snapshot()
        healthy = [c for c in candidates if self._score_quiz_candidate(c, est_tokens, telemetry)[0] == 0]
        pool = healthy or candidates
        if exclude_lite:
            non_lite = [c for c in pool if "flash-lite" not in c.name.lower()]
            if non_lite:
                pool = non_lite
        primary = pool[0]
        backup = next((c for c in pool[1:] if c.provider != primary.provider), pool[1] if len(pool) > 1 else None)
        return [primary.name, backup.name] if backup else [primary.name]

    def get_candidate_models(
        self,
        task_type: TaskType,
        est_tokens: int = 0,
        multimodal: bool = False,
        preferred_model: Optional[str] = None,
        role: Optional[str] = None,
    ) -> List[ModelSpec]:
        """
        Return ordered list of models best suited for the given task and token load.
        Filters out models on cooldown or with insufficient TPM/context.
        If preferred_model is provided, it is hoisted to the front of candidate list.
        """
        # Periodic resync with Redis if more than 5s have elapsed so recent cooldowns take effect immediately
        if time.time() - self._last_redis_sync > 5.0:
            self._load_from_redis()

        gemini_key = bool(os.getenv("GEMINI_API_KEY", "").strip())
        groq_key = bool(os.getenv("GROQ_API_KEY", "").strip())

        with self._lock:
            candidates: List[ModelSpec] = []
            for spec in self._models.values():
                if spec.provider == "gemini" and not gemini_key:
                    continue
                if spec.provider == "groq" and not groq_key:
                    continue
                if multimodal and not spec.supports_multimodal:
                    continue
                if spec.is_available(est_tokens):
                    candidates.append(spec)

            # If all candidates for a provider are on cooldown, fall back to best-effort available
            if not candidates:
                for spec in self._models.values():
                    if spec.provider == "gemini" and not gemini_key:
                        continue
                    if spec.provider == "groq" and not groq_key:
                        continue
                    if multimodal and not spec.supports_multimodal:
                        continue
                    if spec.context_window >= est_tokens:
                        candidates.append(spec)

        # Capability-based ordering strategy:
        if task_type == TaskType.COMPREHENSIVE_SUMMARY:
            # Full transcripts (often 8k - 20k tokens): Gemini is strictly prioritized.
            # Groq's 8k TPM limit will guarantee 413 on large transcripts, so Groq is only
            # considered if est_tokens is safely < 5000.
            def summary_sort(m: ModelSpec):
                provider_weight = 0 if m.provider == "gemini" else 10
                return (provider_weight, m.priority)
            candidates.sort(key=summary_sort)

        elif task_type == TaskType.SUBMISSION:
            # Plain-text flowing prose (< 4k tokens): Groq excels at latency and instruction following.
            # Gemini is the rock-solid fallback.
            def submission_sort(m: ModelSpec):
                provider_weight = 0 if m.provider == "groq" else 5
                return (provider_weight, m.priority)
            candidates.sort(key=submission_sort)

        elif task_type == TaskType.SUMMARY_SECTIONS:
            # Fast structured JSON outputs: Gemini Flash Lite and Groq are both high performance.
            candidates.sort(key=lambda m: m.priority)

        elif task_type == TaskType.QUIZ:
            # Data-backed + convention ranking: demote <40% models and favor fast, resilient JSON models.
            telemetry = self._get_quiz_telemetry_snapshot()
            candidates.sort(key=lambda m: self._score_quiz_candidate(m, est_tokens, telemetry))

        elif task_type == TaskType.CORRECTION:
            # Multimodal audio cues require Gemini first
            def correction_sort(m: ModelSpec):
                multimodal_weight = 0 if m.supports_multimodal else 10
                return (multimodal_weight, m.priority)
            candidates.sort(key=correction_sort)

        elif task_type == TaskType.ASSIGNMENT:
            # Exclude tiny/non-scientific SLMs (e.g. allam-2-7b) that enter degenerate repetition loops
            # on notebook code and statistical analysis.
            excluded_assignment_tokens = ("allam", "gemma-2b")
            filtered_candidates = [
                m for m in candidates
                if not any(tok in m.name.lower() for tok in excluded_assignment_tokens)
            ]
            if filtered_candidates:
                candidates = filtered_candidates

            # Telemetry-aware ranking for academic & notebook code solutions:
            # Healthy capable models always outrank degraded/429-prone models, while
            # flash-lite SLMs remain last resort unless all stronger models are unavailable.
            pref_chain = self._assignment_preference_chain()
            pref_rank = {name: idx for idx, name in enumerate(pref_chain)}
            telemetry = self._get_general_telemetry_snapshot()

            def assignment_sort(m: ModelSpec):
                degraded = self._is_model_degraded(m.name, telemetry)
                stats = telemetry.get(m.name) or {}
                calls = int(stats.get("calls") or 0)
                obs_rate = float(stats.get("success_rate") or 0.0)
                smoothed_rate = ((calls * obs_rate) + (3.0 * 0.75)) / (calls + 3.0)
                name_low = m.name.lower()
                is_lite = any(tok in name_low for tok in ("flash-lite", "8b-instant", "gemma-2b", "gemma-9b", "allam"))
                if is_lite:
                    return (3 if degraded else 2, 0, -round(smoothed_rate, 4), m.priority)
                health_band = 1 if degraded else 0
                if m.name in pref_rank:
                    return (health_band, 0, pref_rank[m.name] if not degraded else -round(smoothed_rate, 4), m.priority)
                if m.provider == "gemini":
                    return (health_band, 1, -round(smoothed_rate, 4), m.priority)
                is_large = any(tok in name_low for tok in ("120b", "70b", "32b", "27b"))
                if is_large:
                    return (health_band, 2, -round(smoothed_rate, 4), m.priority)
                return (health_band, 3, -round(smoothed_rate, 4), m.priority)
            candidates.sort(key=assignment_sort)
            if role:
                candidates = self._apply_assignment_role_tier(candidates, role)

        elif task_type == TaskType.TOPIC_TAGS:
            # Ultra-fast SLM tag generation: prioritize lightweight Flash-Lite / Gemma / 20B-27B SLMs first.
            def slm_sort(m: ModelSpec):
                name_low = m.name.lower()
                is_slm = 0 if any(k in name_low for k in ("flash-lite", "gemma", "20b", "27b", "8b")) else 1
                return (is_slm, m.priority)
            candidates.sort(key=slm_sort)

        elif task_type == TaskType.QUICK_SOLVE:
            # Ultra-fast multimodal vision: prioritize Gemini Flash Lite models first for <1s TTFT
            def quick_solve_sort(m: ModelSpec):
                is_multimodal = 0 if m.supports_multimodal else 20
                is_flash_lite = 0 if "flash-lite" in m.name.lower() else (1 if "flash" in m.name.lower() else 5)
                return (is_multimodal, is_flash_lite, m.priority)
            candidates.sort(key=quick_solve_sort)

        else:
            candidates.sort(key=lambda m: m.priority)

        # Apply dynamic LLM-Pulse routing policy (if configured for this domain & no explicit user override)
        if not preferred_model:
            try:
                from backend.llm_audit import resolve_llm_pulse_route
                policy_models = resolve_llm_pulse_route(task_type.value)
                if policy_models:
                    by_name = {c.name: c for c in candidates}
                    hoisted = [by_name[m] for m in policy_models if m in by_name]
                    if hoisted:
                        hoisted_names = {c.name for c in hoisted}
                        candidates = hoisted + [c for c in candidates if c.name not in hoisted_names]
            except Exception:
                pass

        # Hoist user's selected/preferred model ONLY when it is off Redis cooldown and not in error backoff
        if preferred_model:
            pref_name = preferred_model.strip()
            now_ts = time.time()
            pref_spec = next(
                (c for c in candidates if c.name == pref_name and c.cooldown_until <= now_ts),
                None,
            )
            if pref_spec:
                candidates = [c for c in candidates if c.name != pref_name]
                candidates.insert(0, pref_spec)
            elif not candidates:
                with self._lock:
                    raw_spec = self._models.get(pref_name)
                    if raw_spec and raw_spec.cooldown_until <= now_ts:
                        has_key = (raw_spec.provider == "gemini" and gemini_key) or (raw_spec.provider == "groq" and groq_key)
                        if has_key:
                            candidates.insert(0, raw_spec)

        return candidates

    @staticmethod
    def _apply_assignment_role_tier(candidates: List[ModelSpec], role: Optional[str]) -> List[ModelSpec]:
        """Enforce quality floors and ordering by Notebook Agent role: planner, coder, or writer."""
        clean_role = str(role or "").strip().lower()
        if not clean_role or not candidates:
            return candidates

        hard_exclude = ("allam", "gemma-2b", "8b-instant")
        non_tiny = [m for m in candidates if not any(tok in m.name.lower() for tok in hard_exclude)]
        if non_tiny:
            candidates = non_tiny

        light_tokens = ("flash-lite", "-20b", "gemma-9b")
        is_light = lambda m: any(tok in m.name.lower() for tok in light_tokens)

        if clean_role == "planner":
            top_tokens = (
                "gemini-4-hydrogen", "gemini-4-carbon", "gemini-3-flash",
                "gemini-3.7", "gemini-3.6", "gemini-2.5-pro", "gemini-pro",
                "gpt-oss-120b", "120b", "70b",
            )
            backup_tokens = ("gemini-helium", "qwen3.8-27b", "qwen", "32b", "27b")
            candidates.sort(
                key=lambda m: (
                    3 if is_light(m) else (
                        0 if any(tok in m.name.lower() for tok in top_tokens)
                        else (1 if any(tok in m.name.lower() for tok in backup_tokens) else 2)
                    ),
                    m.consecutive_errors,
                )
            )
        elif clean_role == "coder":
            coder_tokens = (
                "gemini-3-flash", "gemini-helium", "gemini-3.7", "gemini-3.6",
                "gpt-oss-120b", "qwen3.8-27b", "gemini-4-hydrogen", "gemini-4-carbon",
                "120b", "70b", "32b", "27b",
            )
            candidates.sort(
                key=lambda m: (
                    2 if is_light(m) else (0 if any(tok in m.name.lower() for tok in coder_tokens) else 1),
                    m.consecutive_errors,
                )
            )
        elif clean_role == "writer":
            fast_writers = ("gemini-helium", "gemini-3.5-flash", "gemini-3-flash", "qwen3.8-27b", "gpt-oss-120b")
            candidates.sort(
                key=lambda m: (
                    2 if is_light(m) else (0 if any(tok in m.name.lower() for tok in fast_writers) else 1),
                    m.consecutive_errors,
                )
            )
        return candidates

    def invoke_chat(
        self,
        task_type: TaskType,
        system_prompt: str,
        user_prompt: str,
        *,
        est_tokens: Optional[int] = None,
        json_mode: bool = False,
        groq_json_mode: Optional[bool] = None,
        temperature: float = 0.2,
        max_tokens: int = 4096,
        groq_max_tokens: Optional[int] = None,
        thinking_budget: Optional[int] = None,
        timeout: int = 60,
        groq_timeout: Optional[int] = None,
        total_deadline_sec: Optional[float] = None,
        preferred_model: Optional[str] = None,
        role: Optional[str] = None,
        multimodal: bool = False,
        gemini_extra_parts_fn: Optional[Callable[[ModelSpec], List[Dict[str, Any]]]] = None,
        groq_user_prompt: Optional[str] = None,
        skip_model_fn: Optional[Callable[[ModelSpec], bool]] = None,
        validate_and_parse: Optional[Callable[[str, ModelSpec], Any]] = None,
        post_fn: Optional[Callable[..., Any]] = None,
        log_prefix: str = "[LLMRouter]",
        log_fn: Optional[Callable[[str], None]] = None,
        caller: str = "",
        video_id: Optional[str] = None,
        course_name: Optional[str] = None,
        user_email: Optional[str] = None,
        request_id: Optional[str] = None,
    ) -> Optional[Any]:
        """Execute a chat/completion request across routed Gemini & Groq candidates with fallback."""
        from backend.llm_audit import (
            classify_exception,
            classify_http_status,
            extract_gemini_metadata,
            extract_groq_metadata,
            extract_response_headers,
            new_request_id,
            record_llm_event,
        )

        gemini_key = os.getenv("GEMINI_API_KEY", "").strip()
        groq_key = os.getenv("GROQ_API_KEY", "").strip()
        if not gemini_key and not groq_key:
            return None

        tokens = est_tokens if est_tokens is not None else (len(system_prompt) + len(user_prompt)) // 4
        candidates = self.get_candidate_models(
            task_type,
            est_tokens=tokens,
            multimodal=multimodal,
            preferred_model=preferred_model,
            role=role,
        )
        do_post = post_fn or self._http_session.post
        use_tuple_timeout = post_fn is None
        use_groq_json = json_mode if groq_json_mode is None else groq_json_mode
        eff_groq_max = groq_max_tokens if groq_max_tokens is not None else min(max_tokens, 4096)
        eff_groq_timeout = groq_timeout if groq_timeout is not None else timeout
        eff_deadline_sec = (
            float(total_deadline_sec)
            if total_deadline_sec is not None
            else max(float(timeout), 45.0) * 1.6
        )
        deadline_ts = time.monotonic() + eff_deadline_sec
        req_id = (request_id or "").strip() or new_request_id()
        eff_caller = caller or log_prefix
        attempt_idx = 0

        _base_record_llm_event = record_llm_event
        _router_meta = {
            "router_tag": os.getenv("LLM_ROUTER_TAG", "latency_v1_deadline_thinking_cb").strip() or "latency_v1_deadline_thinking_cb",
            "thinking_budget": thinking_budget,
            "total_deadline_sec": round(eff_deadline_sec, 1),
        }

        def record_llm_event(**ev_kwargs: Any) -> Any:
            merged_meta = dict(_router_meta)
            if isinstance(ev_kwargs.get("extra_metadata"), dict):
                merged_meta.update(ev_kwargs["extra_metadata"])
            ev_kwargs["extra_metadata"] = merged_meta
            return _base_record_llm_event(**ev_kwargs)

        for model_spec in candidates:
            if skip_model_fn and skip_model_fn(model_spec):
                continue
            remaining_sec = deadline_ts - time.monotonic()
            if remaining_sec < 2.0:
                logger.warning(
                    "[LLMRouter] state=deadline_exceeded req_id=%s task=%s deadline_sec=%.1f attempts=%s",
                    req_id,
                    task_type.value,
                    eff_deadline_sec,
                    attempt_idx,
                )
                break
            model_name = model_spec.name

            if model_spec.provider == "gemini" and gemini_key:
                t0 = time.perf_counter()
                prompt_chars = len(system_prompt or "") + len(user_prompt or "")
                try:
                    api_url = (
                        f"https://generativelanguage.googleapis.com/v1beta/models/"
                        f"{model_name}:generateContent?key={gemini_key}"
                    )
                    user_parts: List[Dict[str, Any]] = [{"text": user_prompt}]
                    if gemini_extra_parts_fn:
                        extra = gemini_extra_parts_fn(model_spec) or []
                        if extra:
                            user_parts = list(extra) + user_parts

                    gen_config: Dict[str, Any] = {
                        "temperature": temperature,
                        "maxOutputTokens": max_tokens,
                    }
                    if json_mode:
                        gen_config["responseMimeType"] = "application/json"
                    if thinking_budget is not None and _supports_gemini_thinking_budget(model_name):
                        gen_config["thinkingConfig"] = {"thinkingBudget": int(thinking_budget)}

                    payload: Dict[str, Any] = {
                        "contents": [{"role": "user", "parts": user_parts}],
                        "generationConfig": gen_config,
                    }
                    if system_prompt:
                        payload["systemInstruction"] = {"parts": [{"text": system_prompt}]}
                    attempt_timeout = _resolve_attempt_timeout(timeout, remaining_sec, use_tuple=use_tuple_timeout)
                    resp = do_post(
                        api_url,
                        headers={"Content-Type": "application/json"},
                        json=payload,
                        timeout=attempt_timeout,
                    )
                    latency_ms = max(1, int(round((time.perf_counter() - t0) * 1000)))
                    if resp.status_code == 200:
                        resp_json = resp.json()
                        gmeta = extract_gemini_metadata(resp_json, getattr(resp, "headers", None))
                        cand = (resp_json.get("candidates") or [{}])[0]
                        parts = (cand.get("content") or {}).get("parts") or []
                        raw = "".join(p.get("text", "") for p in parts).strip()
                        if raw:
                            if validate_and_parse is not None:
                                parsed = validate_and_parse(raw, model_spec)
                                if parsed is not None:
                                    self.record_success(model_name, _skip_audit=True)
                                    self._set_last_call_meta(model_spec, latency_ms, req_id)
                                    record_llm_event(
                                        request_id=req_id,
                                        attempt_index=attempt_idx,
                                        provider="gemini",
                                        model_name=model_name,
                                        task_type=task_type,
                                        caller=eff_caller,
                                        preferred_model=preferred_model,
                                        status="success",
                                        http_status_code=200,
                                        latency_ms=latency_ms,
                                        timeout_sec=timeout,
                                        estimated_input_tokens=tokens,
                                        prompt_chars=prompt_chars,
                                        response_chars=len(raw),
                                        temperature=temperature,
                                        max_tokens=max_tokens,
                                        json_mode=json_mode,
                                        multimodal=multimodal,
                                        video_id=video_id,
                                        course_name=course_name,
                                        user_email=user_email,
                                        **gmeta,
                                    )
                                    return parsed
                                cooldown = self.record_error(model_name, 200, "Validation/parse returned None", _skip_audit=True)
                                record_llm_event(
                                    request_id=req_id,
                                    attempt_index=attempt_idx,
                                    provider="gemini",
                                    model_name=model_name,
                                    task_type=task_type,
                                    caller=eff_caller,
                                    preferred_model=preferred_model,
                                    status="parse_error",
                                    http_status_code=200,
                                    error_type="ValidationError",
                                    error_message="validate_and_parse returned None",
                                    latency_ms=latency_ms,
                                    timeout_sec=timeout,
                                    estimated_input_tokens=tokens,
                                    prompt_chars=prompt_chars,
                                    response_chars=len(raw),
                                    temperature=temperature,
                                    max_tokens=max_tokens,
                                    json_mode=json_mode,
                                    multimodal=multimodal,
                                    video_id=video_id,
                                    course_name=course_name,
                                    user_email=user_email,
                                    cooldown_triggered_sec=cooldown,
                                    **gmeta,
                                )
                            else:
                                self.record_success(model_name, _skip_audit=True)
                                self._set_last_call_meta(model_spec, latency_ms, req_id)
                                record_llm_event(
                                    request_id=req_id,
                                    attempt_index=attempt_idx,
                                    provider="gemini",
                                    model_name=model_name,
                                    task_type=task_type,
                                    caller=eff_caller,
                                    preferred_model=preferred_model,
                                    status="success",
                                    http_status_code=200,
                                    latency_ms=latency_ms,
                                    timeout_sec=timeout,
                                    estimated_input_tokens=tokens,
                                    prompt_chars=prompt_chars,
                                    response_chars=len(raw),
                                    temperature=temperature,
                                    max_tokens=max_tokens,
                                    json_mode=json_mode,
                                    multimodal=multimodal,
                                    video_id=video_id,
                                    course_name=course_name,
                                    user_email=user_email,
                                    **gmeta,
                                )
                                return raw
                        else:
                            cooldown = self.record_error(model_name, 200, "Empty response text", _skip_audit=True)
                            record_llm_event(
                                request_id=req_id,
                                attempt_index=attempt_idx,
                                provider="gemini",
                                model_name=model_name,
                                task_type=task_type,
                                caller=eff_caller,
                                preferred_model=preferred_model,
                                status="empty_response",
                                http_status_code=200,
                                error_message="Gemini returned empty text",
                                latency_ms=latency_ms,
                                timeout_sec=timeout,
                                estimated_input_tokens=tokens,
                                prompt_chars=prompt_chars,
                                response_chars=0,
                                temperature=temperature,
                                max_tokens=max_tokens,
                                json_mode=json_mode,
                                multimodal=multimodal,
                                video_id=video_id,
                                course_name=course_name,
                                user_email=user_email,
                                cooldown_triggered_sec=cooldown,
                                **gmeta,
                            )
                    else:
                        err_text = getattr(resp, "text", "")[:500]
                        cooldown = self.record_error(model_name, resp.status_code, err_text[:150], _skip_audit=True)
                        record_llm_event(
                            request_id=req_id,
                            attempt_index=attempt_idx,
                            provider="gemini",
                            model_name=model_name,
                            task_type=task_type,
                            caller=eff_caller,
                            preferred_model=preferred_model,
                            status=classify_http_status(resp.status_code),
                            http_status_code=resp.status_code,
                            error_message=err_text,
                            latency_ms=latency_ms,
                            timeout_sec=timeout,
                            estimated_input_tokens=tokens,
                            prompt_chars=prompt_chars,
                            temperature=temperature,
                            max_tokens=max_tokens,
                            json_mode=json_mode,
                            multimodal=multimodal,
                            video_id=video_id,
                            course_name=course_name,
                            user_email=user_email,
                            cooldown_triggered_sec=cooldown,
                            extra_metadata={"headers": extract_response_headers(getattr(resp, "headers", None))},
                        )
                except Exception as e:
                    latency_ms = max(1, int(round((time.perf_counter() - t0) * 1000)))
                    err_status, http_code, err_type = classify_exception(e)
                    cooldown = self.record_error(model_name, http_code or 0, str(e), _skip_audit=True)
                    record_llm_event(
                        request_id=req_id,
                        attempt_index=attempt_idx,
                        provider="gemini",
                        model_name=model_name,
                        task_type=task_type,
                        caller=eff_caller,
                        preferred_model=preferred_model,
                        status=err_status,
                        http_status_code=http_code,
                        error_type=err_type,
                        error_message=str(e),
                        latency_ms=latency_ms,
                        timeout_sec=timeout,
                        estimated_input_tokens=tokens,
                        prompt_chars=prompt_chars,
                        temperature=temperature,
                        max_tokens=max_tokens,
                        json_mode=json_mode,
                        multimodal=multimodal,
                        video_id=video_id,
                        course_name=course_name,
                        user_email=user_email,
                        cooldown_triggered_sec=cooldown,
                    )
                    if log_fn:
                        log_fn(f"{log_prefix} Gemini ({model_name}) error: {e}")
                attempt_idx += 1

            elif model_spec.provider == "groq" and groq_key:
                t0 = time.perf_counter()
                eff_user = groq_user_prompt if groq_user_prompt is not None else user_prompt
                prompt_chars = len(system_prompt or "") + len(eff_user or "")
                try:
                    headers = {
                        "Authorization": f"Bearer {groq_key}",
                        "Content-Type": "application/json",
                    }
                    messages = []
                    if system_prompt:
                        messages.append({"role": "system", "content": system_prompt})
                    messages.append({"role": "user", "content": eff_user})
                    payload = {
                        "model": model_name,
                        "messages": messages,
                        "temperature": temperature,
                        "max_tokens": eff_groq_max,
                    }
                    if use_groq_json:
                        payload["response_format"] = {"type": "json_object"}
                    if thinking_budget == 0 and "gpt-oss" in model_name.lower():
                        payload["reasoning_effort"] = "low"

                    attempt_timeout = _resolve_attempt_timeout(eff_groq_timeout, remaining_sec, use_tuple=use_tuple_timeout)
                    resp = do_post(
                        "https://api.groq.com/openai/v1/chat/completions",
                        headers=headers,
                        json=payload,
                        timeout=attempt_timeout,
                    )
                    latency_ms = max(1, int(round((time.perf_counter() - t0) * 1000)))
                    if resp.status_code == 200:
                        resp_json = resp.json()
                        qmeta = extract_groq_metadata(resp_json, getattr(resp, "headers", None))
                        raw = resp_json["choices"][0]["message"]["content"].strip()
                        if raw:
                            if validate_and_parse is not None:
                                parsed = validate_and_parse(raw, model_spec)
                                if parsed is not None:
                                    self.record_success(model_name, _skip_audit=True)
                                    self._set_last_call_meta(model_spec, latency_ms, req_id)
                                    record_llm_event(
                                        request_id=req_id,
                                        attempt_index=attempt_idx,
                                        provider="groq",
                                        model_name=model_name,
                                        task_type=task_type,
                                        caller=eff_caller,
                                        preferred_model=preferred_model,
                                        status="success",
                                        http_status_code=200,
                                        latency_ms=latency_ms,
                                        timeout_sec=eff_groq_timeout,
                                        estimated_input_tokens=tokens,
                                        prompt_chars=prompt_chars,
                                        response_chars=len(raw),
                                        temperature=temperature,
                                        max_tokens=eff_groq_max,
                                        json_mode=use_groq_json,
                                        multimodal=multimodal,
                                        video_id=video_id,
                                        course_name=course_name,
                                        user_email=user_email,
                                        **qmeta,
                                    )
                                    return parsed
                                cooldown = self.record_error(model_name, 200, "Validation/parse returned None", _skip_audit=True)
                                record_llm_event(
                                    request_id=req_id,
                                    attempt_index=attempt_idx,
                                    provider="groq",
                                    model_name=model_name,
                                    task_type=task_type,
                                    caller=eff_caller,
                                    preferred_model=preferred_model,
                                    status="parse_error",
                                    http_status_code=200,
                                    error_type="ValidationError",
                                    error_message="validate_and_parse returned None",
                                    latency_ms=latency_ms,
                                    timeout_sec=eff_groq_timeout,
                                    estimated_input_tokens=tokens,
                                    prompt_chars=prompt_chars,
                                    response_chars=len(raw),
                                    temperature=temperature,
                                    max_tokens=eff_groq_max,
                                    json_mode=use_groq_json,
                                    multimodal=multimodal,
                                    video_id=video_id,
                                    course_name=course_name,
                                    user_email=user_email,
                                    cooldown_triggered_sec=cooldown,
                                    **qmeta,
                                )
                            else:
                                self.record_success(model_name, _skip_audit=True)
                                self._set_last_call_meta(model_spec, latency_ms, req_id)
                                record_llm_event(
                                    request_id=req_id,
                                    attempt_index=attempt_idx,
                                    provider="groq",
                                    model_name=model_name,
                                    task_type=task_type,
                                    caller=eff_caller,
                                    preferred_model=preferred_model,
                                    status="success",
                                    http_status_code=200,
                                    latency_ms=latency_ms,
                                    timeout_sec=eff_groq_timeout,
                                    estimated_input_tokens=tokens,
                                    prompt_chars=prompt_chars,
                                    response_chars=len(raw),
                                    temperature=temperature,
                                    max_tokens=eff_groq_max,
                                    json_mode=use_groq_json,
                                    multimodal=multimodal,
                                    video_id=video_id,
                                    course_name=course_name,
                                    user_email=user_email,
                                    **qmeta,
                                )
                                return raw
                        else:
                            cooldown = self.record_error(model_name, 200, "Empty response text", _skip_audit=True)
                            record_llm_event(
                                request_id=req_id,
                                attempt_index=attempt_idx,
                                provider="groq",
                                model_name=model_name,
                                task_type=task_type,
                                caller=eff_caller,
                                preferred_model=preferred_model,
                                status="empty_response",
                                http_status_code=200,
                                error_message="Groq returned empty text",
                                latency_ms=latency_ms,
                                timeout_sec=eff_groq_timeout,
                                estimated_input_tokens=tokens,
                                prompt_chars=prompt_chars,
                                response_chars=0,
                                temperature=temperature,
                                max_tokens=eff_groq_max,
                                json_mode=use_groq_json,
                                multimodal=multimodal,
                                video_id=video_id,
                                course_name=course_name,
                                user_email=user_email,
                                cooldown_triggered_sec=cooldown,
                                **qmeta,
                            )
                    else:
                        err_text = getattr(resp, "text", "")[:500]
                        cooldown = self.record_error(model_name, resp.status_code, err_text[:150], _skip_audit=True)
                        record_llm_event(
                            request_id=req_id,
                            attempt_index=attempt_idx,
                            provider="groq",
                            model_name=model_name,
                            task_type=task_type,
                            caller=eff_caller,
                            preferred_model=preferred_model,
                            status=classify_http_status(resp.status_code),
                            http_status_code=resp.status_code,
                            error_message=err_text,
                            latency_ms=latency_ms,
                            timeout_sec=eff_groq_timeout,
                            estimated_input_tokens=tokens,
                            prompt_chars=prompt_chars,
                            temperature=temperature,
                            max_tokens=eff_groq_max,
                            json_mode=use_groq_json,
                            multimodal=multimodal,
                            video_id=video_id,
                            course_name=course_name,
                            user_email=user_email,
                            cooldown_triggered_sec=cooldown,
                            extra_metadata={"headers": extract_response_headers(getattr(resp, "headers", None))},
                        )
                except Exception as e:
                    latency_ms = max(1, int(round((time.perf_counter() - t0) * 1000)))
                    err_status, http_code, err_type = classify_exception(e)
                    cooldown = self.record_error(model_name, http_code or 0, str(e), _skip_audit=True)
                    record_llm_event(
                        request_id=req_id,
                        attempt_index=attempt_idx,
                        provider="groq",
                        model_name=model_name,
                        task_type=task_type,
                        caller=eff_caller,
                        preferred_model=preferred_model,
                        status=err_status,
                        http_status_code=http_code,
                        error_type=err_type,
                        error_message=str(e),
                        latency_ms=latency_ms,
                        timeout_sec=eff_groq_timeout,
                        estimated_input_tokens=tokens,
                        prompt_chars=prompt_chars,
                        temperature=temperature,
                        max_tokens=eff_groq_max,
                        json_mode=use_groq_json,
                        multimodal=multimodal,
                        video_id=video_id,
                        course_name=course_name,
                        user_email=user_email,
                        cooldown_triggered_sec=cooldown,
                    )
                    if log_fn:
                        log_fn(f"{log_prefix} Groq ({model_name}) error: {e}")
                attempt_idx += 1

        return None

    def _set_last_call_meta(self, model_spec: ModelSpec, latency_ms: int, request_id: str) -> None:
        """Record winning model metadata in a context-local variable for callers."""
        _last_call_meta_var.set({
            "model": model_spec.name,
            "model_display_name": self.get_model_display_name(model_spec.name),
            "provider": model_spec.provider,
            "latency_ms": latency_ms,
            "request_id": request_id,
            "generated_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        })

    def get_last_call_meta(self) -> Optional[Dict[str, Any]]:
        """Return metadata from the most recent successful invoke_chat in this context."""
        meta = _last_call_meta_var.get()
        return dict(meta) if meta else None

    def reset_last_call_meta(self) -> None:
        """Clear context-local last-call metadata before starting a new request."""
        _last_call_meta_var.set(None)

    def get_model_display_name(self, raw_model: Optional[str]) -> Optional[str]:
        """Resolve a raw model ID or display name to a consistent friendly display name."""
        text = (raw_model or "").strip()
        if not text:
            return None
        clean = text[7:] if text.lower().startswith("models/") else text
        with self._lock:
            spec = self._models.get(clean)
            if spec and spec.display_name:
                return spec.display_name
            for m in self._models.values():
                if m.display_name and m.display_name.lower() == clean.lower():
                    return m.display_name
        # Friendly fallback for unregistered IDs (e.g. "gemini-2.5-flash" -> "Gemini 2.5 Flash")
        if " " in clean:
            return clean
        parts = clean.replace("/", " ").replace("_", " ").replace("-", " ").split()
        acronyms = {"gpt": "GPT", "oss": "OSS", "llm": "LLM", "ai": "AI", "slm": "SLM"}
        formatted = []
        for p in parts:
            low = p.lower()
            if low in acronyms:
                formatted.append(acronyms[low])
            elif low.endswith("b") and low[:-1].replace(".", "", 1).isdigit():
                formatted.append(p.upper())
            elif any(ch.isdigit() for ch in p):
                formatted.append(p)
            else:
                formatted.append(p.capitalize())
        return " ".join(formatted)

    def get_status_overview(self) -> Dict[str, Any]:
        """Diagnostic snapshot of all models in the registry including Redis persistence state."""
        client = self._get_redis_client()
        redis_ttl = -1
        if client:
            try:
                redis_ttl = client.ttl(REDIS_MODELS_METADATA_KEY)
            except Exception:
                pass

        with self._lock:
            now = time.time()
            return {
                "redis_persistence": {
                    "connected": client is not None,
                    "key": REDIS_MODELS_METADATA_KEY,
                    "retention_seconds": REDIS_MODELS_CACHE_TTL,
                    "current_ttl_seconds": redis_ttl,
                },
                "active_models": [
                    {
                        "name": m.name,
                        "provider": m.provider,
                        "context_window": m.context_window,
                        "tpm_limit": m.tpm_limit,
                        "available": m.is_available(),
                        "cooling_down": m.cooldown_until > now,
                        "cooldown_remaining_sec": max(0, int(m.cooldown_until - now)),
                        "last_status": m.last_status,
                        "consecutive_errors": m.consecutive_errors,
                        "last_error": m.last_error,
                    }
                    for m in self._models.values()
                ]
            }


# Singleton instance for the application
llm_router = LLMRouter()
