"""
Pinecone + Multi-Provider Tool-Calling RAG Engine for LectureScribe
-------------------------------------------------------------------
Strictly loads model & database parameters from environment variables.
# Consolidated on Groq (llama-3.3-70b-versatile, llama-3.1-8b-instant) and Gemini (gemini-3.8-flash).
"""
from __future__ import annotations

import os
import re
import json
import math
import time
import random
import hashlib
from typing import List, Dict, Any, Tuple, Optional, Generator
from pathlib import Path
_env_file = Path(__file__).resolve().parent.parent / ".env"
try:
    from dotenv import load_dotenv
    if _env_file.exists():
        load_dotenv(dotenv_path=_env_file, override=True)
    else:
        load_dotenv(override=True)
except ImportError:
    if _env_file.exists():
        try:
            with open(_env_file, "r", encoding="utf-8") as f:
                for line in f:
                    line = line.strip()
                    if line and not line.startswith("#") and "=" in line:
                        k, v = line.split("=", 1)
                        k, v = k.strip(), v.strip().strip("'\"")
                        if k not in os.environ:
                            os.environ[k] = v
        except Exception:
            pass

try:
    from pinecone import Pinecone, ServerlessSpec
    HAS_SERVERLESS = True
except ImportError:
    try:
        from pinecone import Pinecone
        HAS_SERVERLESS = False
    except ImportError:
        Pinecone = None
        HAS_SERVERLESS = False

try:
    from backend.redis_service import redis_cache
except ImportError:
    redis_cache = None

try:
    from backend.video_client import parse_timestamp_to_seconds
except ImportError:
    from video_client import parse_timestamp_to_seconds

try:
    from backend.latex_utils import (
        repair_corrupted_latex_text,
        repair_latex_in_structure,
        safe_json_loads_with_latex,
    )
except ImportError:
    from latex_utils import (
        repair_corrupted_latex_text,
        repair_latex_in_structure,
        safe_json_loads_with_latex,
    )


class Llama3PineconeRAGStore:
    """RAG Engine powered by Hybrid Search + Agentic LLM Tool Execution."""

    DEFAULT_GROQ_MODELS: List[str] = ["openai/gpt-oss-120b", "qwen/qwen3.8-27b", "openai/gpt-oss-20b"]
    DEFAULT_GEMINI_MODELS: List[str] = [
        "gemini-flash-lite-latest",
        "gemini-3.5-flash-lite",
        "gemini-3.1-flash-lite-preview",
        "gemini-3.8-flash"
    ]

    def __init__(self):
        self.api_key = os.getenv("PINECONE_API_KEY", "")
        self.index_name = os.getenv("PINECONE_INDEX", "lecturescribe-rag-index")
        self.namespace = os.getenv("PINECONE_NAMESPACE", "lecturescribe_v1")
        self.pc: Optional[Pinecone] = None
        self.index = None
        self.video_id: str = ""
        self.video_title: str = ""
        self.local_chunks: List[Dict[str, Any]] = []
        self.cues: List[Dict[str, Any]] = []

        self._init_pinecone()

    def _init_pinecone(self):
        self.api_key = os.getenv("PINECONE_API_KEY", "")
        self.index_name = os.getenv("PINECONE_INDEX", "lecturescribe-rag-index")
        self.namespace = os.getenv("PINECONE_NAMESPACE", "lecturescribe_v1")
        try:
            if not Pinecone:
                print("[RAG Warning] Pinecone package not installed. Using local chunk store.")
                return

            if self.api_key:
                self.pc = Pinecone(api_key=self.api_key)
                self.index = self.pc.Index(self.index_name)
                print(f"[RAG] Connected to Pinecone Index '{self.index_name}' (Namespace: '{self.namespace}').")
            else:
                print("[RAG Warning] PINECONE_API_KEY environment variable is not set.")
        except Exception as e:
            print(f"[RAG Warning] Could not initialize Pinecone: {e}")

    def setup_index(self) -> bool:
        """Create and verify Pinecone index on server start."""
        self.api_key = os.getenv("PINECONE_API_KEY", "")
        self.index_name = os.getenv("PINECONE_INDEX", "lecturescribe-rag-index")
        self.namespace = os.getenv("PINECONE_NAMESPACE", "lecturescribe_v1")

        if not Pinecone or not self.api_key:
            return False

        try:
            if not self.pc:
                self.pc = Pinecone(api_key=self.api_key)

            existing_indexes = [idx.name for idx in self.pc.list_indexes()]
            if self.index_name not in existing_indexes:
                print(f"🚀 [Pinecone Startup] Creating index '{self.index_name}' (dim=768, metric=cosine)...")
                if HAS_SERVERLESS:
                    self.pc.create_index(
                        name=self.index_name,
                        dimension=768,
                        metric="cosine",
                        spec=ServerlessSpec(cloud="aws", region="us-east-1")
                    )
                else:
                    self.pc.create_index(name=self.index_name, dimension=768, metric="cosine")
            self.index = self.pc.Index(self.index_name)
            return True
        except Exception as e:
            print(f"⚠️ [Pinecone Startup Warning]: {e}")
            return False

    def _generate_embedding(self, text: str) -> List[float]:
        """Generate 768-dim deterministic embedding vector independent of PYTHONHASHSEED."""
        words = re.findall(r"\w+", text.lower())
        vec = [0.0] * 768
        for idx, word in enumerate(words):
            word_hash = int(hashlib.md5(word.encode("utf-8")).hexdigest(), 16) % 768
            vec[word_hash] += 1.0 / (idx + 1)
        
        norm = math.sqrt(sum(v * v for v in vec)) or 1.0
        return [v / norm for v in vec]

    def ingest_transcript(self, video_id: str, video_title: str, cues: List[Dict[str, str]], window_size: int = 8, overlap: int = 3, upsert: bool = True) -> int:
        """Chunk transcript cues & upsert embeddings to Pinecone.

        With ``upsert=False`` only the in-memory chunk store is (re)built and no network call is
        made. Use it to lazily hydrate the process-local store for a lecture whose vectors were
        already written at import time (vector ids and embeddings are deterministic).
        """
        if self.video_id == video_id and len(self.local_chunks) > 0:
            return len(self.local_chunks)

        self.video_id = video_id
        self.video_title = video_title
        self.local_chunks.clear()
        self.cues = list(cues or [])

        if not cues:
            return 0

        total_cues = len(cues)
        step = max(1, window_size - overlap)
        vectors_to_upsert = []
        chunk_count = 0

        for i in range(0, total_cues, step):
            window_cues = cues[i : i + window_size]
            if not window_cues:
                continue

            start_time = window_cues[0].get("time", "00:00")
            end_time = window_cues[-1].get("time", start_time)
            chunk_text = " ".join([c.get("text", "") for c in window_cues if c.get("text")])

            if chunk_text.strip():
                chunk_count += 1
                vec_id = f"lecture-{video_id}-chunk-{chunk_count}"

                metadata = {
                    "video_id": video_id,
                    "video_title": video_title,
                    "start_time": start_time,
                    "end_time": end_time,
                    "text": chunk_text.strip()[:2000]
                }

                chunk_obj = {
                    "id": vec_id,
                    "start_time": start_time,
                    "end_time": end_time,
                    "text": chunk_text.strip(),
                    "metadata": metadata
                }
                self.local_chunks.append(chunk_obj)

                if upsert:
                    vectors_to_upsert.append({
                        "id": vec_id,
                        "values": self._generate_embedding(chunk_text.strip()),
                        "metadata": metadata
                    })

        if upsert and self.index and vectors_to_upsert:
            try:
                batch_size = 100
                for b_i in range(0, len(vectors_to_upsert), batch_size):
                    batch = vectors_to_upsert[b_i : b_i + batch_size]
                    self.index.upsert(vectors=batch, namespace=self.namespace)
            except Exception as e:
                print(f"[RAG Warning] Pinecone upsert error: {e}")

        return len(self.local_chunks)

    def reciprocal_rank_fusion(self, ranked_lists: List[List[Dict[str, Any]]], k: int = 60) -> List[Dict[str, Any]]:
        """Combine multiple ranked lists using Reciprocal Rank Fusion."""
        rrf_scores = {}
        chunk_map = {}

        for ranked_list in ranked_lists:
            for rank_0, item in enumerate(ranked_list):
                rank = rank_0 + 1
                doc_id = f"{item.get('start_time', '')}_{item.get('text', '')[:60]}"
                if doc_id not in chunk_map:
                    chunk_map[doc_id] = item
                rrf_scores[doc_id] = rrf_scores.get(doc_id, 0.0) + 1.0 / (k + rank)

        sorted_ids = sorted(rrf_scores.keys(), key=lambda x: rrf_scores[x], reverse=True)
        return [chunk_map[doc_id] for doc_id in sorted_ids]

    def _parse_timestamp(self, ts: str) -> float:
        """Convert timestamp string to total seconds."""
        return parse_timestamp_to_seconds(ts)

    def _filter_and_deduplicate_citations(
        self,
        citations: List[Dict[str, Any]],
        answer: str,
        target_video_id: str = ""
    ) -> List[Dict[str, Any]]:
        """
        Filter and deduplicate candidate citations against the synthesized final answer.
        - Suppresses citations completely if the answer indicates topic is not covered / boundary notice.
        - Deduplicates candidate citations by (video_id, timestamp_seconds).
        - If inline timestamps [MM:SS] are present in the answer, retains strictly the referenced citations.
        """
        if not citations or not answer:
            return []

        lower_ans = answer.lower()
        negative_markers = [
            "course boundary notice",
            "not explicitly identified",
            "not covered in this lecture",
            "not covered in your course",
            "not found in the transcript",
            "was not discussed in the transcript",
            "could not find any mention",
            "is not covered in '"
        ]
        if any(marker in lower_ans for marker in negative_markers):
            # If the response is a boundary notice or negative refusal,
            # suppress candidate lecture chunks unless it's a cross-lecture citation that was explicitly referenced
            cross_cites = [c for c in citations if c.get("cross_lecture")]
            if not cross_cites:
                return []

        # Deduplicate citations by (video_id, parsed_seconds)
        unique_citations = []
        seen_keys = set()
        for c in citations:
            vid = c.get("video_id") or target_video_id
            ts = c.get("timestamp", "00:00")
            sec = self._parse_timestamp(ts)
            key = (vid, sec)
            if key not in seen_keys:
                seen_keys.add(key)
                unique_citations.append(c)

        # Extract all timestamps referenced in the answer
        raw_ts_in_answer = re.findall(r"\b\d{1,3}:\d{2}(?::\d{2})?\b", answer)
        if raw_ts_in_answer:
            cited_seconds = {self._parse_timestamp(t) for t in raw_ts_in_answer}
            matched_citations = [
                c for c in unique_citations
                if self._parse_timestamp(c.get("timestamp", "00:00")) in cited_seconds
            ]
            return matched_citations

        # If answer is positive but didn't write inline timestamps, return top 5 unique candidates
        return unique_citations[:5]

    @staticmethod
    def is_holistic_query(query: str) -> bool:
        if not query or not isinstance(query, str):
            return False
        q_lower = query.lower().strip()
        holistic_patterns = [
            "core concept", "core concepts", "key concept", "key concepts",
            "main concept", "main concepts", "fundamental concept", "fundamental concepts",
            "definition", "definitions", "define the terms", "key terms",
            "main equation", "main equations", "key equations", "derivations", "formulas",
            "quiz me", "test me",
            "summary", "summarize", "overview", "recap", "outline",
            "what is this lecture about", "what did the professor teach",
            "what did we cover", "what was covered", "key takeaways", "takeaways"
        ]
        return any(p in q_lower for p in holistic_patterns)

    AGENT_TOOLS = [
        {
            "type": "function",
            "function": {
                "name": "get_lecture_outline",
                "description": "Fetch structured chapter outlines, core concepts, and key takeaways with timestamps for this lecture. Essential for overview questions, core concepts, summaries, or when understanding the overarching structure of the lecture.",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "video_id": {
                            "type": "string",
                            "description": "Optional video ID (defaults to active lecture)"
                        }
                    },
                    "required": []
                }
            }
        },
        {
            "type": "function",
            "function": {
                "name": "search_transcript",
                "description": "Search the transcript using hybrid vector and keyword search.",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "query": {"type": "string"},
                        "top_k": {"type": "integer"}
                    },
                    "required": ["query"]
                }
            }
        },
        {
            "type": "function",
            "function": {
                "name": "get_transcript_window",
                "description": "Fetch dialogue between two timestamps.",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "start_time": {"type": "string"},
                        "end_time": {"type": "string"}
                    },
                    "required": ["start_time", "end_time"]
                }
            }
        },
        {
            "type": "function",
            "function": {
                "name": "search_course_lectures",
                "description": "Search for topics or concepts across all OTHER lectures in this course when not found in the current lecture.",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "query": {"type": "string"},
                        "top_k": {"type": "integer"}
                    },
                    "required": ["query"]
                }
            }
        },
        {
            "type": "function",
            "function": {
                "name": "search_web_context",
                "description": "Search DuckDuckGo and Wikipedia for external courses, syllabi (e.g. IITs, Stanford, MIT, NPTEL), and technical context.",
                "parameters": {
                    "type": "object",
                    "properties": {"search_query": {"type": "string"}},
                    "required": ["search_query"]
                }
            }
        }
    ]

    COURSE_AGENT_TOOLS = [
        {
            "type": "function",
            "function": {
                "name": "search_course_transcripts",
                "description": "Search across all lectures in this course for relevant dialogue, concepts, derivations, and formulas.",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "query": {"type": "string", "description": "Academic search query or topic name"},
                        "top_k": {"type": "integer", "description": "Number of lecture segments to retrieve (default 8)"}
                    },
                    "required": ["query"]
                }
            }
        },
        {
            "type": "function",
            "function": {
                "name": "search_course_summaries",
                "description": "Search across lecture summaries, executive overviews, key takeaways, and syllabus outlines in this course.",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "query": {"type": "string", "description": "Topic or concept to search within course summaries"},
                        "top_k": {"type": "integer", "description": "Maximum number of summary sections to retrieve (default 6)"}
                    },
                    "required": ["query"]
                }
            }
        },
        {
            "type": "function",
            "function": {
                "name": "search_course_slides_and_materials",
                "description": "Search across professor slide decks, presentation bullet points, and uploaded course materials.",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "query": {"type": "string", "description": "Topic or keyword to find within slide decks"},
                        "top_k": {"type": "integer", "description": "Maximum number of slide excerpts to retrieve (default 6)"}
                    },
                    "required": ["query"]
                }
            }
        },
        {
            "type": "function",
            "function": {
                "name": "get_course_outline_and_lectures",
                "description": "Get the complete list of lectures in this course, their sequence, titles, and IDs.",
                "parameters": {
                    "type": "object",
                    "properties": {}
                }
            }
        },
        {
            "type": "function",
            "function": {
                "name": "get_course_reading_materials",
                "description": "Fetch course library items: professor slides, textbooks, and recommended reading materials.",
                "parameters": {
                    "type": "object",
                    "properties": {}
                }
            }
        }
    ]

    @staticmethod
    def _build_openai_compat_candidates(gemini_key: str, groq_key: str) -> List[Dict[str, str]]:
        """Build ordered Gemini/Groq OpenAI-compatible chat completion candidate specs."""
        candidates: List[Dict[str, str]] = []
        if gemini_key:
            for gem_m, gem_disp in [
                ("gemini-3.8-flash", "Gemini 3.8 Flash"),
                ("gemini-flash-lite-latest", "Gemini Flash Lite Latest"),
                ("gemini-3.5-flash-lite", "Gemini 3.5 Flash Lite"),
            ]:
                candidates.append({
                    "endpoint": "https://generativelanguage.googleapis.com/v1beta/openai/chat/completions",
                    "auth_header": f"Bearer {gemini_key}",
                    "model_name": gem_m,
                    "display": f"{gem_disp} (OpenAI API)",
                })
        if groq_key:
            for groq_m, groq_disp in [
                ("openai/gpt-oss-120b", "Groq GPT-OSS 120B"),
                ("qwen/qwen3.8-27b", "Groq Qwen 3.8 27B"),
                ("openai/gpt-oss-20b", "Groq GPT-OSS 20B"),
            ]:
                candidates.append({
                    "endpoint": "https://api.groq.com/openai/v1/chat/completions",
                    "auth_header": f"Bearer {groq_key}",
                    "model_name": groq_m,
                    "display": groq_disp,
                })
        return candidates

    @staticmethod
    def _format_cross_lecture_matches(
        matches: List[Dict[str, Any]],
        top_k: int,
        citations: List[Dict[str, Any]],
    ) -> str:
        """Append standardized cross-lecture citations and serialize tool result JSON."""
        out: List[Dict[str, Any]] = []
        for item in matches[:top_k]:
            st = item.get("timestamp", "00:00")
            txt = item.get("text", "")
            vid_item = item.get("video_id", "")
            title_item = item.get("video_title", "Lecture")
            citations.append({
                "video_id": vid_item,
                "video_title": title_item,
                "timestamp": st,
                "end_time": st,
                "text": f"[{title_item}] {txt[:120]}...",
                "cross_lecture": True,
            })
            out.append({
                "video_id": vid_item,
                "lecture_title": title_item,
                "timestamp": f"[{st}]",
                "text": txt,
            })
        return json.dumps(out)

    def execute_tool(
        self,
        tool_name: str,
        arguments: Dict[str, Any],
        target_video_id: str,
        lecture_title: str
    ) -> Tuple[str, List[Dict[str, Any]], List[Dict[str, Any]]]:
        """Execute agent tool calls."""
        citations = []
        web_sources = []
        vid_cache = target_video_id.strip() if target_video_id and target_video_id != "active" else str(arguments.get("video_id", "")).strip()

        if redis_cache and vid_cache and tool_name in ("get_lecture_outline", "get_transcript_window", "search_transcript"):
            cached_pkg_str = redis_cache.get_tool(vid_cache, tool_name, arguments)
            if cached_pkg_str:
                try:
                    pkg = json.loads(cached_pkg_str)
                    return pkg.get("result", ""), pkg.get("citations", []), pkg.get("web_sources", [])
                except Exception:
                    pass

        if tool_name == "get_lecture_outline":
            vid = vid_cache or target_video_id or getattr(self, "video_id", "")
            if vid == "active":
                vid = getattr(self, "video_id", "")

            saved = None
            if vid:
                try:
                    from backend.database import db_manager
                    saved = db_manager.get_saved_video(vid)
                except Exception as e:
                    print(f"⚠️ [get_lecture_outline] DB lookup notice: {e}")

            sections = (saved.get("summarySections") or saved.get("summary_sections") or []) if saved else []
            formatted = []
            if sections:
                for sec in sections:
                    title = sec.get("title", "")
                    points = sec.get("points", [])
                    ts_match = re.search(r"\[(\d{1,2}:\d{2}(?::\d{2})?)(?:\s*-\s*(\d{1,2}:\d{2}(?::\d{2})?))?\]", title)
                    start_t = ts_match.group(1) if ts_match else "00:00"
                    end_t = ts_match.group(2) if (ts_match and ts_match.group(2)) else start_t

                    clean_title = re.sub(r"\[.*?\]", "", title).strip()
                    citations.append({"timestamp": start_t, "end_time": end_t, "text": f"Topic: {clean_title}"})
                    formatted.append({
                        "chapter": clean_title,
                        "timestamp": f"{start_t} - {end_t}",
                        "core_concepts": points
                    })
            else:
                # Fallback to transcript cues if summarySections are absent
                target_cues = []
                if saved and saved.get("cues"):
                    target_cues = saved["cues"]
                elif getattr(self, "cues", None):
                    target_cues = self.cues

                if target_cues:
                    total_c = len(target_cues)
                    num_chapters = min(6, max(3, total_c // 15))
                    chunk_sz = max(1, total_c // num_chapters)
                    for i in range(0, total_c, chunk_sz):
                        chapter_cues = target_cues[i : i + chunk_sz]
                        if not chapter_cues:
                            continue
                        st = chapter_cues[0].get("time", "00:00")
                        et = chapter_cues[-1].get("time", st)
                        sample_pts = [
                            c.get("text", "").strip()
                            for c in chapter_cues[::max(1, len(chapter_cues) // 3)]
                            if c.get("text") and len(c.get("text", "").strip()) > 15
                        ][:3]
                        if not sample_pts:
                            sample_pts = [c.get("text", "") for c in chapter_cues[:2] if c.get("text")]
                        chapter_title = f"Topic Section {len(formatted) + 1}"
                        citations.append({"timestamp": st, "end_time": et, "text": f"Section: {chapter_title}"})
                        formatted.append({
                            "chapter": chapter_title,
                            "timestamp": f"{st} - {et}",
                            "core_concepts": sample_pts
                        })
                else:
                    formatted.append({
                        "chapter": f"Overview of {lecture_title}",
                        "timestamp": "00:00",
                        "core_concepts": [f"Core concepts, definitions, and derivations presented in {lecture_title}."]
                    })
                    citations.append({"timestamp": "00:00", "end_time": "00:00", "text": f"Overview: {lecture_title}"})

            return json.dumps(formatted), citations, web_sources

        elif tool_name == "search_transcript":
            query = str(arguments.get("query", "")).strip()
            top_k = int(arguments.get("top_k", 5))
            vid = vid_cache or target_video_id or getattr(self, "video_id", "")
            if vid == "active":
                vid = getattr(self, "video_id", "")

            pinecone_matches = []
            if self.index and vid:
                try:
                    emb = self._generate_embedding(query)
                    kwargs = {
                        "vector": emb,
                        "top_k": top_k,
                        "namespace": self.namespace,
                        "include_metadata": True,
                        "filter": {"video_id": {"$eq": vid}}
                    }
                    res = self.index.query(**kwargs)
                    if res and res.matches:
                        for m in res.matches:
                            if m and m.metadata:
                                pinecone_matches.append(m.metadata)
                except Exception:
                    pass

            algolia_matches = []
            if vid:
                try:
                    from backend.algolia_service import algolia_service
                    hits = algolia_service.search(query, video_id=vid, limit=top_k)
                    for h in hits:
                        algolia_matches.append({
                            "video_id": vid,
                            "start_time": h.get("timestamp", "00:00"),
                            "end_time": h.get("timestamp", "00:00"),
                            "text": h.get("text", "")
                        })
                except Exception:
                    pass

            ranked = [s for s in [pinecone_matches, algolia_matches] if s]
            combined = self.reciprocal_rank_fusion(ranked, k=60)[:top_k] if ranked else []

            # Fallback to transcript cues if vector & sparse return zero hits
            if not combined and vid:
                target_cues = []
                try:
                    from backend.database import db_manager
                    saved = db_manager.get_saved_video(vid)
                    if saved and saved.get("cues"):
                        target_cues = saved["cues"]
                except Exception:
                    pass
                if not target_cues and getattr(self, "cues", None):
                    target_cues = self.cues

                if target_cues:
                    STOP_WORDS = {
                        "what", "are", "the", "and", "is", "of", "to", "in", "a", "an", "for", "on",
                        "with", "as", "by", "at", "from", "it", "this", "that", "how", "why", "can",
                        "you", "tell", "me", "about", "give", "please", "do", "does", "did", "we",
                        "i", "our", "my", "your", "their", "there", "then", "so", "some"
                    }
                    q_words = [w for w in re.findall(r"\w+", query.lower()) if w not in STOP_WORDS]
                    scored_cues = []
                    for c in target_cues:
                        txt = c.get("text", "")
                        if not txt:
                            continue
                        score = sum(1 for w in q_words if w in txt.lower()) if q_words else 0
                        if score > 0:
                            scored_cues.append((score, c))

                    if scored_cues:
                        scored_cues.sort(key=lambda x: x[0], reverse=True)
                        for _, c in scored_cues[:top_k]:
                            combined.append({
                                "start_time": c.get("time", "00:00"),
                                "end_time": c.get("time", "00:00"),
                                "text": c.get("text", "")
                            })
                    elif self.is_holistic_query(query):
                        step = max(1, len(target_cues) // top_k)
                        for c in target_cues[::step][:top_k]:
                            combined.append({
                                "start_time": c.get("time", "00:00"),
                                "end_time": c.get("time", "00:00"),
                                "text": c.get("text", "")
                            })

            out = []
            for item in combined:
                st = item.get("start_time", "00:00")
                txt = item.get("text", "")
                citations.append({"timestamp": st, "end_time": item.get("end_time", st), "text": txt[:120] + "..."})
                out.append({"timestamp": f"[{st}]", "text": txt})
            return json.dumps(out), citations, web_sources

        elif tool_name == "get_transcript_window":
            st = str(arguments.get("start_time", "00:00")).strip()
            et = str(arguments.get("end_time", "00:00")).strip()
            vid = vid_cache or target_video_id or getattr(self, "video_id", "")
            if vid == "active":
                vid = getattr(self, "video_id", "")

            st_sec = self._parse_timestamp(st)
            et_sec = self._parse_timestamp(et)
            cues = []
            if vid:
                try:
                    from backend.database import db_manager
                    saved = db_manager.get_saved_video(vid)
                    cues = saved.get("cues", []) if saved else []
                except Exception:
                    pass
            if not cues and getattr(self, "cues", None):
                cues = self.cues

            window = [c for c in cues if st_sec <= self._parse_timestamp(c.get("time", "00:00")) <= et_sec]
            if not window:
                raise ValueError(f"No transcript cues found within time window [{st} - {et}].")

            dialogue = " ".join([f"[{c.get('time', '00:00')}] {c.get('text', '')}" for c in window])
            citations.append({"timestamp": st, "end_time": et, "text": dialogue[:120] + "..."})
            return json.dumps({"start_time": st, "end_time": et, "transcript": dialogue}), citations, web_sources

        elif tool_name == "search_course_lectures":
            query = str(arguments.get("query", "")).strip()
            top_k = int(arguments.get("top_k", 5))
            current_vid = vid_cache

            # 1. Determine the course name for this lecture
            course_name = ""
            if current_vid and current_vid != "active":
                try:
                    from backend.database import db_manager, extract_course_name
                    saved = db_manager.get_saved_video(current_vid)
                    if saved:
                        course_name = saved.get("course_name") or extract_course_name(saved.get("title", ""))
                except Exception:
                    pass
            if not course_name and lecture_title:
                from backend.database import extract_course_name
                course_name = extract_course_name(lecture_title)

            # 2. Search Algolia across all lectures (without filtering to current_vid)
            course_matches = []
            try:
                from backend.algolia_service import algolia_service
                hits = algolia_service.search(query, video_id=None, limit=top_k * 4)
                for h in hits:
                    hit_vid = str(h.get("video_id", "")).strip()
                    if hit_vid and hit_vid != current_vid:
                        hit_title = h.get("video_title") or "Lecture"
                        hit_course = extract_course_name(hit_title)
                        if not course_name or hit_course.lower() == course_name.lower():
                            course_matches.append({
                                "video_id": hit_vid,
                                "video_title": hit_title,
                                "timestamp": h.get("timestamp", "00:00"),
                                "text": h.get("text", "")
                            })
            except Exception as e:
                print(f"⚠️ [Cross-Lecture Algolia Search Notice]: {e}")

            # 3. If Algolia has no hits, search PostgreSQL cross-lecture cues
            if not course_matches:
                try:
                    from backend.database import db_manager
                    conn = db_manager._get_connection()
                    with conn:
                        with conn.cursor() as cursor:
                            q_pattern = f"%{query}%"
                            cursor.execute("""
                                SELECT c.video_id, v.title as video_title, c.timestamp, c.text
                                FROM lecturescribe_transcript_cues c
                                JOIN lecturescribe_videos v ON c.video_id = v.video_id
                                WHERE c.video_id != %s
                                  AND c.text ILIKE %s
                                LIMIT %s;
                            """, (current_vid, q_pattern, top_k))
                            rows = cursor.fetchall() or []
                            for r in rows:
                                course_matches.append({
                                    "video_id": r["video_id"],
                                    "video_title": r.get("video_title") or "Lecture",
                                    "timestamp": r.get("timestamp") or "00:00",
                                    "text": r.get("text") or ""
                                })
                except Exception as e:
                    print(f"⚠️ [Cross-Lecture PostgreSQL Notice]: {e}")

            return self._format_cross_lecture_matches(course_matches, top_k, citations), citations, web_sources

        elif tool_name == "search_web_context":
            sq = str(arguments.get("search_query", "")).strip()
            from backend.web_search import search_web_for_context
            hits = search_web_for_context(sq, max_results=3)
            for h in hits:
                web_sources.append(h)
            return json.dumps(hits), citations, web_sources
        else:
            raise ValueError(f"Unknown tool '{tool_name}' requested.")

    def execute_course_tool(
        self,
        tool_name: str,
        arguments: Dict[str, Any],
        course_name: str,
        user_email: Optional[str] = None
    ) -> Tuple[str, List[Dict[str, Any]]]:
        """Execute tool calls scoped strictly to course knowledge (lectures, transcripts, outlines, readings)."""
        citations = []
        cname = (course_name or "").strip()

        if tool_name == "search_course_transcripts":
            query = str(arguments.get("query", "")).strip()
            top_k = int(arguments.get("top_k", 8))

            from backend.database import db_manager, extract_course_name
            course_details = db_manager.get_course_details(cname, user_email=user_email)
            lectures = course_details.get("lectures", []) if course_details else []
            video_ids = [str(l["video_id"]).strip() for l in lectures if l.get("video_id")]
            title_map = {str(l["video_id"]).strip(): l.get("title", "Lecture") for l in lectures if l.get("video_id")}

            course_matches = []
            seen_chunks = set()

            # 1. Algolia search across all lectures
            try:
                from backend.algolia_service import algolia_service
                hits = algolia_service.search(query, video_id=None, limit=top_k * 4)
                for h in hits:
                    hit_vid = str(h.get("video_id", "")).strip()
                    hit_title = h.get("video_title") or title_map.get(hit_vid) or "Lecture"
                    hit_course = extract_course_name(hit_title)
                    is_in_course = (hit_vid in video_ids) or (cname.lower() in hit_course.lower()) or (hit_course.lower() in cname.lower())
                    if is_in_course:
                        chunk_key = (hit_vid, h.get("timestamp", "00:00"))
                        if chunk_key not in seen_chunks:
                            seen_chunks.add(chunk_key)
                            course_matches.append({
                                "video_id": hit_vid,
                                "video_title": hit_title,
                                "timestamp": h.get("timestamp", "00:00"),
                                "text": h.get("text", "")
                            })
            except Exception as e:
                print(f"⚠️ [Course Tutor Algolia Search Notice]: {e}")

            # 2. PostgreSQL search across course cues if Algolia returns few
            if len(course_matches) < top_k:
                try:
                    conn = db_manager._get_connection()
                    with conn:
                        with conn.cursor() as cursor:
                            if video_ids:
                                cursor.execute("""
                                    SELECT c.video_id, v.title as video_title, c.timestamp, c.text
                                    FROM lecturescribe_transcript_cues c
                                    JOIN lecturescribe_videos v ON c.video_id = v.video_id
                                    WHERE c.video_id = ANY(%s)
                                      AND c.text ILIKE %s
                                    LIMIT %s;
                                """, (video_ids, f"%{query}%", top_k * 2))
                            else:
                                cursor.execute("""
                                    SELECT c.video_id, v.title as video_title, c.timestamp, c.text
                                    FROM lecturescribe_transcript_cues c
                                    JOIN lecturescribe_videos v ON c.video_id = v.video_id
                                    WHERE (LOWER(v.course_name) ILIKE %s OR v.title ILIKE %s)
                                      AND c.text ILIKE %s
                                    LIMIT %s;
                                """, (f"%{cname.lower()}%", f"%{cname}%", f"%{query}%", top_k * 2))
                            rows = cursor.fetchall() or []
                            for r in rows:
                                vid = str(r["video_id"]).strip()
                                ts = r.get("timestamp") or "00:00"
                                chunk_key = (vid, ts)
                                if chunk_key not in seen_chunks:
                                    seen_chunks.add(chunk_key)
                                    course_matches.append({
                                        "video_id": vid,
                                        "video_title": r.get("video_title") or title_map.get(vid) or "Lecture",
                                        "timestamp": ts,
                                        "text": r.get("text", "")
                                    })
                except Exception as pg_err:
                    print(f"⚠️ [Course Tutor PostgreSQL Cues Search Notice]: {pg_err}")

            # 3. Memory cache fallback
            stop_words = {"analyze", "explain", "describe", "discuss", "what", "with", "from", "this", "that", "marks", "about", "your", "have", "does", "please", "compare", "contrast", "between", "versus"}
            keywords = [w.lower() for w in re.findall(r'[a-zA-Z0-9_-]{3,}', query) if w.lower() not in stop_words]

            if len(course_matches) < top_k:
                for vid, mem_item in getattr(db_manager, "_memory_cache", {}).items():
                    if isinstance(mem_item, dict):
                        v_course = mem_item.get("course_name") or ""
                        v_title = mem_item.get("title") or title_map.get(vid) or "Lecture"
                        is_match = (
                            (cname.lower() in v_course.lower() or v_course.lower() in cname.lower() or vid in video_ids or not video_ids)
                        )
                        if is_match:
                            for c in mem_item.get("cues") or []:
                                c_text = c.get("text") or ""
                                c_lower = c_text.lower()
                                matches_query = (query.lower() in c_lower) or any(kw in c_lower for kw in keywords[:5])
                                if matches_query:
                                    ts = c.get("timestamp") or "00:00"
                                    chunk_key = (vid, ts)
                                    if chunk_key not in seen_chunks:
                                        seen_chunks.add(chunk_key)
                                        course_matches.append({
                                            "video_id": vid,
                                            "video_title": v_title,
                                            "timestamp": ts,
                                            "text": c_text
                                        })
                                        if len(course_matches) >= top_k:
                                            break

            # Format results and generate citations
            return self._format_cross_lecture_matches(course_matches, top_k, citations), citations

        elif tool_name == "search_course_summaries":
            query = str(arguments.get("query", "")).strip().lower()
            top_k = int(arguments.get("top_k", 6))
            from backend.database import db_manager, extract_course_name, to_course_slug
            course_details = db_manager.get_course_details(cname, user_email=user_email)
            lectures = course_details.get("lectures", []) if course_details else []
            video_ids = [str(l["video_id"]).strip() for l in lectures if l.get("video_id")]
            title_map = {str(l["video_id"]).strip(): l.get("title", "Lecture") for l in lectures if l.get("video_id")}

            summary_matches = []
            seen_summaries = set()

            # 1. Search PostgreSQL lecturescribe_lecture_summaries
            try:
                conn = db_manager._get_connection()
                with conn:
                    with conn.cursor() as cursor:
                        if video_ids:
                            cursor.execute("""
                                SELECT s.video_id, v.title as video_title, s.summary_type, s.markdown_text, s.sections_json
                                FROM lecturescribe_lecture_summaries s
                                JOIN lecturescribe_videos v ON s.video_id = v.video_id
                                WHERE s.video_id = ANY(%s)
                                  AND (s.markdown_text ILIKE %s OR s.sections_json::text ILIKE %s)
                                LIMIT %s;
                            """, (video_ids, f"%{query}%", f"%{query}%", top_k * 2))
                        else:
                            cursor.execute("""
                                SELECT s.video_id, v.title as video_title, s.summary_type, s.markdown_text, s.sections_json
                                FROM lecturescribe_lecture_summaries s
                                JOIN lecturescribe_videos v ON s.video_id = v.video_id
                                WHERE (LOWER(v.course_name) ILIKE %s OR v.title ILIKE %s)
                                  AND (s.markdown_text ILIKE %s OR s.sections_json::text ILIKE %s)
                                LIMIT %s;
                            """, (f"%{cname.lower()}%", f"%{cname}%", f"%{query}%", f"%{query}%", top_k * 2))
                        rows = cursor.fetchall() or []
                        for r in rows:
                            vid = str(r["video_id"]).strip()
                            vtitle = r.get("video_title") or title_map.get(vid) or "Lecture"
                            md = r.get("markdown_text") or ""
                            paragraphs = [p.strip() for p in md.split("\n\n") if p.strip()]
                            matched_p = [p for p in paragraphs if query in p.lower()]
                            text_snippet = "\n\n".join(matched_p[:2]) if matched_p else md[:600]
                            if (vid, "summary") not in seen_summaries:
                                seen_summaries.add((vid, "summary"))
                                summary_matches.append({
                                    "video_id": vid,
                                    "lecture_title": vtitle,
                                    "source": "Lecture Summary",
                                    "text": text_snippet
                                })
            except Exception as e_sum:
                print(f"⚠️ [Course Tutor Summary Search Notice]: {e_sum}")

            # 2. Check memory cache summaries
            if len(summary_matches) < top_k:
                stop_words = {"analyze", "explain", "describe", "discuss", "what", "with", "from", "this", "that", "marks", "about", "your", "have", "does", "please", "compare", "contrast", "between", "versus"}
                keywords = [w.lower() for w in re.findall(r'[a-zA-Z0-9_-]{3,}', query) if w.lower() not in stop_words]
                for vid, mem_item in getattr(db_manager, "_memory_cache", {}).items():
                    if isinstance(mem_item, dict):
                        v_course = mem_item.get("course_name") or ""
                        if cname.lower() in v_course.lower() or v_course.lower() in cname.lower() or vid in video_ids or not video_ids:
                            vtitle = mem_item.get("title") or title_map.get(vid) or "Lecture"
                            md = mem_item.get("summaryMarkdown") or ""
                            md_lower = md.lower()
                            matches_sum = (query in md_lower or not query) or any(kw in md_lower for kw in keywords[:5])
                            if matches_sum and (vid, "summary") not in seen_summaries:
                                seen_summaries.add((vid, "summary"))
                                summary_matches.append({
                                    "video_id": vid,
                                    "lecture_title": vtitle,
                                    "source": "Lecture Summary",
                                    "text": md[:600]
                                })

            # Format citations
            out = []
            for item in summary_matches[:top_k]:
                vid_item = item["video_id"]
                title_item = item["lecture_title"]
                txt = item["text"]
                citations.append({
                    "video_id": vid_item,
                    "video_title": title_item,
                    "timestamp": "Summary",
                    "text": f"[{title_item} · Summary] {txt[:120]}...",
                    "cross_lecture": True
                })
                out.append({
                    "video_id": vid_item,
                    "lecture_title": title_item,
                    "section": "Summary / Key Takeaways",
                    "text": txt
                })
            return json.dumps(out), citations

        elif tool_name == "search_course_slides_and_materials":
            query = str(arguments.get("query", "")).strip().lower()
            top_k = int(arguments.get("top_k", 6))
            from backend.database import db_manager
            from backend.slide_parser import parse_slide_document
            from backend.gcs_storage import gcs_storage_service

            resources = db_manager.get_course_resources(cname) or []
            slide_matches = []

            for res in resources:
                ftype = (res.get("file_type") or "").lower()
                fname = res.get("filename") or ""
                blob_name = res.get("blob_name") or ""
                title_res = res.get("title") or fname

                # If resource title or filename matches directly
                if query in title_res.lower() or query in fname.lower():
                    slide_matches.append({
                        "resource_id": res.get("id"),
                        "title": title_res,
                        "slide_number": 1,
                        "text": f"Course Resource: {title_res} ({ftype})"
                    })

                # If slide/doc format and blob exists, inspect slides
                if blob_name and ftype in ["pdf", "pptx", "ppt"]:
                    try:
                        slide_bytes = gcs_storage_service.get_blob_bytes(blob_name)
                        if slide_bytes:
                            parsed_slides = parse_slide_document(slide_bytes, filename=fname)
                            for s in parsed_slides:
                                s_text = s.get("text", "")
                                s_title = s.get("title", "")
                                s_notes = s.get("notes", "")
                                if query in s_text.lower() or query in s_title.lower() or query in s_notes.lower():
                                    slide_matches.append({
                                        "resource_id": res.get("id"),
                                        "title": title_res,
                                        "slide_number": s.get("slide_number", 1),
                                        "text": f"Slide {s.get('slide_number')}: {s_title}\n{s_text[:400]}"
                                    })
                                    if len(slide_matches) >= top_k:
                                        break
                    except Exception as e_slide:
                        print(f"⚠️ [Course Tutor Slide Search Notice]: {e_slide}")

                if len(slide_matches) >= top_k:
                    break

            out = []
            for item in slide_matches[:top_k]:
                t_item = item["title"]
                sl_num = item.get("slide_number", 1)
                txt = item["text"]
                citations.append({
                    "video_id": f"slide-{item.get('resource_id')}",
                    "video_title": f"{t_item} (Slide {sl_num})",
                    "timestamp": f"Slide {sl_num}",
                    "text": f"[{t_item} · Slide {sl_num}] {txt[:120]}...",
                    "cross_lecture": True
                })
                out.append({
                    "deck_title": t_item,
                    "slide_number": sl_num,
                    "text": txt
                })
            return json.dumps(out), citations

        elif tool_name == "get_course_outline_and_lectures":
            from backend.database import db_manager
            course_details = db_manager.get_course_details(cname, user_email=user_email)
            lectures = course_details.get("lectures", []) if course_details else []
            out_lectures = [
                {
                    "lecture_index": i + 1,
                    "video_id": l.get("video_id"),
                    "title": l.get("title", "Lecture")
                }
                for i, l in enumerate(lectures)
            ]
            return json.dumps({"course_name": cname, "total_lectures": len(out_lectures), "lectures": out_lectures}), citations

        elif tool_name == "get_course_reading_materials":
            from backend.database import db_manager
            resources = db_manager.get_course_resources(cname) or []
            readings = db_manager.get_course_readings(cname) or []
            return json.dumps({
                "course_name": cname,
                "slides_and_materials": [{"title": r.get("title"), "category": r.get("category")} for r in resources],
                "recommended_books_and_readings": [{"title": b.get("title"), "author": b.get("author"), "category": b.get("category")} for b in readings]
            }), citations

        else:
            raise ValueError(f"Unknown course tool '{tool_name}' requested.")

    def query_rag(
        self,
        query: str,
        video_id: Optional[str] = None,
        video_title: Optional[str] = None,
        cues: Optional[List[Dict[str, Any]]] = None,
        top_k: int = 10,
        enable_web_search: bool = True,
        chat_history: Optional[List[Dict[str, Any]]] = None,
        get_user_email: Optional[str] = None,
        user_email: Optional[str] = None,
        enforce_regenerate: bool = False
    ) -> Dict[str, Any]:
        """Unified Agentic RAG Execution."""
        import requests
        target_video_id = str(video_id).strip() if video_id else ""
        if not video_title and target_video_id and target_video_id != "active":
            try:
                from backend.database import db_manager
                saved = db_manager.get_saved_video(target_video_id)
                if saved and saved.get("title"):
                    video_title = saved["title"]
            except Exception:
                pass
        lecture_title = video_title or (self.video_title if self.video_id == target_video_id else "") or "Active Lecture"

        # Sync singleton state to target video if switching lectures
        if target_video_id and target_video_id != "active" and target_video_id != self.video_id:
            target_cues = cues
            if not target_cues:
                try:
                    from backend.database import db_manager
                    saved = db_manager.get_saved_video(target_video_id)
                    if saved and saved.get("cues"):
                        target_cues = saved["cues"]
                except Exception:
                    pass
            if target_cues:
                self.ingest_transcript(target_video_id, lecture_title, target_cues, upsert=False)
        elif cues:
            self.cues = list(cues)

        is_holistic = self.is_holistic_query(query)
        pre_outline_json = ""
        pre_outline_citations = []
        if is_holistic:
            try:
                out_res, out_cit, _ = self.execute_tool(
                    "get_lecture_outline",
                    {"video_id": target_video_id},
                    target_video_id,
                    lecture_title
                )
                if out_res and out_res != "[]":
                    pre_outline_json = out_res
                    pre_outline_citations = out_cit
            except Exception as e_out:
                print(f"⚠️ [Pre-fetch Outline Notice] {e_out}")

        gemini_key = os.getenv("GEMINI_API_KEY", "")
        groq_key = os.getenv("GROQ_API_KEY", "")

        candidates = self._build_openai_compat_candidates(gemini_key, groq_key)

        if not candidates:
            raise RuntimeError("No active LLM keys (GROQ_API_KEY or GEMINI_API_KEY) found.")

        active_tools = self.AGENT_TOOLS if enable_web_search else [
            t for t in self.AGENT_TOOLS if t["function"]["name"] != "search_web_context"
        ]

        web_instruction = (
            "2. THREE-TIER WATERFALL PROTOCOL (Strict Non-Hallucination & Mandatory Citations):\n"
            "   - Tier 1 (Current Lecture): Always search the current lecture first using 'search_transcript' or 'get_lecture_outline'. For questions asking for core concepts, key definitions, outline, summary, or main equations, prioritize 'get_lecture_outline'. Ground statements with exact [MM:SS] timestamps inline.\n"
            "   - Tier 2 (Course-Wide Cross-Lecture Search): If a specific concept or topic is not found in the current lecture (e.g., student asks about an earlier or different session like ELIZA in Session 3), you MUST call 'search_course_lectures' to check if another lecture in this course discusses it. If found in another lecture, explicitly state: 'This concept was not discussed in this lecture, but was covered by the professor in [Lecture Title] at [MM:SS]', and cite that lecture with its timestamp.\n"
            "   - Citation Formatting: Always cite lectures with clear natural titles and timestamps (e.g., in **[Lecture Title]** at **[MM:SS]**). NEVER leak internal tool names or raw bracketed function tokens like '【search_course_lectures】' in your output.\n"
            "   - Tier 3 (Academic Foundations & Web Search): Only if a specific requested concept is absent from all lectures in this course, call 'search_web_context' to retrieve verified external academic sources. Synthesize a clear, direct, and rigorous academic answer using the retrieved web snippets and grounded academic knowledge. Explicitly state the course boundary notice: '⚠️ **Course Boundary Notice**: This topic is not covered in this lecture or course syllabus. Grounded in standard academic literature:'. You MUST summarize the findings and cite the source URLs using clean markdown links: [Source Name / Domain](URL). NEVER output raw JSON dictionaries, stringified objects, or bracketed function tokens like '【\"Web Result...\", \"url\": \"...\"】'. NEVER use Tier 3 or Course Boundary Notices for questions asking for the current lecture's own core concepts, definitions, summary, or outline.\n"
            "   - STRICT NON-HALLUCINATION RULE: Never invent timestamps. Never claim a topic was taught in a lecture if it was not. Always provide citations for claims."
            if enable_web_search else
            "2. TWO-TIER WATERFALL PROTOCOL:\n"
            "   - Tier 1: Search current lecture using 'search_transcript' or 'get_lecture_outline' and cite [MM:SS].\n"
            "   - Tier 2: If absent, call 'search_course_lectures' to check other course lectures. If found, cite that lecture.\n"
            "   - Citation Formatting: Always cite lectures with clear natural titles and timestamps (e.g., in **[Lecture Title]** at **[MM:SS]**). NEVER leak internal tool names or raw bracketed function tokens like '【search_course_lectures】' in your output.\n"
            "   - If absent from the course entirely, provide the grounded academic definition with: '⚠️ **Course Boundary Notice**: This topic is not covered in your course lectures. Grounded in standard academic foundations:'. NEVER use Course Boundary Notices for questions asking for the current lecture's own core concepts, definitions, or outline."
        )

        system_prompt = (
            f"You are an Academic AI Tutor for lecture: '{lecture_title}'.\n"
            "You are helpful, precise, non-hallucinatory, and academically rigorous.\n"
            "Always format mathematical and scientific formulas using standard LaTeX notation: "
            "use single dollar signs for inline formulas like $E=mc^2$ or $\\sigma(z)$, and double dollar signs for standalone block equations like $$\\text{MSE} = \\frac{1}{n} \\sum_{i=1}^{n} (y_i - \\hat{y}_i)^2$$. "
            "Always use `_` for subscripts (for example, $\\hat{\\beta}_{1}$), never `*`; wrap every equation in the appropriate dollar-sign delimiters and do not put display equations inside square brackets. "
            "When using math expressions inside markdown tables, never use raw unescaped pipe `|` characters (e.g. use `\\mid` or `\\vert` in set-builder notation like `\\{ x \\mid P(x) \\}`).\n"
            f"{web_instruction}"
        )

        last_error = None
        for prov in candidates:
            endpoint = prov["endpoint"]
            auth_header = prov["auth_header"]
            model_name = prov["model_name"]
            display_model = prov["display"]

            print(f"🤖 [Agentic RAG] Initializing query: '{query}' using {display_model}")
            messages = [{"role": "system", "content": system_prompt}]
            if pre_outline_json:
                messages.append({
                    "role": "system",
                    "content": (
                        f"Structured lecture outline, chapters, and core concepts for '{lecture_title}':\n"
                        f"{pre_outline_json}\n\n"
                        "CORE CONCEPTS & DEFINITIONS INSTRUCTION:\n"
                        "The student is asking for the core concepts, definitions, or overarching overview taught in this active lecture. "
                        "Synthesize the core concepts and definitions directly from the lecture outline and transcript cues. "
                        "Ground every concept in the lecture with inline [MM:SS] timestamps and standard LaTeX math notation ($...$ and $$...$$). "
                        "DO NOT issue a Course Boundary Notice or claim this topic is not covered in this lecture."
                    )
                })

            # Append conversational context if available
            if chat_history:
                prior_history = (
                    chat_history[:-1]
                    if (chat_history and chat_history[-1].get("sender") in ("user", "student") and (chat_history[-1].get("text") or "").strip() == query.strip())
                    else chat_history
                )
                for h in prior_history[-6:]:
                    r = "assistant" if h.get("sender") in ("bot", "assistant") else "user"
                    txt = (h.get("text") or "").strip()
                    if txt:
                        messages.append({"role": r, "content": txt})

            messages.append({"role": "user", "content": f"Student Request: {query}"})

            all_citations = list(pre_outline_citations)
            all_web_sources = []
            max_steps = 3
            current_step = 0
            final_answer = ""
            headers = {"Authorization": auth_header, "Content-Type": "application/json"}

            try:
                if enforce_regenerate and not is_holistic:
                    try:
                        print("🧭 [Regenerate Enforcement] Forcing Level 2 (course-wide) check: search_course_lectures")
                        lvl2_has_hits = False
                        lvl2_res, lvl2_cit, _lvl2_web = self.execute_tool(
                            "search_course_lectures",
                            {"query": query, "top_k": max(5, min(12, top_k * 2))},
                            target_video_id,
                            lecture_title
                        )
                        if lvl2_cit:
                            lvl2_has_hits = True
                            all_citations.extend(lvl2_cit)
                            messages.insert(1, {
                                "role": "system",
                                "content": (
                                    "Level 2 course-wide search results (JSON). "
                                    "If the concept is not present in this lecture, you MUST use these results, "
                                    "state that it was not covered in this lecture, and cite the other lecture with [MM:SS]:\n"
                                    f"{lvl2_res}"
                                )
                            })
                        if (not lvl2_has_hits) and enable_web_search:
                            print("🧭 [Regenerate Enforcement] Level 2 had no hits. Triggering Level 3 (web) check: search_web_context")
                            lvl3_res, _lvl3_cit, lvl3_web = self.execute_tool(
                                "search_web_context",
                                {"search_query": query},
                                target_video_id,
                                lecture_title
                            )
                            if lvl3_web:
                                all_web_sources.extend(lvl3_web)
                                messages.insert(1, {
                                    "role": "system",
                                    "content": (
                                        "Level 3 web context results (JSON). "
                                        "If the topic is not covered in this lecture or course, you MUST begin with the Course Boundary Notice "
                                        "and cite URLs from these sources:\n"
                                        f"{lvl3_res}"
                                    )
                                })
                    except Exception as e_lvl2:
                        print(f"⚠️ [Regenerate Enforcement Notice] Level 2 search failed: {e_lvl2}")
                        if enable_web_search:
                            try:
                                print("🧭 [Regenerate Enforcement] Level 2 failed. Triggering Level 3 (web) check: search_web_context")
                                lvl3_res, _lvl3_cit, lvl3_web = self.execute_tool(
                                    "search_web_context",
                                    {"search_query": query},
                                    target_video_id,
                                    lecture_title
                                )
                                if lvl3_web:
                                    all_web_sources.extend(lvl3_web)
                                    messages.insert(1, {
                                        "role": "system",
                                        "content": (
                                            "Level 3 web context results (JSON). "
                                            "If the topic is not covered in this lecture or course, you MUST begin with the Course Boundary Notice "
                                            "and cite URLs from these sources:\n"
                                            f"{lvl3_res}"
                                        )
                                    })
                            except Exception as e_lvl3:
                                print(f"⚠️ [Regenerate Enforcement Notice] Level 3 search failed: {e_lvl3}")

                while current_step < max_steps:
                    current_step += 1
                    is_summary_query = is_holistic or any(k in query.lower() for k in ("summary", "study guide", "comprehensive"))
                    payload = {
                        "model": model_name,
                        "messages": messages,
                        "tools": active_tools,
                        "tool_choice": "auto",
                        "max_tokens": 4096 if is_summary_query else 1500,
                        "temperature": 0.3
                    }

                    resp = None
                    try:
                        for attempt in range(3):
                            resp = requests.post(endpoint, headers=headers, json=payload, timeout=60)
                            if resp.status_code in (429, 503):
                                backoff = (attempt + 1) * 2.0
                                print(f"⚠️ [{display_model} status {resp.status_code}] Backing off {backoff:.1f}s...")
                                time.sleep(backoff)
                                continue
                            break
                    except requests.exceptions.RequestException as net_err:
                        raise RuntimeError(f"Network error: {net_err}")

                    if resp is None or resp.status_code != 200:
                        status_val = resp.status_code if resp is not None else "N/A"
                        body_val = resp.text[:300] if resp is not None else "No response received"
                        raise RuntimeError(f"Agent API failed ({status_val}): {body_val}")

                    data = resp.json()
                    msg = data.get("choices", [{}])[0].get("message", {})
                    tool_calls = msg.get("tool_calls", []) or []
                    content_str = msg.get("content", "") or ""

                    if not tool_calls:
                        final_answer = content_str.strip()
                        break

                    messages.append({"role": "assistant", "content": content_str, "tool_calls": tool_calls})
                    for tc in tool_calls:
                        func_name = tc["function"]["name"]
                        raw_args = tc["function"]["arguments"]
                        args = json.loads(raw_args) if isinstance(raw_args, str) else raw_args
                        try:
                            tool_res, tool_cit, tool_web = self.execute_tool(func_name, args, target_video_id, lecture_title)
                            all_citations.extend(tool_cit)
                            all_web_sources.extend(tool_web)
                            messages.append({"role": "tool", "tool_call_id": tc["id"], "name": func_name, "content": tool_res})
                        except Exception as tool_err:
                            print(f"⚠️ [Tool Execution Error] {func_name} failed: {tool_err}")
                            messages.append({"role": "tool", "tool_call_id": tc["id"], "name": func_name, "content": json.dumps({"error": str(tool_err)})})

                if not final_answer:
                    # Autonomous Waterfall Tier 3: If no citations or web sources retrieved yet, trigger web search directly (only for specific absent topics, never for holistic lecture overview queries)
                    if enable_web_search and not all_web_sources and not all_citations and not is_holistic:
                        try:
                            from backend.web_search import search_web_for_context
                            hits = search_web_for_context(query, max_results=3)
                            for h in hits:
                                all_web_sources.append(h)
                            if hits:
                                web_summary = "\n".join(f"- {h['title']} ({h['url']}): {h['snippet']}" for h in hits)
                                messages.append({
                                    "role": "system",
                                    "content": f"External Web References retrieved for academic query:\n{web_summary}\n\nGround your answer using these external sources and begin with: '⚠️ **Course Boundary Notice**: This topic is not covered in this lecture. Grounded in standard academic literature:'."
                                })
                        except Exception as e_ws:
                            print(f"⚠️ [Autonomous Web Fallback Notice]: {e_ws}")

                    is_summary_query = is_holistic or any(k in query.lower() for k in ("summary", "study guide", "comprehensive", "recap", "overview"))
                    if is_holistic:
                        prompt_msg = (
                            f"Please synthesize a clear, comprehensive breakdown of the core concepts, fundamental definitions, and key takeaways taught in '{lecture_title}':\n"
                            "- Group the concepts logically or chronologically by chapter/topic with clear markdown headings.\n"
                            "- Define each core concept and term thoroughly, explaining how the professor develops it.\n"
                            "- Format all mathematical formulas and equations using standard LaTeX notation ($...$ for inline, $$...$$ for standalone blocks).\n"
                            "- Ground each core concept with inline [MM:SS] timestamps where it was taught in the lecture.\n"
                            "- DO NOT include conversational preamble (e.g. 'Sure! Here are...'). Start directly with the concepts.\n"
                            "- NEVER output a Course Boundary Notice for this lecture overview query."
                        )
                    elif is_summary_query:
                        prompt_msg = (
                            "Please synthesize an exhaustive, comprehensive academic study guide following the official LectureScribe template:\n"
                            "- Start directly with '# Executive Summary: [Lecture Title]'.\n"
                            "- Break down the lecture chronologically into chapters using '## [Chapter Number]. [Chapter Title] [[Start Time] - [End Time]]'.\n"
                            "- Under each chapter, explain the core concepts in detail with LaTeX math ($...$ and $$...$$) and inline [MM:SS] timestamps.\n"
                            "- Include bulleted key takeaways.\n"
                            "- NEVER include conversational preamble (e.g., do NOT write 'Based on the lecture outline...', 'Here is a 10-minute read summary...', etc.).\n"
                            "- NEVER mention internal Video IDs or metadata in the text.\n"
                            "- Always refer to the lecturer as 'the professor', never 'the instructor'.\n"
                            "- End directly after the final chapter without generic clichés (e.g., avoid 'Overall, the lecture provides...')."
                        )
                    else:
                        prompt_msg = "Please synthesize a final, clear academic answer to the original question using the information retrieved above."

                    messages.append({
                        "role": "user",
                        "content": prompt_msg
                    })
                    payload = {
                        "model": model_name,
                        "messages": messages,
                        "tools": active_tools,
                        "tool_choice": "none",
                        "max_tokens": 4096 if is_summary_query else 1500,
                        "temperature": 0.2 if is_summary_query else 0.3
                    }
                    r = requests.post(endpoint, headers=headers, json=payload, timeout=60)
                    if r.status_code == 200:
                        final_answer = r.json().get("choices", [{}])[0].get("message", {}).get("content", "").strip()

                if not final_answer:
                    if is_holistic and pre_outline_json:
                        try:
                            parsed_outline = json.loads(pre_outline_json)
                            lines = [f"# Core Concepts and Definitions: {lecture_title}\n"]
                            for ch in parsed_outline:
                                chapter_name = ch.get("chapter", "Overview")
                                ts = ch.get("timestamp", "00:00")
                                lines.append(f"### {chapter_name} [{ts}]")
                                for pt in ch.get("core_concepts", []):
                                    lines.append(f"- {pt}")
                                lines.append("")
                            final_answer = "\n".join(lines).strip()
                        except Exception:
                            pass
                    if not final_answer:
                        final_answer = f"⚠️ **Course Boundary Notice**: The topic '{query}' is not covered in '{lecture_title}'. Please verify the concept or check other course lectures."

                filtered_citations = self._filter_and_deduplicate_citations(
                    citations=all_citations,
                    answer=final_answer,
                    target_video_id=target_video_id
                )

                # Deduplicate web sources by URL
                unique_web_sources = []
                seen_urls = set()
                for ws in all_web_sources:
                    url = ws.get("url", "").strip()
                    if url and url not in seen_urls:
                        seen_urls.add(url)
                        unique_web_sources.append(ws)

                return {
                    "answer": final_answer,
                    "citations": filtered_citations,
                    "web_sources": unique_web_sources,
                    "model": display_model,
                    "lecture_title": lecture_title,
                    "video_id": target_video_id
                }

            except Exception as pe:
                print(f"⚠️ [Agent Fallback] {display_model} failed ({pe}). Cascading...")
                last_error = pe
                continue

        raise RuntimeError(f"All unified LLM providers failed. Last error: {last_error}")

    def stream_rag(
        self,
        query: str,
        video_id: Optional[str] = None,
        video_title: Optional[str] = None,
        cues: Optional[List[Dict[str, Any]]] = None,
        top_k: int = 10,
        enable_web_search: bool = True,
        chat_history: Optional[List[Dict[str, Any]]] = None,
        user_email: Optional[str] = None,
        enforce_regenerate: bool = False
    ) -> Generator[str, None, None]:
        """
        Lecture-Level RAG with Real-Time SSE Token Streaming.
        Yields status updates, citations, streamed tokens, and done event.
        """
        import requests
        t_start = time.perf_counter()

        yield f"data: {json.dumps({'type': 'status', 'message': 'Searching lecture transcript...'})}\n\n"

        target_video_id = str(video_id).strip() if video_id else ""
        if not video_title and target_video_id and target_video_id != "active":
            try:
                from backend.database import db_manager
                saved = db_manager.get_saved_video(target_video_id)
                if saved and saved.get("title"):
                    video_title = saved["title"]
            except Exception:
                pass
        lecture_title = video_title or (self.video_title if self.video_id == target_video_id else "") or "Active Lecture"

        # Sync singleton state to target video if switching lectures
        if target_video_id and target_video_id != "active" and target_video_id != self.video_id:
            target_cues = cues
            if not target_cues:
                try:
                    from backend.database import db_manager
                    saved = db_manager.get_saved_video(target_video_id)
                    if saved and saved.get("cues"):
                        target_cues = saved["cues"]
                except Exception:
                    pass
            if target_cues:
                self.ingest_transcript(target_video_id, lecture_title, target_cues, upsert=False)
        elif cues:
            self.cues = list(cues)

        # Pre-fetch cues and outline
        is_holistic = self.is_holistic_query(query)
        pre_outline_json = ""
        pre_outline_citations = []
        if is_holistic:
            try:
                out_res, out_cit, _ = self.execute_tool(
                    "get_lecture_outline",
                    {"video_id": target_video_id},
                    target_video_id,
                    lecture_title
                )
                if out_res and out_res != "[]":
                    pre_outline_json = out_res
                    pre_outline_citations = out_cit
            except Exception as e_out:
                print(f"⚠️ [Stream RAG Outline Notice] {e_out}")

        # Search transcript cues
        search_res, search_cit = "", []
        try:
            search_res, search_cit, _ = self.execute_tool(
                "search_transcript",
                {"query": query, "top_k": top_k},
                target_video_id,
                lecture_title
            )
        except Exception as e_st:
            print(f"⚠️ [Stream RAG Search Notice] {e_st}")

        all_citations = list(pre_outline_citations)
        if search_cit:
            all_citations.extend(search_cit)

        # Yield early citations
        yield f"data: {json.dumps({'type': 'citations', 'citations': all_citations})}\n\n"
        yield f"data: {json.dumps({'type': 'status', 'message': 'Synthesizing grounded explanation...'})}\n\n"

        system_prompt = (
            f"You are an Academic AI Tutor for lecture: '{lecture_title}'.\n"
            "You are helpful, precise, non-hallucinatory, and academically rigorous.\n"
            "Always format mathematical and scientific formulas using standard LaTeX notation: "
            "use single dollar signs for inline formulas like $E=mc^2$ or $\\sigma(z)$, and double dollar signs for standalone block equations like $$\\text{MSE} = \\frac{1}{n} \\sum_{i=1}^{n} (y_i - \\hat{y}_i)^2$$. "
            "Always use `_` for subscripts (for example, $\\hat{\\beta}_{1}$), never `*`; wrap every equation in the appropriate dollar-sign delimiters and do not put display equations inside square brackets. "
            "Ground your explanations with [MM:SS] timestamps where relevant. Start directly with the answer."
        )

        messages = [{"role": "system", "content": system_prompt}]
        if pre_outline_json:
            messages.append({
                "role": "system",
                "content": f"Structured lecture outline for '{lecture_title}':\n{pre_outline_json}"
            })
        if search_res and search_res != "[]":
            messages.append({
                "role": "system",
                "content": f"Relevant lecture transcript segments for this query:\n{search_res}"
            })
        if chat_history:
            for h in chat_history[-6:]:
                r = "assistant" if h.get("sender") in ("bot", "assistant") else "user"
                txt = (h.get("text") or "").strip()
                if txt:
                    messages.append({"role": r, "content": txt})
        messages.append({"role": "user", "content": f"Student Request: {query}"})

        gemini_key = os.getenv("GEMINI_API_KEY", "")
        groq_key = os.getenv("GROQ_API_KEY", "")

        candidates = self._build_openai_compat_candidates(gemini_key, groq_key)

        stream_succeeded = False
        last_error = None
        accumulated_tokens = []
        chosen_model = ""

        for prov in candidates:
            endpoint = prov["endpoint"]
            auth_header = prov["auth_header"]
            model_name = prov["model_name"]
            display_model = prov["display"]
            headers = {"Authorization": auth_header, "Content-Type": "application/json"}
            payload = {
                "model": model_name,
                "messages": messages,
                "max_tokens": 2048,
                "temperature": 0.3,
                "stream": True
            }

            try:
                resp = requests.post(endpoint, headers=headers, json=payload, stream=True, timeout=60)
                if resp.status_code != 200:
                    last_error = f"{display_model} status {resp.status_code}"
                    continue

                for line in resp.iter_lines():
                    if not line:
                        continue
                    line_str = line.decode("utf-8") if isinstance(line, bytes) else line
                    line_str = line_str.strip()
                    if line_str.startswith("data: "):
                        data_part = line_str[6:].strip()
                        if data_part == "[DONE]":
                            break
                        try:
                            data_obj = json.loads(data_part)
                            delta = data_obj.get("choices", [{}])[0].get("delta", {}).get("content", "")
                            if delta:
                                accumulated_tokens.append(delta)
                                yield f"data: {json.dumps({'type': 'token', 'delta': delta})}\n\n"
                        except Exception:
                            continue

                full_text = "".join(accumulated_tokens).strip()
                if full_text:
                    stream_succeeded = True
                    chosen_model = display_model
                    elapsed_ms = max(1, int(round((time.perf_counter() - t_start) * 1000)))

                    filtered_citations = self._filter_and_deduplicate_citations(
                        citations=all_citations,
                        answer=full_text,
                        target_video_id=target_video_id
                    )

                    if target_video_id:
                        try:
                            from backend.database import db_manager
                            db_manager.save_chat_log(
                                video_id=target_video_id,
                                user_prompt=query,
                                ai_reply=full_text,
                                citations=filtered_citations,
                                user_email=user_email,
                                model=chosen_model,
                                response_time_ms=elapsed_ms
                            )
                        except Exception as dbe:
                            print(f"⚠️ [Lecture Tutor Stream Save Error]: {dbe}")

                    yield f"data: {json.dumps({'type': 'done', 'model': chosen_model, 'response_time_ms': elapsed_ms, 'citations': filtered_citations})}\n\n"
                    yield "data: [DONE]\n\n"
                    return

            except Exception as pe:
                last_error = pe
                print(f"⚠️ [Lecture Tutor Stream Candidate Error]: {display_model} ({pe})")
                continue

        # Fallback to sync query_rag
        if not stream_succeeded:
            try:
                sync_res = self.query_rag(
                    query=query,
                    video_id=video_id,
                    video_title=video_title,
                    cues=cues,
                    top_k=top_k,
                    enable_web_search=enable_web_search,
                    chat_history=chat_history,
                    user_email=user_email,
                    enforce_regenerate=enforce_regenerate
                )
                ans = sync_res.get("answer", "")
                cits = sync_res.get("citations", all_citations)
                mod = sync_res.get("model", "Academic Tutor")
                ms = sync_res.get("response_time_ms", max(1, int(round((time.perf_counter() - t_start) * 1000))))
                yield f"data: {json.dumps({'type': 'token', 'delta': ans})}\n\n"
                yield f"data: {json.dumps({'type': 'done', 'model': mod, 'response_time_ms': ms, 'citations': cits})}\n\n"
                yield "data: [DONE]\n\n"
            except Exception as fe:
                yield f"data: {json.dumps({'type': 'error', 'error': f'Failed to generate response: {last_error or fe}'})}\n\n"

    def query_course_rag(
        self,
        query: str,
        course_name: str,
        user_email: Optional[str] = None,
        chat_history: Optional[List[Dict[str, Any]]] = None
    ) -> Dict[str, Any]:
        """
        Course-Level RAG backed strictly by course knowledge.
        Coordinates multi-lecture transcript retrieval, course outline, materials, and citations.
        """
        import requests
        cname = (course_name or "").strip()
        if not cname:
            raise ValueError("course_name cannot be empty.")

        gemini_key = os.getenv("GEMINI_API_KEY", "")
        groq_key = os.getenv("GROQ_API_KEY", "")

        candidates = self._build_openai_compat_candidates(gemini_key, groq_key)

        if not candidates:
            raise RuntimeError("No active LLM keys (GROQ_API_KEY or GEMINI_API_KEY) found.")

        # Pre-fetch course transcript cues for query to prime model context
        pre_res, pre_cit = self.execute_course_tool(
            "search_course_transcripts",
            {"query": query, "top_k": 8},
            cname,
            user_email=user_email
        )

        # Pre-fetch course lecture summaries and core concepts
        sum_res, sum_cit = "", []
        try:
            sum_res, sum_cit = self.execute_course_tool(
                "search_course_summaries",
                {"query": query, "top_k": 4},
                cname,
                user_email=user_email
            )
        except Exception as e_sum:
            print(f"⚠️ [Course Tutor Pre-fetch Summaries Notice] {e_sum}")

        is_course_holistic = self.is_holistic_query(query)
        course_outline_res = ""
        course_outline_cit = []
        if is_course_holistic:
            try:
                course_outline_res, course_outline_cit = self.execute_course_tool(
                    "get_course_outline_and_lectures",
                    {},
                    cname,
                    user_email=user_email
                )
            except Exception as e_co:
                print(f"⚠️ [Course Outline Pre-fetch Notice] {e_co}")

        system_prompt = (
            f"You are the Academic AI Tutor for the course: '{cname}'.\n"
            "Your mission is to help students synthesize knowledge across all lectures in the course, "
            "master core concepts, compare topics across lectures, and prepare thoroughly for academic exams.\n\n"
            "Strict Instructions:\n"
            "1. Ground your answers strictly and directly in the course lecture transcripts, lecture summaries, and professor slides. "
            "When referencing or explaining a concept from a lecture, cite the source: "
            "e.g. `[Lecture Title · MM:SS]`, `[Lecture Title · Summary]`, or `[Deck Name · Slide X]`.\n"
            "2. When answering subjective, descriptive, or 10-mark exam questions, provide a comprehensive, academically structured answer with clear headings: "
            "Conceptual Definition & Foundations, Methodological Procedure / Design, Real-World Research Examples, and Threats to Validity / Limitations.\n"
            "3. Always format mathematical formulas and equations using standard LaTeX notation: "
            "single dollar signs for inline math ($...$) and double dollar signs ($$...$$) for standalone block equations. "
            "Always use `_` for subscripts (for example, $\\hat{\\beta}_{1}$), never `*`; wrap every equation in the appropriate dollar-sign delimiters and do not put display equations inside square brackets. "
            "When using math expressions inside markdown tables, never use raw unescaped pipe `|` characters (e.g. use `\\mid` or `\\vert` in set-builder notation like `\\{ x \\mid P(x) \\}`).\n"
            "4. If a student asks to compare topics, synthesize the similarities and differences across the lectures.\n"
            "5. If a concept was NOT covered in any lecture or material in this course, explicitly state that it was not covered in the course syllabus or lecture recordings. Do not generate or substitute external unverified information.\n"
            "6. Maintain an encouraging, academically rigorous, clear, and structured tone (use markdown sections and bullet points).\n"
            "7. NEVER output raw bracketed function tokens like '【search_course_transcripts】' or JSON objects."
        )

        active_tools = self.COURSE_AGENT_TOOLS

        last_error = None
        for prov in candidates:
            endpoint = prov["endpoint"]
            auth_header = prov["auth_header"]
            model_name = prov["model_name"]
            display_model = prov["display"]

            messages = [{"role": "system", "content": system_prompt}]

            if course_outline_res and course_outline_res != "[]":
                messages.append({
                    "role": "system",
                    "content": f"Complete Course Outline and Lecture List for '{cname}':\n{course_outline_res}"
                })

            # Inject pre-fetched course context
            if pre_res and pre_res != "[]":
                messages.append({
                    "role": "system",
                    "content": f"Relevant course lecture excerpts retrieved for this query:\n{pre_res}"
                })

            if sum_res and sum_res != "[]":
                messages.append({
                    "role": "system",
                    "content": f"Relevant course lecture summaries and core concepts:\n{sum_res}"
                })

            # Append recent chat history if available
            if chat_history:
                for h in chat_history[-6:]:
                    r = "assistant" if h.get("sender") == "bot" else "user"
                    txt = h.get("text", "")
                    if txt:
                        messages.append({"role": r, "content": txt})

            messages.append({"role": "user", "content": query})

            all_citations = list(pre_cit)
            if sum_cit:
                all_citations.extend(sum_cit)
            if course_outline_cit:
                all_citations.extend(course_outline_cit)
            max_steps = 3
            current_step = 0
            final_answer = ""
            headers = {"Authorization": auth_header, "Content-Type": "application/json"}

            try:
                while current_step < max_steps:
                    current_step += 1
                    payload = {
                        "model": model_name,
                        "messages": messages,
                        "tools": active_tools,
                        "tool_choice": "auto",
                        "max_tokens": 1500,
                        "temperature": 0.3
                    }

                    resp = None
                    for attempt in range(3):
                        resp = requests.post(endpoint, headers=headers, json=payload, timeout=45)
                        if resp.status_code in (429, 503):
                            time.sleep((attempt + 1) * 2.0)
                            continue
                        break

                    if resp is None or resp.status_code != 200:
                        status_val = resp.status_code if resp is not None else "N/A"
                        body_val = resp.text[:300] if resp is not None else "No response"
                        raise RuntimeError(f"Course Agent API failed ({status_val}): {body_val}")

                    data = resp.json()
                    msg = data.get("choices", [{}])[0].get("message", {})
                    tool_calls = msg.get("tool_calls", []) or []
                    content_str = msg.get("content", "") or ""

                    if not tool_calls:
                        final_answer = content_str.strip()
                        break

                    messages.append({"role": "assistant", "content": content_str, "tool_calls": tool_calls})
                    for tc in tool_calls:
                        func_name = tc["function"]["name"]
                        raw_args = tc["function"]["arguments"]
                        args = json.loads(raw_args) if isinstance(raw_args, str) else raw_args
                        try:
                            tool_res, tool_cit = self.execute_course_tool(func_name, args, cname, user_email=user_email)
                            all_citations.extend(tool_cit)
                            messages.append({"role": "tool", "tool_call_id": tc["id"], "name": func_name, "content": tool_res})
                        except Exception as tool_err:
                            print(f"⚠️ [Course Tool Execution Error] {func_name} failed: {tool_err}")
                            messages.append({"role": "tool", "tool_call_id": tc["id"], "name": func_name, "content": json.dumps({"error": str(tool_err)})})

                if not final_answer:
                    # Compile retrieved tool observations into a clean synthesis prompt
                    # to prevent models from generating raw tool calls when tools are disabled
                    tool_context_snippets = []
                    for m in messages:
                        if m.get("role") == "tool" and m.get("content"):
                            snippet = str(m.get("content"))[:2500]
                            tool_context_snippets.append(snippet)

                    compiled_context = "\n\n".join(tool_context_snippets) if tool_context_snippets else ""
                    synth_messages = [
                        {"role": "system", "content": system_prompt},
                    ]
                    if compiled_context:
                        synth_messages.append({
                            "role": "system",
                            "content": f"Course materials and lecture references retrieved for this query:\n{compiled_context}"
                        })
                    synth_messages.append({
                        "role": "user",
                        "content": f"{query}\n\nPlease synthesize a comprehensive, final academic answer grounded in the course lectures and materials above. Do not output function calls or JSON."
                    })

                    payload = {
                        "model": model_name,
                        "messages": synth_messages,
                        "max_tokens": 2048,
                        "temperature": 0.3
                    }
                    resp = requests.post(endpoint, headers=headers, json=payload, timeout=60)
                    if resp.status_code == 200:
                        data = resp.json()
                        final_answer = data.get("choices", [{}])[0].get("message", {}).get("content", "").strip()

                # Deduplicate citations
                seen_cites = set()
                deduped_citations = []
                for c in all_citations:
                    k = (c.get("video_id"), c.get("timestamp"))
                    if k not in seen_cites:
                        seen_cites.add(k)
                        deduped_citations.append(c)

                return {
                    "reply": final_answer,
                    "citations": deduped_citations[:10],
                    "model": display_model,
                    "course_name": cname
                }

            except Exception as pe:
                print(f"⚠️ [Course Tutor Agent Notice] {display_model} failed ({pe}). Cascading...")
                last_error = pe
                continue

        raise RuntimeError(f"All LLM providers failed for Course Tutor. Last error: {last_error}")

    def stream_course_rag(
        self,
        query: str,
        course_name: str,
        user_email: Optional[str] = None,
        chat_history: Optional[List[Dict[str, Any]]] = None
    ) -> Generator[str, None, None]:
        """
        Course-Level RAG with Real-Time SSE Token Streaming.
        Yields status updates, citations, streamed tokens, and done event.
        """
        import requests
        cname = (course_name or "").strip()
        if not cname:
            yield f"data: {json.dumps({'type': 'error', 'error': 'course_name cannot be empty.'})}\n\n"
            return

        t_start = time.perf_counter()

        yield f"data: {json.dumps({'type': 'status', 'message': 'Searching lecture transcripts & course materials...'})}\n\n"

        # 1. Pre-fetch course transcript cues
        pre_res, pre_cit = "", []
        try:
            pre_res, pre_cit = self.execute_course_tool(
                "search_course_transcripts",
                {"query": query, "top_k": 8},
                cname,
                user_email=user_email
            )
        except Exception as e_pre:
            print(f"⚠️ [Course Tutor Stream Pre-fetch Transcripts Notice]: {e_pre}")

        # 2. Pre-fetch course lecture summaries
        sum_res, sum_cit = "", []
        try:
            sum_res, sum_cit = self.execute_course_tool(
                "search_course_summaries",
                {"query": query, "top_k": 4},
                cname,
                user_email=user_email
            )
        except Exception as e_sum:
            print(f"⚠️ [Course Tutor Stream Pre-fetch Summaries Notice]: {e_sum}")

        # 3. Pre-fetch course outline if holistic
        is_course_holistic = self.is_holistic_query(query)
        course_outline_res = ""
        course_outline_cit = []
        if is_course_holistic:
            try:
                course_outline_res, course_outline_cit = self.execute_course_tool(
                    "get_course_outline_and_lectures",
                    {},
                    cname,
                    user_email=user_email
                )
            except Exception as e_co:
                print(f"⚠️ [Course Tutor Stream Outline Notice]: {e_co}")

        # 4. Consolidate and deduplicate citations
        all_citations = list(pre_cit)
        if sum_cit:
            all_citations.extend(sum_cit)
        if course_outline_cit:
            all_citations.extend(course_outline_cit)

        seen_cites = set()
        deduped_citations = []
        for c in all_citations:
            k = (c.get("video_id"), c.get("timestamp"))
            if k not in seen_cites:
                seen_cites.add(k)
                deduped_citations.append(c)
        final_citations = deduped_citations[:10]

        # Send early citations & status to UI
        yield f"data: {json.dumps({'type': 'citations', 'citations': final_citations})}\n\n"
        yield f"data: {json.dumps({'type': 'status', 'message': 'Synthesizing grounded response...'})}\n\n"

        # 5. Build prompt & context
        system_prompt = (
            f"You are the Academic AI Tutor for the course: '{cname}'.\n"
            "Your mission is to help students synthesize knowledge across all lectures in the course, "
            "master core concepts, compare topics across lectures, and prepare thoroughly for academic exams.\n\n"
            "Strict Instructions:\n"
            "1. Ground your answers strictly and directly in the course lecture transcripts, lecture summaries, and professor slides. "
            "When referencing or explaining a concept from a lecture, cite the source: "
            "e.g. `[Lecture Title · MM:SS]`, `[Lecture Title · Summary]`, or `[Deck Name · Slide X]`.\n"
            "2. When answering subjective, descriptive, or 10-mark exam questions, provide a comprehensive, academically structured answer with clear headings: "
            "Conceptual Definition & Foundations, Methodological Procedure / Design, Real-World Research Examples, and Threats to Validity / Limitations.\n"
            "3. Always format mathematical formulas and equations using standard LaTeX notation: "
            "single dollar signs for inline math ($...$) and double dollar signs ($$...$$) for standalone block equations. "
            "Always use `_` for subscripts (for example, $\\hat{\\beta}_{1}$), never `*`; wrap every equation in the appropriate dollar-sign delimiters and do not put display equations inside square brackets. "
            "When using math expressions inside markdown tables, never use raw unescaped pipe `|` characters (e.g. use `\\mid` or `\\vert` in set-builder notation like `\\{ x \\mid P(x) \\}`).\n"
            "4. If a student asks to compare topics, synthesize the similarities and differences across the lectures.\n"
            "5. If a concept was NOT covered in any lecture or material in this course, explicitly state that it was not covered in the course syllabus or lecture recordings. Do not generate or substitute external unverified information.\n"
            "6. Maintain an encouraging, academically rigorous, clear, and structured tone (use markdown sections and bullet points).\n"
            "7. Start directly with the response content. DO NOT output raw function call tokens or JSON objects."
        )

        messages = [{"role": "system", "content": system_prompt}]
        if course_outline_res and course_outline_res != "[]":
            messages.append({
                "role": "system",
                "content": f"Complete Course Outline and Lecture List for '{cname}':\n{course_outline_res}"
            })
        if pre_res and pre_res != "[]":
            messages.append({
                "role": "system",
                "content": f"Relevant course lecture excerpts retrieved for this query:\n{pre_res}"
            })
        if sum_res and sum_res != "[]":
            messages.append({
                "role": "system",
                "content": f"Relevant course lecture summaries and core concepts:\n{sum_res}"
            })
        if chat_history:
            for h in chat_history[-6:]:
                r = "assistant" if h.get("sender") in ("bot", "assistant") else "user"
                txt = h.get("text", "")
                if txt:
                    messages.append({"role": r, "content": txt})
        messages.append({"role": "user", "content": query})

        gemini_key = os.getenv("GEMINI_API_KEY", "")
        groq_key = os.getenv("GROQ_API_KEY", "")

        candidates = self._build_openai_compat_candidates(gemini_key, groq_key)

        stream_succeeded = False
        last_error = None
        accumulated_tokens = []
        chosen_model = ""

        for prov in candidates:
            endpoint = prov["endpoint"]
            auth_header = prov["auth_header"]
            model_name = prov["model_name"]
            display_model = prov["display"]
            headers = {"Authorization": auth_header, "Content-Type": "application/json"}
            payload = {
                "model": model_name,
                "messages": messages,
                "max_tokens": 2048,
                "temperature": 0.3,
                "stream": True
            }

            try:
                resp = requests.post(endpoint, headers=headers, json=payload, stream=True, timeout=60)
                if resp.status_code != 200:
                    last_error = f"{display_model} status {resp.status_code}"
                    continue

                for line in resp.iter_lines():
                    if not line:
                        continue
                    line_str = line.decode("utf-8") if isinstance(line, bytes) else line
                    line_str = line_str.strip()
                    if line_str.startswith("data: "):
                        data_part = line_str[6:].strip()
                        if data_part == "[DONE]":
                            break
                        try:
                            data_obj = json.loads(data_part)
                            delta = data_obj.get("choices", [{}])[0].get("delta", {}).get("content", "")
                            if delta:
                                accumulated_tokens.append(delta)
                                yield f"data: {json.dumps({'type': 'token', 'delta': delta})}\n\n"
                        except Exception:
                            continue

                full_text = "".join(accumulated_tokens).strip()
                if full_text:
                    stream_succeeded = True
                    chosen_model = display_model
                    elapsed_ms = max(1, int(round((time.perf_counter() - t_start) * 1000)))

                    try:
                        from backend.database import db_manager
                        db_manager.save_course_chat_log(
                            course_name=cname,
                            user_prompt=query,
                            ai_reply=full_text,
                            citations=final_citations,
                            user_email=user_email,
                            model=chosen_model,
                            response_time_ms=elapsed_ms
                        )
                    except Exception as dbe:
                        print(f"⚠️ [Course Tutor Stream Save Error]: {dbe}")

                    from backend.ai_metadata import resolve_model_display_name, utc_now_iso
                    friendly_model = resolve_model_display_name(chosen_model) or chosen_model
                    gen_at = utc_now_iso()
                    yield f"data: {json.dumps({'type': 'done', 'model': friendly_model, 'response_time_ms': elapsed_ms, 'generated_at': gen_at, 'citations': final_citations})}\n\n"
                    yield "data: [DONE]\n\n"
                    return

            except Exception as pe:
                last_error = pe
                print(f"⚠️ [Course Tutor Stream Candidate Error]: {display_model} ({pe})")
                continue

        # If streaming candidates could not produce tokens, fallback to synchronous query_course_rag
        if not stream_succeeded:
            try:
                sync_res = self.query_course_rag(query, cname, user_email=user_email, chat_history=chat_history)
                reply = sync_res.get("reply", "")
                cits = sync_res.get("citations", final_citations)
                from backend.ai_metadata import resolve_model_display_name, utc_now_iso
                mod = resolve_model_display_name(sync_res.get("model")) or sync_res.get("model", "Academic Course Tutor")
                ms = sync_res.get("response_time_ms", max(1, int(round((time.perf_counter() - t_start) * 1000))))
                gen_at = sync_res.get("generated_at") or utc_now_iso()
                yield f"data: {json.dumps({'type': 'token', 'delta': reply})}\n\n"
                yield f"data: {json.dumps({'type': 'done', 'model': mod, 'response_time_ms': ms, 'generated_at': gen_at, 'citations': cits})}\n\n"
                yield "data: [DONE]\n\n"
            except Exception as fe:
                yield f"data: {json.dumps({'type': 'error', 'error': f'Failed to generate response: {last_error or fe}'})}\n\n"

    def _clean_for_submission(
        self,
        text: str,
        target_words: int = 100,
        preserve_paragraphs: bool = True,
        allow_bold: bool = False
    ) -> str:
        """Lightweight sanitization of markdown symbols, timestamps, and OCR artifacts; LLM handles formatting at source."""
        if not text:
            return ""
        cleaned = text.strip()
        # Normalize non-breaking spaces and hyphens
        cleaned = cleaned.replace("\u00a0", " ").replace("\u2011", "-")

        # Strip code fences and ticks
        cleaned = re.sub(r"```[\s\S]*?```", "", cleaned)
        cleaned = re.sub(r"`([^`]+)`", r"\1", cleaned)
        cleaned = re.sub(r"#{1,6}\s*", "", cleaned)
        if not allow_bold:
            cleaned = re.sub(r"\*\*([^*]+)\*\*", r"\1", cleaned)
            cleaned = re.sub(r"\*([^*]+)\*", r"\1", cleaned)

        # Strip timestamps e.g. [01:23], [1:30:01, 1:33:03], or [00:00 - 15:20]
        cleaned = re.sub(r"\[\s*\d{1,2}(?::\d{2}){1,2}(?:\s*[-–—,]\s*\d{1,2}(?::\d{2}){1,2})*\s*\]", "", cleaned)

        # Strip CJK/OCR transcription glitch characters
        cleaned = re.sub(r"[\u4e00-\u9fff]", "", cleaned)

        # Strip conversational AI preamble or boilerplate
        cleaned = re.sub(
            r"(?im)^\s*(?:based\s+on\s+(?:the\s+)?(?:lecture\s+)?(?:outline|transcript|notes|cues)[^:.\n]*[:.\n]+\s*|"
            r"here\s+(?:is|are)\s+(?:a\s+)?(?:\d+[- ]minute\s+read\s+)?(?:summary|academic\s+submission|study\s+guide|overview)[^:.\n]*[:.\n]+\s*|"
            r"here\s+is\s+a\s+concise\s+academic\s+submission[^:.\n]*[:.\n]+\s*|"
            r"based\s+on\s+the\s+professor('s)?\s+lecture\s+transcript[^:.\n]*[:.\n]+\s*|"
            r"here('s|\s+is)\s+what\s+i\s+found[^:.\n]*[:.\n]*\s*)",
            "",
            cleaned
        )

        # Strip internal Video ID references (e.g., 'with Video ID "1228351347"')
        cleaned = re.sub(r'\s*(?:with\s+)?(?:Video\s+ID|video_id)\s*[:"]?\s*[\w-]+["\']?\s*', " ", cleaned, flags=re.IGNORECASE)

        # Standardize terminology: Lecturer is always 'the professor', never 'the instructor'
        cleaned = re.sub(r"\b[tT]he\s+[iI]nstructor\b", "the professor", cleaned)
        cleaned = re.sub(r"\b[iI]nstructor('s)?\b", r"professor\1", cleaned)
        cleaned = re.sub(r"\b[iI]nstructors\b", "professors", cleaned)

        # Fix spacing before punctuation caused by removing timestamps or symbols
        cleaned = re.sub(r"\s+([.,!?;:])", r"\1", cleaned)

        # Fallback strip of any stray LaTeX delimiters or unwrap \\text{}
        cleaned = re.sub(r"\${1,2}(.*?)\${1,2}", r"\1", cleaned)
        cleaned = re.sub(r"\\(?:text|mathrm|mathbf|mathbb|mathit)\{([^}]+)\}", r"\1", cleaned)
        cleaned = re.sub(r"\\\((.*?)\\\)", r"\1", cleaned)
        cleaned = re.sub(r"\\\[(.*?)\\\]", r"\1", cleaned)

        if preserve_paragraphs:
            lines = [re.sub(r"[ \t]+", " ", line).strip() for line in cleaned.splitlines()]
            cleaned = re.sub(r"\n{3,}", "\n\n", "\n".join(lines)).strip()
        else:
            cleaned = re.sub(r"\s+", " ", cleaned).strip()
        return cleaned

    def generate_submission_version(
        self,
        original_text: str,
        video_id: Optional[str] = "",
        word_count: int = 100,
        query: Optional[str] = None
    ) -> Dict[str, Any]:
        """Synthesize authentic student submission writeup in flowing narrative prose."""
        if not original_text or not original_text.strip():
            raise ValueError("original_text cannot be empty.")
        if re.search(r"<\s*function\s*=", original_text):
            raise ValueError("Input contains raw unexecuted function call tags.")

        query_lower = (query or "").lower().strip()
        is_comprehensive = any(k in query_lower for k in ["comprehensive", "full summary", "detailed summary", "full comprehensive", "summary"])
        is_concepts = any(k in query_lower for k in ["concept", "definition", "key concepts", "definitions", "terminology"])

        # Sanitize base text once and pass clean_base across all prompt branches to avoid context poisoning
        clean_base = self._clean_for_submission(original_text, preserve_paragraphs=True)

        if is_comprehensive:
            target_words = max(word_count, 650)
            system_prompt = (
                "You are an enrolled graduate student writing an authentic, free-text academic assignment submission that synthesizes a lecture session. "
                "Write in a natural, first-person reflective student voice ('In this session, we started by...', 'During the notebook demo, we used...', 'Next, we looked at...'). "
                "Your goal is to sound like an intelligent, grounded engineering student writing notes—NOT an AI assistant, marketing writer, or textbook narrator.\n\n"
                "STRICT GROUNDING & CONTENT RULES:\n"
                "- Thoroughly explain the academic and technical concepts the professor covered and taught, citing classroom examples, problem statements, datasets, metrics, and theoretical deductions.\n"
                "- SEAMLESS Q&A INTEGRATION: Weave technical clarifications or conceptual edge cases from class discussions directly into the technical explanation as part of the subject matter. NEVER mention 'A student asked', 'In the Q&A', 'Someone asked', 'During the discussion', or attribute questions to students.\n"
                "- NO COURSE LOGISTICS, ASSESSMENTS, OR HOUSEKEEPING: Completely exclude all administrative announcements, quiz or exam reminders, assessment formats (e.g., multiple-choice, fill-in-the-blank, negative marking), make-up windows, mid-semester exam dates, course portal announcements, and homework or preparation instructions for upcoming sessions (e.g., never write 'The professor reminded us of upcoming assessments...' or 'He asked us to explore the notebook and the dataset before the next live session...'). Focus 100% on the technical subject matter taught.\n\n"
                "STRICT RULES & CONSTRAINTS:\n"
                "1. TERMINOLOGY: Always refer to the lecturer as 'the professor'. Never use 'instructor', 'speaker', or 'lecturer'.\n"
                "2. NO AI FLUFF OR DRAMATIC ADJECTIVES: Never use words like 'lively', 'vibrant', 'fascinating', 'delve', 'pivotal', 'crucial', 'cornerstone', 'testament', or 'nuanced'. Use direct, matter-of-fact academic phrasing.\n"
                "3. NO TITLES OR METADATA: Do NOT write 'Study Guide:', 'Submission Report:', 'Assignment:', 'Lecture:', or any document header. Start immediately with the first sentence of the narrative.\n"
                "4. NO OUTLINES, SECTION HEADERS, OR BULLETS: Strictly continuous paragraphs separated by a single blank line. Absolutely no markdown hashes ('#', '##'), section numbers ('1. Introduction...'), bullet points, or tables.\n"
                "5. INLINE & PSEUDO-MATH ONLY (NO LATEX): You are writing for a standard plain text submission box that does NOT render LaTeX. Absolutely NEVER use LaTeX delimiters ($...$, $$...$$, \\(...\\), \\[...\\]) or LaTeX markup (\\frac, \\sum, \\text, \\mathbf, \\mathbb, \\cdot). Express all equations, derivations, loss functions, and variables using clean, readable inline pseudo-math (e.g., Y = M * X + C, MSE = (1/N) * sum((Y_i - Yhat_i)^2), w_new = w_old - alpha * grad(L)). Convert all formulas into natural inline pseudo-math.\n"
                "6. NATURAL PACING: Vary sentence lengths. Mix short, direct statements with technical explanations to avoid monotonic, computer-generated rhythm.\n"
                "7. NO META-CLOSINGS OR LOGISTICAL SIGN-OFFS: Do not end with philosophical takeaways (e.g., avoid 'The session left me convinced that...') or logistical reminders about quizzes, exams, portals, or next sessions. End immediately when the technical explanation of the last academic topic finishes.\n"
                "8. NO TIMESTAMPS: Never output brackets like [MM:SS] or time references."
            )
            user_content = (
                f"Synthesize the following lecture study guide into an authentic, flowing student submission writeup in continuous narrative prose (approx {target_words} words). "
                f"Focus strictly on the technical concepts taught—integrate any clarifications seamlessly without mentioning student questions, and omit all course logistics, assessment reminders, or next-session instructions. "
                f"Write all mathematical expressions and formulas as plain text inline pseudo-math (NO LaTeX delimiters or markup):\n\n"
                f"{clean_base[:12000]}"
            )
            max_tokens_val = 2500
        elif is_concepts:
            target_words = max(word_count, 250)
            min_w, max_w = 200, 350
            system_prompt = (
                f"You are an enrolled graduate student drafting an academic assignment submission glossary for a plain text submission box. "
                f"Write a structured compilation of the key technical concepts and definitions from the lecture of approximately {target_words} words "
                f"(between {min_w} and {max_w} words). "
                "Format each definition clearly with the concept term followed by its definition on separate lines. "
                "Do not include conversational filler, timestamps, raw citations, or LaTeX delimiters ($...$, $$...$$). "
                "Use plain text inline pseudo-math for any formulas."
            )
            user_content = f"Synthesize these lecture definitions into a structured academic key concepts submission using plain text inline pseudo-math:\n\n{clean_base[:8000]}"
            max_tokens_val = 650
        else:
            target_words = word_count or 120
            min_w, max_w = 80, 160
            system_prompt = (
                f"You are an enrolled graduate student drafting a submission answer for an academic assignment in a standard plain text box. "
                f"Write a comprehensive, professional submission response in flowing narrative prose of approximately {target_words} words "
                f"(strictly between {min_w} and {max_w} words) thoroughly explaining the core technical takeaways. "
                "Do not include document headers, section titles, markdown bullet points, citations, timestamps, or raw LaTeX delimiters ($...$, $$...$$). "
                "Output clean, authentic student narrative prose with plain text inline pseudo-math only."
            )
            user_content = f"Synthesize this lecture insight into an authentic student submission paragraph in continuous prose using plain text inline pseudo-math:\n\n{clean_base[:4000]}"
            max_tokens_val = 400

        groq_key = os.getenv("GROQ_API_KEY", "")
        gemini_key = os.getenv("GEMINI_API_KEY", "")

        if not (groq_key or gemini_key):
            raise RuntimeError("No LLM keys configured for submission generation.")

        from backend.llm_router import llm_router, TaskType
        import requests

        est_tokens = (len(system_prompt) + len(user_content)) // 4
        candidates = llm_router.get_candidate_models(TaskType.SUBMISSION, est_tokens=est_tokens)
        t_sub_start = time.time()

        for model_spec in candidates:
            m_name = model_spec.name
            if model_spec.provider == "groq" and groq_key:
                try:
                    payload = {
                        "model": m_name,
                        "messages": [
                            {"role": "system", "content": system_prompt},
                            {"role": "user", "content": user_content}
                        ],
                        "temperature": 0.25,
                        "max_tokens": max_tokens_val
                    }
                    headers = {"Authorization": f"Bearer {groq_key}", "Content-Type": "application/json"}
                    print(f"🚀 [Submission Generator] Dispatching to Groq {m_name}...")
                    r = requests.post("https://api.groq.com/openai/v1/chat/completions", headers=headers, json=payload, timeout=60)
                    if r.status_code == 200:
                        raw_output = r.json()["choices"][0]["message"]["content"].strip()
                        final_sub = self._clean_for_submission(raw_output, preserve_paragraphs=True)
                        sub_elapsed = time.time() - t_sub_start
                        llm_router.record_success(m_name)
                        print(f"✅ [Submission Generator] Completed via Groq {m_name} in {sub_elapsed:.2f}s | Words: {len(final_sub.split())}")
                        return {
                            "status": "success",
                            "submission_text": final_sub,
                            "word_count": len(final_sub.split()),
                            "model": f"Groq {m_name}"
                        }
                    else:
                        print(f"⚠️ [Submission Generator] Groq model {m_name} returned HTTP {r.status_code}: {r.text[:120]}")
                        llm_router.record_error(m_name, r.status_code, r.text[:150])
                except Exception as ge:
                    print(f"⚠️ [Submission Generator] Groq model {m_name} error ({ge}). Cascading...")
                    llm_router.record_error(m_name, 500, str(ge))

            elif model_spec.provider == "gemini" and gemini_key:
                try:
                    api_url = f"https://generativelanguage.googleapis.com/v1beta/models/{m_name}:generateContent?key={gemini_key}"
                    payload = {
                        "contents": [{"role": "user", "parts": [{"text": f"{system_prompt}\n\n{user_content}"}]}],
                        "generationConfig": {"temperature": 0.25, "maxOutputTokens": max_tokens_val}
                    }
                    print(f"🚀 [Submission Generator] Dispatching to Google {m_name}...")
                    r = requests.post(api_url, headers={"Content-Type": "application/json"}, json=payload, timeout=45)
                    if r.status_code == 200:
                        cand = (r.json().get("candidates") or [{}])[0]
                        parts = (cand.get("content") or {}).get("parts") or []
                        raw_output = "".join(p.get("text", "") for p in parts).strip()
                        if raw_output:
                            final_sub = self._clean_for_submission(raw_output, preserve_paragraphs=True)
                            sub_elapsed = time.time() - t_sub_start
                            llm_router.record_success(m_name)
                            print(f"✅ [Submission Generator] Completed via Google {m_name} in {sub_elapsed:.2f}s | Words: {len(final_sub.split())}")
                            return {
                                "status": "success",
                                "submission_text": final_sub,
                                "word_count": len(final_sub.split()),
                                "model": f"Google {m_name}"
                            }
                    llm_router.record_error(m_name, r.status_code, r.text[:150])
                except Exception as gme:
                    print(f"⚠️ [Submission Generator] Google model {m_name} error ({gme}). Cascading...")
                    llm_router.record_error(m_name, 500, str(gme))

        # 3. Clean Local Fallback without mid-sentence slicing or robotic string injection
        print("⚠️ [Submission Generator] All LLM providers failed or rate-limited. Using clean local fallback.")
        words = clean_base.split()
        if is_comprehensive or len(words) <= target_words:
            final_sub = clean_base
        else:
            candidate = " ".join(words[:target_words])
            last_punct = -1
            for punct in [".", "!", "?"]:
                pos = candidate.rfind(punct)
                if pos > last_punct:
                    last_punct = pos
            if last_punct > int(len(candidate) * 0.6):
                final_sub = candidate[:last_punct + 1]
            else:
                final_sub = candidate.rstrip(",;:- ") + "."

        return {
            "status": "partial_fallback",
            "submission_text": final_sub,
            "word_count": len(final_sub.split()),
            "model": "Local Extractor"
        }

    def generate_short_submission_summary(
        self,
        original_text: str,
        video_id: Optional[str] = "",
        target_words: int = 100
    ) -> Dict[str, Any]:
        """Synthesize a concise ~100-word (90-110 words) plain-text key-concepts submission paragraph."""
        if not original_text or not original_text.strip():
            raise ValueError("original_text cannot be empty.")
        if re.search(r"<\s*function\s*=", original_text):
            raise ValueError("Input contains raw unexecuted function call tags.")

        clean_base = self._clean_for_submission(original_text, preserve_paragraphs=True)
        min_w = max(80, target_words - 10)
        max_w = target_words + 10

        system_prompt = (
            "You are an enrolled graduate student writing a concise, plain-text academic assignment submission that captures the KEY CONCEPTS of a lecture session. "
            "Write in a natural, first-person reflective student voice ('In this session, we covered...', 'We examined how...'). "
            "Your goal is to distill and connect the core technical concepts, definitions, mechanisms, and key takeaways taught—skipping secondary anecdotes, extended code walkthroughs, and filler.\n\n"
            "STRICT RULES & CONSTRAINTS:\n"
            f"1. WORD COUNT: Write a SINGLE cohesive paragraph of approximately {target_words} words (strictly between {min_w} and {max_w} words).\n"
            "2. KEY CONCEPTS FOCUS: Prioritize naming and clearly linking the central technical concepts, models, trade-offs, and core ideas covered in the lecture.\n"
            "3. TERMINOLOGY: Always refer to the lecturer as 'the professor'. Never use 'instructor', 'speaker', or 'lecturer'.\n"
            "4. NO AI FLUFF OR DRAMATIC ADJECTIVES: Never use words like 'lively', 'vibrant', 'fascinating', 'delve', 'pivotal', 'crucial', 'cornerstone', 'testament', or 'nuanced'. Use direct, matter-of-fact academic phrasing.\n"
            "5. NO TITLES, HEADERS, BULLETS, OR TIMESTAMPS: Start immediately with the first sentence. Output one continuous plain-text paragraph with no markdown ('#', '*', '-'), no section labels, and no [MM:SS] timestamps.\n"
            "6. INLINE PSEUDO-MATH ONLY (NO LATEX): Never use LaTeX delimiters ($...$, $$...$$, \\(...\\), \\[...\\]) or LaTeX markup (\\frac, \\sum, \\text). Use clean plain-text inline pseudo-math if any formula is needed.\n"
            "7. NO COURSE LOGISTICS OR Q&A ATTRIBUTION: Exclude all administrative reminders, quizzes, exam dates, or homework instructions, and never write 'a student asked' or 'in the Q&A'."
        )
        user_content = (
            f"Distill the following lecture notes into a single cohesive ~{target_words}-word ({min_w}-{max_w} words) "
            "plain-text student submission paragraph that captures the key technical concepts covered:\n\n"
            f"{clean_base[:10000]}"
        )

        groq_key = os.getenv("GROQ_API_KEY", "")
        gemini_key = os.getenv("GEMINI_API_KEY", "")

        if not (groq_key or gemini_key):
            raise RuntimeError("No LLM keys configured for short submission summary generation.")

        from backend.llm_router import llm_router, TaskType
        import requests

        est_tokens = (len(system_prompt) + len(user_content)) // 4
        candidates = llm_router.get_candidate_models(TaskType.SUBMISSION, est_tokens=est_tokens)
        t_start = time.time()

        for model_spec in candidates:
            m_name = model_spec.name
            if model_spec.provider == "groq" and groq_key:
                try:
                    payload = {
                        "model": m_name,
                        "messages": [
                            {"role": "system", "content": system_prompt},
                            {"role": "user", "content": user_content}
                        ],
                        "temperature": 0.2,
                        "max_tokens": 260
                    }
                    headers = {"Authorization": f"Bearer {groq_key}", "Content-Type": "application/json"}
                    print(f"🚀 [Short Submission Generator] Dispatching to Groq {m_name}...")
                    r = requests.post("https://api.groq.com/openai/v1/chat/completions", headers=headers, json=payload, timeout=45)
                    if r.status_code == 200:
                        raw_output = r.json()["choices"][0]["message"]["content"].strip()
                        final_short = self._clean_for_submission(raw_output, preserve_paragraphs=False)
                        if final_short:
                            elapsed = time.time() - t_start
                            llm_router.record_success(m_name)
                            print(f"✅ [Short Submission Generator] Completed via Groq {m_name} in {elapsed:.2f}s | Words: {len(final_short.split())}")
                            return {
                                "status": "success",
                                "submission_summary_100": final_short,
                                "word_count": len(final_short.split()),
                                "model": f"Groq {m_name}"
                            }
                    else:
                        llm_router.record_error(m_name, r.status_code, r.text[:150])
                except Exception as ge:
                    print(f"⚠️ [Short Submission Generator] Groq model {m_name} error ({ge}). Cascading...")
                    llm_router.record_error(m_name, 500, str(ge))

            elif model_spec.provider == "gemini" and gemini_key:
                try:
                    api_url = f"https://generativelanguage.googleapis.com/v1beta/models/{m_name}:generateContent?key={gemini_key}"
                    payload = {
                        "contents": [{"role": "user", "parts": [{"text": f"{system_prompt}\n\n{user_content}"}]}],
                        "generationConfig": {"temperature": 0.2, "maxOutputTokens": 260}
                    }
                    print(f"🚀 [Short Submission Generator] Dispatching to Google {m_name}...")
                    r = requests.post(api_url, headers={"Content-Type": "application/json"}, json=payload, timeout=45)
                    if r.status_code == 200:
                        cand = (r.json().get("candidates") or [{}])[0]
                        parts = (cand.get("content") or {}).get("parts") or []
                        raw_output = "".join(p.get("text", "") for p in parts).strip()
                        if raw_output:
                            final_short = self._clean_for_submission(raw_output, preserve_paragraphs=False)
                            elapsed = time.time() - t_start
                            llm_router.record_success(m_name)
                            print(f"✅ [Short Submission Generator] Completed via Google {m_name} in {elapsed:.2f}s | Words: {len(final_short.split())}")
                            return {
                                "status": "success",
                                "submission_summary_100": final_short,
                                "word_count": len(final_short.split()),
                                "model": f"Google {m_name}"
                            }
                    llm_router.record_error(m_name, r.status_code, r.text[:150])
                except Exception as gme:
                    print(f"⚠️ [Short Submission Generator] Google model {m_name} error ({gme}). Cascading...")
                    llm_router.record_error(m_name, 500, str(gme))

        # Clean local fallback truncated cleanly at a sentence boundary
        print("⚠️ [Short Submission Generator] All LLM providers failed or rate-limited. Using clean local fallback.")
        flat_base = self._clean_for_submission(clean_base, preserve_paragraphs=False)
        words = flat_base.split()
        if len(words) <= target_words:
            final_short = flat_base
        else:
            candidate = " ".join(words[:target_words])
            last_punct = max(candidate.rfind("."), candidate.rfind("!"), candidate.rfind("?"))
            if last_punct > int(len(candidate) * 0.6):
                final_short = candidate[:last_punct + 1]
            else:
                final_short = candidate.rstrip(",;:- ") + "."

        return {
            "status": "partial_fallback",
            "submission_summary_100": final_short,
            "word_count": len(final_short.split()),
            "model": "Local Extractor"
        }

    def _build_summary_response(self, text: str, model_name: str, title: str, video_id: str) -> Dict[str, Any]:
        """Helper to extract timestamps and format summary response."""
        citations = []
        seen = set()
        ts_pattern = re.compile(r"\[(\d{1,2}:\d{2}(?::\d{2})?)(?:\s*-\s*(\d{1,2}:\d{2}(?::\d{2})?))?\]")
        for match in ts_pattern.finditer(text):
            start_t = match.group(1)
            key = (start_t, text[max(0, match.start() - 20):min(len(text), match.end() + 20)])
            if key not in seen:
                seen.add(key)
                citations.append({
                    "timestamp": start_t,
                    "end_time": match.group(2) or start_t,
                    "text": "Extracted segment"
                })

        return {
            "answer": text,
            "citations": citations,
            "web_sources": [],
            "model": model_name,
            "lecture_title": title,
            "video_id": video_id,
            "pinecone_vector_matches": 0
        }

    def generate_full_transcript_summary(
        self,
        transcript_str: str,
        lecture_title: str,
        video_id: str,
        user_original_request: str,
        user_email: Optional[str] = None,
        allow_sections_fallback: bool = False,
    ) -> Dict[str, Any]:
        """SUMMARY-branch completion: Uncut, chronological context processed by Groq or Gemini."""
        import requests

        target_video_id = str(video_id).strip() if video_id else ""
        title = lecture_title or "Active Lecture"
        gemini_key = os.getenv("GEMINI_API_KEY", "")
        groq_key = os.getenv("GROQ_API_KEY", "")

        system_prompt = (
            f"You are an Expert Academic AI Tutor creating an exhaustive, in-depth study guide for the lecture: '{title}'.\n\n"
            "MISSION & EXHAUSTIVE DEPTH:\n"
            "- Do NOT artificially shorten, compress, or constrain your summary by word limits. Provide a full, exhaustive, in-depth academic breakdown that thoroughly covers the entire lecture from beginning to end.\n"
            "- Unpack the chronological progression of the lecture into comprehensive Markdown chapters using `##` headers with clear timestamps (e.g. `## 1. Introduction & Foundational Concepts [00:00 - 18:24]`).\n"
            "- Under each chapter, provide comprehensive narrative explanations, core definitions, mathematical formulations, algorithmic steps, concrete examples, and theoretical trade-offs introduced by the professor.\n\n"
            "STRICT NON-HALLUCINATION & FACTUAL ACCURACY PROTOCOL:\n"
            "- Strictly ground all explanations, definitions, mathematical models, and examples in the provided lecture transcript.\n"
            "- NEVER invent or hallucinate topics, formulas, external theorems, or statements that the professor did not discuss in this lecture.\n"
            "- AVOID CANONICAL TEXTBOOK BIAS: Do NOT substitute standard ML textbook conventions (such as assuming validation loss for early stopping, normal equation matrix inversion costs, or coding labs) if the professor did not state them. Faithfully record the professor's exact examples (e.g., predicting review votes from word count), derivations (e.g., canceled constants), student Q&A digressions (e.g., weight initialization, LLM embeddings), and analogies (e.g., car-and-destination).\n"
            "- Ground every major statement, claim, and concept with its exact inline `[MM:SS]` timestamp from the transcript.\n\n"
            "MATHEMATICAL & SCIENTIFIC NOTATION:\n"
            "- Format all mathematical notation, variables, and formulas using standard LaTeX: single dollar signs for inline math (e.g., `$d_{i,j}$`, `$\\mathbb{R}^2$`) and double dollar signs for block equations (`$$...$$`).\n"
            "- Use `_` for subscripts (e.g., `$x_{1}$`), never `*`.\n"
            "- When writing equations in markdown tables, do not use raw unescaped pipe `|` symbols (use `\\mid` or `\\vert`).\n\n"
            "STRUCTURE & RIGOR:\n"
            "- For every technical topic covered, explain the 'why', the 'how', the formal definition, and the concrete example or counter-example used in class.\n"
            "- Include bulleted key takeaways, comparison tables where appropriate, and synthesis sections.\n\n"
            "PROHIBITED PATTERNS & ANTI-BOILERPLATE:\n"
            "- NEVER start with conversational preamble or meta-introductions (e.g., 'Based on the lecture outline...', 'Here is a summary...', 'In this lecture...'). Begin immediately with the top title '# Executive Summary: ...' followed by the first chapter header '## 1. ...'.\n"
            "- NEVER include internal database or pipeline identifiers like 'Video ID', video URLs, or file paths in the generated study guide.\n"
            "- Always refer to the lecturer as 'the professor', never 'the instructor'.\n"
            "- NEVER conclude with generic essay sign-offs (e.g., avoid 'Overall, the lecture provides a comprehensive...'). Conclude cleanly after the final chapter's key takeaways."
        )
        user_prompt = (
            f"Generate a full, exhaustive academic summary and study guide for this lecture based on the complete transcript.\n"
            f"Do not restrict by word count; cover every topic, example, and derivation thoroughly and accurately without hallucination.\n\n"
            f"Lecture Title: {title}\n\n"
            f"Transcript Content:\n{transcript_str}"
        )

        word_count = len(transcript_str.split())
        print(f"📊 [Summary Engine] Lecture transcript length: ~{word_count} words across {len(transcript_str.splitlines())} cues")

        # Rough token estimate (~4 chars/token) plus the completion budget, since Groq's TPM/ITPM
        # limits count both. Models whose per-minute limit is below this are skipped up front instead
        # of burning a round trip on a guaranteed HTTP 413.
        est_prompt_tokens = (len(system_prompt) + len(user_prompt)) // 4
        prompt_chars = len(system_prompt) + len(user_prompt)
        from backend.llm_router import llm_router, TaskType
        from backend.llm_audit import (
            classify_exception,
            classify_http_status,
            extract_gemini_metadata,
            extract_groq_metadata,
            extract_response_headers,
            new_request_id,
        )

        candidates = llm_router.get_candidate_models(
            task_type=TaskType.COMPREHENSIVE_SUMMARY,
            est_tokens=est_prompt_tokens
        )
        req_id = new_request_id()
        attempt_idx = 0

        for model_spec in candidates:
            m_name = model_spec.name
            # 1. Google Gemini (1M-token context, high TPM)
            if model_spec.provider == "gemini" and gemini_key:
                payload = {
                    "contents": [{"role": "user", "parts": [{"text": user_prompt}]}],
                    "systemInstruction": {"parts": [{"text": system_prompt}]},
                    # Thinking-capable models spend part of this budget on reasoning, so leave headroom.
                    "generationConfig": {"temperature": 0.2, "maxOutputTokens": 16384}
                }
                headers = {"Content-Type": "application/json"}
                api_url = f"https://generativelanguage.googleapis.com/v1beta/models/{m_name}:generateContent?key={gemini_key}"
                retry_delays = [2.0, 5.0]

                for attempt in range(len(retry_delays) + 1):
                    t_gem_start = time.time()
                    print(f"🚀 [Summary Engine] Dispatching to Google {m_name} (attempt {attempt + 1})...")
                    try:
                        resp = requests.post(api_url, headers=headers, json=payload, timeout=120)
                    except Exception as e:
                        latency_ms = max(1, int(round((time.time() - t_gem_start) * 1000)))
                        err_status, http_code, err_type = classify_exception(e)
                        print(f"⚠️ [Gemini Summary Notice] {m_name} request error ({e})")
                        llm_router.record_error(
                            m_name,
                            http_code or 500,
                            str(e),
                            audit_meta={
                                "request_id": req_id,
                                "attempt_index": attempt_idx,
                                "task_type": TaskType.COMPREHENSIVE_SUMMARY.value,
                                "caller": "rag_engine.generate_full_transcript_summary",
                                "status": err_status,
                                "error_type": err_type,
                                "latency_ms": latency_ms,
                                "timeout_sec": 120,
                                "estimated_input_tokens": est_prompt_tokens,
                                "prompt_chars": prompt_chars,
                                "temperature": 0.2,
                                "max_tokens": 16384,
                                "video_id": target_video_id,
                                "user_email": user_email,
                            },
                        )
                        attempt_idx += 1
                        break

                    latency_ms = max(1, int(round((time.time() - t_gem_start) * 1000)))
                    if resp.status_code == 200:
                        resp_json = resp.json()
                        gmeta = extract_gemini_metadata(resp_json, getattr(resp, "headers", None))
                        candidate = (resp_json.get("candidates") or [{}])[0]
                        parts = (candidate.get("content") or {}).get("parts") or []
                        final_answer = "".join(p.get("text", "") for p in parts).strip()
                        if final_answer:
                            if candidate.get("finishReason") == "MAX_TOKENS":
                                print(f"⚠️ [Gemini Summary Notice] {m_name} hit the output token limit; summary may be cut off.")
                            gem_dur = time.time() - t_gem_start
                            llm_router.record_success(
                                m_name,
                                audit_meta={
                                    "request_id": req_id,
                                    "attempt_index": attempt_idx,
                                    "task_type": TaskType.COMPREHENSIVE_SUMMARY.value,
                                    "caller": "rag_engine.generate_full_transcript_summary",
                                    "latency_ms": latency_ms,
                                    "timeout_sec": 120,
                                    "estimated_input_tokens": est_prompt_tokens,
                                    "prompt_chars": prompt_chars,
                                    "response_chars": len(final_answer),
                                    "temperature": 0.2,
                                    "max_tokens": 16384,
                                    "video_id": target_video_id,
                                    "user_email": user_email,
                                    **gmeta,
                                },
                            )
                            print(f"✅ [Summary Engine] Google {m_name} completed in {gem_dur:.2f}s")
                            return self._build_summary_response(final_answer, f"{m_name} (Native REST API)", title, target_video_id)
                        print(f"⚠️ [Gemini Summary Notice] {m_name} returned an empty answer (finishReason={candidate.get('finishReason')}).")
                        llm_router.record_error(
                            m_name,
                            200,
                            f"Empty answer (finishReason={candidate.get('finishReason')})",
                            audit_meta={
                                "request_id": req_id,
                                "attempt_index": attempt_idx,
                                "task_type": TaskType.COMPREHENSIVE_SUMMARY.value,
                                "caller": "rag_engine.generate_full_transcript_summary",
                                "status": "empty_response",
                                "latency_ms": latency_ms,
                                "timeout_sec": 120,
                                "estimated_input_tokens": est_prompt_tokens,
                                "prompt_chars": prompt_chars,
                                "response_chars": 0,
                                "temperature": 0.2,
                                "max_tokens": 16384,
                                "video_id": target_video_id,
                                "user_email": user_email,
                                **gmeta,
                            },
                        )
                        attempt_idx += 1
                        break

                    print(f"⚠️ [Gemini Summary Notice] Google {m_name} returned HTTP {resp.status_code}: {resp.text[:180]}")
                    llm_router.record_error(
                        m_name,
                        resp.status_code,
                        resp.text[:150],
                        audit_meta={
                            "request_id": req_id,
                            "attempt_index": attempt_idx,
                            "task_type": TaskType.COMPREHENSIVE_SUMMARY.value,
                            "caller": "rag_engine.generate_full_transcript_summary",
                            "status": classify_http_status(resp.status_code),
                            "latency_ms": latency_ms,
                            "timeout_sec": 120,
                            "estimated_input_tokens": est_prompt_tokens,
                            "prompt_chars": prompt_chars,
                            "temperature": 0.2,
                            "max_tokens": 16384,
                            "video_id": target_video_id,
                            "user_email": user_email,
                            "extra_metadata": {"headers": extract_response_headers(getattr(resp, "headers", None))},
                        },
                    )
                    attempt_idx += 1
                    if resp.status_code in (429, 500, 502, 503, 504) and attempt < len(retry_delays):
                        time.sleep(retry_delays[attempt])
                        continue
                    break

            # 2. Groq (only for transcripts small enough to fit within on-demand TPM limits)
            elif model_spec.provider == "groq" and groq_key:
                g_limit = model_spec.tpm_limit
                completion_budget = min(8192, g_limit - est_prompt_tokens - 300)
                if completion_budget < 2500:
                    print(f"⏭️ [Summary Engine] Skipping Groq {m_name}: ~{est_prompt_tokens} prompt tokens don't fit its {g_limit} tokens/min limit.")
                    continue

                print(f"🚀 [Summary Engine] Dispatching to Groq {m_name}...")
                t_groq_start = time.time()
                try:
                    groq_payload = {
                        "model": m_name,
                        "messages": [
                            {"role": "system", "content": system_prompt},
                            {"role": "user", "content": user_prompt}
                        ],
                        "temperature": 0.2,
                        "max_tokens": completion_budget
                    }
                    groq_headers = {
                        "Authorization": f"Bearer {groq_key}",
                        "Content-Type": "application/json"
                    }
                    r = requests.post(
                        "https://api.groq.com/openai/v1/chat/completions",
                        headers=groq_headers,
                        json=groq_payload,
                        timeout=90
                    )
                    latency_ms = max(1, int(round((time.time() - t_groq_start) * 1000)))
                    if r.status_code == 200:
                        r_json = r.json()
                        qmeta = extract_groq_metadata(r_json, getattr(r, "headers", None))
                        ans = r_json["choices"][0]["message"]["content"].strip()
                        groq_dur = time.time() - t_groq_start
                        llm_router.record_success(
                            m_name,
                            audit_meta={
                                "request_id": req_id,
                                "attempt_index": attempt_idx,
                                "task_type": TaskType.COMPREHENSIVE_SUMMARY.value,
                                "caller": "rag_engine.generate_full_transcript_summary",
                                "latency_ms": latency_ms,
                                "timeout_sec": 90,
                                "estimated_input_tokens": est_prompt_tokens,
                                "prompt_chars": prompt_chars,
                                "response_chars": len(ans),
                                "temperature": 0.2,
                                "max_tokens": completion_budget,
                                "video_id": target_video_id,
                                "user_email": user_email,
                                **qmeta,
                            },
                        )
                        print(f"✅ [Summary Engine] Groq {m_name} completed in {groq_dur:.2f}s")
                        return self._build_summary_response(ans, f"Groq {m_name}", title, target_video_id)
                    else:
                        print(f"⚠️ [Groq Summary Notice] Groq {m_name} returned HTTP {r.status_code}: {r.text[:180]}. Cascading...")
                        llm_router.record_error(
                            m_name,
                            r.status_code,
                            r.text[:150],
                            audit_meta={
                                "request_id": req_id,
                                "attempt_index": attempt_idx,
                                "task_type": TaskType.COMPREHENSIVE_SUMMARY.value,
                                "caller": "rag_engine.generate_full_transcript_summary",
                                "status": classify_http_status(r.status_code),
                                "latency_ms": latency_ms,
                                "timeout_sec": 90,
                                "estimated_input_tokens": est_prompt_tokens,
                                "prompt_chars": prompt_chars,
                                "temperature": 0.2,
                                "max_tokens": completion_budget,
                                "video_id": target_video_id,
                                "user_email": user_email,
                                "extra_metadata": {"headers": extract_response_headers(getattr(r, "headers", None))},
                            },
                        )
                except Exception as ge:
                    latency_ms = max(1, int(round((time.time() - t_groq_start) * 1000)))
                    err_status, http_code, err_type = classify_exception(ge)
                    print(f"⚠️ [Groq Summary Notice] Error with {m_name} ({ge}). Cascading...")
                    llm_router.record_error(
                        m_name,
                        http_code or 500,
                        str(ge),
                        audit_meta={
                            "request_id": req_id,
                            "attempt_index": attempt_idx,
                            "task_type": TaskType.COMPREHENSIVE_SUMMARY.value,
                            "caller": "rag_engine.generate_full_transcript_summary",
                            "status": err_status,
                            "error_type": err_type,
                            "latency_ms": latency_ms,
                            "timeout_sec": 90,
                            "estimated_input_tokens": est_prompt_tokens,
                            "prompt_chars": prompt_chars,
                            "temperature": 0.2,
                            "max_tokens": completion_budget,
                            "video_id": target_video_id,
                            "user_email": user_email,
                        },
                    )
                attempt_idx += 1

        # 3. Optional last resort: chapter outline from stored summary sections. Off by default because
        # a short chapter outline must never be stored as if it were the comprehensive study guide.
        if allow_sections_fallback and target_video_id and target_video_id != "active":
            try:
                from backend.database import db_manager
                saved = db_manager.get_saved_video(target_video_id)
                sections = (saved.get("summarySections") or saved.get("summary_sections")) if saved else None
                if sections and isinstance(sections, list) and len(sections) > 0:
                    md_lines = [f"# Summary: {title}\n"]
                    for sec in sections:
                        sec_title = sec.get("title", "Key Concept")
                        md_lines.append(f"## {sec_title}")
                        for pt in sec.get("points", []):
                            md_lines.append(f"- {pt}")
                        md_lines.append("")
                    ans = "\n".join(md_lines).strip()
                    return self._build_summary_response(ans, "Extracted Lecture Summary", title, target_video_id)
            except Exception as fe:
                print(f"⚠️ [Summary Fallback Notice] {fe}")

        raise RuntimeError("All LLM providers failed to generate summary.")

    @staticmethod
    def _parse_time_to_seconds(time_str: str) -> float:
        """Parse HH:MM:SS or MM:SS to seconds."""
        return parse_timestamp_to_seconds(time_str)

    @classmethod
    def _is_conversational_filler(cls, text: str, time_str: str = "") -> bool:
        """Detect greeting, roll-call, audio-check, or conversational filler cues."""
        if not text:
            return True
        t = text.strip()
        if len(t) < 15:
            return True

        # First 2.5 minutes (0 to 150 seconds): strict greeting / session setup filter
        sec = cls._parse_time_to_seconds(time_str)
        if 0.0 <= sec <= 150.0:
            early_pattern = re.compile(
                r'(namaste|good morning|good afternoon|good evening|hello|hi\b|welcome|'
                r'can you hear me|am i audible|audio check|mic check|screen visible|'
                r'live session|session \d+|attendance|let us start|let me share)',
                re.IGNORECASE
            )
            if early_pattern.search(t):
                academic_keywords = re.compile(
                    r'\b(matrix|vector|subspace|eigen|derivative|integral|theorem|proof|algorithm|loss|gradient|distribution|probability)\b',
                    re.IGNORECASE
                )
                if not academic_keywords.search(t):
                    return True

        filler_pattern = re.compile(
            r'^(namaste|good morning|good afternoon|good evening|hello|hi\b|welcome|'
            r'can you hear me|am i audible|are you there|are people there|is my screen|'
            r'audio check|mic check|attendance|roll call|yes sir|no sir|okay sir|thank you|'
            r'bye bye|goodbye|see you|let us start|let me share|give me a second|give me a minute)',
            re.IGNORECASE
        )
        if filler_pattern.search(t):
            academic_keywords = re.compile(
                r'\b(matrix|vector|subspace|eigen|derivative|integral|theorem|proof|algorithm|loss|gradient|distribution|probability|dimension|rank|null space)\b',
                re.IGNORECASE
            )
            if not academic_keywords.search(t):
                return True

        return False

    @classmethod
    def _filter_substantive_cues(cls, cues: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        """Filter out introductory chit-chat, greetings, and short non-academic cues."""
        substantive = []
        for c in (cues or []):
            txt = str(c.get("text") or "").strip()
            ts = str(c.get("time") or "00:00")
            if not cls._is_conversational_filler(txt, ts):
                substantive.append(c)
        if len(substantive) >= 2:
            return substantive
        non_empty = [c for c in (cues or []) if str(c.get("text") or "").strip()]
        return non_empty if non_empty else cues

    @classmethod
    def _sanitize_quiz_question_text(cls, text: str) -> str:
        """
        Sanitize quiz questions to be concept-first and self-contained,
        stripping episodic timestamp preambles, lecture title references, and fixing math formatting.
        """
        if not text:
            return ""
        cleaned = repair_corrupted_latex_text(str(text)).strip()
        patterns = [
            # In 'Lecture Title' (date) at MM:SS, ...
            r"^In\s+['\"‘“][^'\"’”]+['\"’”]\s*(?:\([^)]*\)\s*)?(?:at\s+\d{1,2}:\d{2}(?::\d{2})?,?\s*)?(?:,\s*)?",
            # In session 5 at MM:SS, ...
            r"^In\s+(?:the\s+)?(?:session|live\s+session|lecture|class|module)\s*[-–—0-9]*\s*(?:\([^)]*\)\s*)?(?:at\s+\d{1,2}:\d{2}(?::\d{2})?,?\s*)?(?:,\s*)?",
            # When the lecturer mentions...
            r"^(?:When|As)\s+(?:the\s+)?(?:lecturer|instructor|professor|speaker)\s+(?:mentions?|discusses?|introduces?|explains?|states?)\s+[^,]+,\s*(?:at\s+\d{1,2}:\d{2}(?::\d{2})?,?\s*)?",
            r"^In\s+(?:the\s+)?[^,]+(?:described|discussed|introduced|mentioned|taught)\s+at\s+\d{1,2}:\d{2}(?::\d{2})?,?\s*",
            r"^(?:At|Around)\s+\d{1,2}:\d{2}(?::\d{2})?,?\s*(?:when\s+[^,]+,\s*)?",
            r"^(?:According\s+to\s+(?:the\s+)?(?:lecture|professor|instructor|timestamp)\s*(?:at\s+\d{1,2}:\d{2}(?::\d{2})?|[0-9]+)?,?\s*)",
        ]
        for pat in patterns:
            cleaned = re.sub(pat, "", cleaned, flags=re.IGNORECASE).strip()

        # Remove explicit "at MM:SS" or "[MM:SS]" leftover phrases from question stem
        cleaned = re.sub(r"\s*(?:\(|\[)?\bat\s+\d{1,2}:\d{2}(?::\d{2})?\b(?:\)|\])?", "", cleaned, flags=re.IGNORECASE).strip()
        cleaned = re.sub(r"\[\d{1,2}:\d{2}(?::\d{2})?\]", "", cleaned).strip()

        # Clean duplicated unformatted variable artifacts (e.g., "xx" -> "$x$", "yy" -> "$y$")
        cleaned = re.sub(r"(?<![\\$])\b([a-zA-Z])\1\b(?!\$)", r"$\1$", cleaned)

        if cleaned:
            cleaned = cleaned[0].upper() + cleaned[1:]
        return cleaned or repair_corrupted_latex_text(str(text)).strip()

    @classmethod
    def _is_trivial_or_greeting_question(cls, q: Dict[str, Any]) -> bool:
        """
        Detect and discard questions that test greetings, pleasantries, mic checks,
        course logistics, exam formats, syllabus scopes, or other non-academic filler.
        """
        if not isinstance(q, dict):
            return True
        q_text = str(q.get("question") or "").lower()
        explanation = str(q.get("explanation") or "").lower()
        options = [str(opt).lower() for opt in (q.get("options") or [])]
        all_text = " ".join([q_text, explanation] + options)

        banned_phrases = [
            "namaste",
            "introductory greeting",
            "greeting with no mathematical",
            "greeting with no",
            "pleasantry",
            "audio check",
            "mic check",
            "am i audible",
            "can you hear me",
            "screen sharing",
            "attendance check",
            "roll call",
            "welcome the class",
            "welcome the students",
            "opening greeting",
            # Administrative announcements, exam logistics, question formats, and syllabus boundaries
            "mid-semester examination",
            "mid-semester exam",
            "midsem examination",
            "midsem exam",
            "mid-term examination",
            "mid-term exam",
            "midterm examination",
            "midterm exam",
            "end-semester examination",
            "end-semester exam",
            "endsem examination",
            "endsem exam",
            "question format",
            "question paper format",
            "examination format",
            "exam format",
            "paper pattern",
            "exam pattern",
            "question paper pattern",
            "structure of the exam",
            "format of the exam",
            "examination syllabus",
            "exam syllabus",
            "syllabus covers",
            "syllabus coverage",
            "negative marking",
            "marking scheme",
            "submission deadline",
            "assignment deadline",
            "homework deadline",
            "assignment due date",
            "homework due date",
            "course portal",
            "portal announcement",
            "office hours",
            "ta office hours",
            "make-up exam",
            "makeup exam",
            "re-examination",
            "admit card",
            "hall ticket",
        ]
        for phrase in banned_phrases:
            if phrase in all_text:
                return True

        stem_banned = [
            r'\bat\s+00:00\b',
            r'\bat\s+0:00\b',
            r'\bfirst\s+words?\b',
            r'\bopening\s+statement\b',
            r'\bhow\s+does\s+the\s+lecture\s+begin\b',
            r'\bwhat\s+greeting\b',
            r'\bquestion\s+format\b',
            r'\bexam(?:ination)?\s+format\b',
            r'\bexam(?:ination)?\s+pattern\b',
            r'\bexam(?:ination)?\s+syllabus\b',
            r'\bsyllabus\s+covers?\b',
            r'\bsyllabus\s+coverage\b',
            r'\bsyllabus\s+for\s+the\s+(?:mid|exam|final|test)\b',
            r'\bmid-?semester\s+(?:exam|examination)\b',
            r'\bmid-?term\s+(?:exam|examination)\b',
            r'\bend-?semester\s+(?:exam|examination)\b',
            r'\bnegative\s+marking\b',
            r'\bmarking\s+scheme\b',
            r'\bgrade\s+weightage\b',
            r'\bgrading\s+policy\b',
            r'\bsubmission\s+deadline\b',
            r'\bcourse\s+portal\b',
            r'\bassignment\s+due\s+date\b',
        ]
        for sb in stem_banned:
            if re.search(sb, q_text):
                return True

        return False

    @classmethod
    def _balance_and_shuffle_options(cls, options: List[str], correct_idx: int) -> Tuple[List[str], int]:
        """
        Programmatically shuffle options and recalculate correct_index to permanently
        eliminate position bias (e.g. Option A dominance) while preserving validity.
        """
        if not options or len(options) != 4:
            return options, correct_idx
        try:
            c_idx = int(correct_idx)
            if not (0 <= c_idx < len(options)):
                c_idx = 0
        except (ValueError, TypeError):
            c_idx = 0

        correct_opt = str(options[c_idx]).strip()
        shuffled = [str(opt).strip() for opt in options]
        random.shuffle(shuffled)
        try:
            new_c_idx = shuffled.index(correct_opt)
        except ValueError:
            new_c_idx = 0
        return shuffled, new_c_idx

    @classmethod
    def _validate_and_sanitize_question(
        cls, q: Dict[str, Any]
    ) -> Optional[Tuple[str, List[str], int]]:
        """
        Validate question structure, discard filler/trivial questions,
        sanitize question stem, and balance/shuffle options.
        Returns (sanitized_question_text, shuffled_options, balanced_correct_index) or None if invalid.
        """
        if not isinstance(q, dict):
            return None
        if cls._is_trivial_or_greeting_question(q):
            return None
        q_text = cls._sanitize_quiz_question_text(str(q.get("question") or ""))
        if not q_text or len(q_text) < 8:
            return None
        opts = [repair_corrupted_latex_text(str(opt)).strip() for opt in (q.get("options") or [])]
        if len(opts) != 4 or any(len(opt) == 0 for opt in opts):
            return None
        raw_correct_idx = q.get("correct_index", 0)
        shuffled_opts, balanced_idx = cls._balance_and_shuffle_options(opts, raw_correct_idx)
        return q_text, shuffled_opts, balanced_idx

    def generate_lecture_quiz(
        self,
        video_id: str,
        lecture_title: str,
        cues: List[Dict[str, str]],
        num_questions: int = 5,
        feedback_guidance: Optional[List[str]] = None
    ) -> Dict[str, Any]:
        """Generate structured interactive quiz questions from lecture transcript with LaTeX formulas."""
        import requests

        clean_vid = str(video_id or "").strip()
        title = lecture_title or "Active Lecture"
        groq_key = os.getenv("GROQ_API_KEY", "")
        gemini_key = os.getenv("GEMINI_API_KEY", "")
        target_count = max(3, min(15, int(num_questions or 5)))

        if feedback_guidance is None:
            try:
                from backend.database import db_manager
                feedback_guidance = db_manager.get_learned_generation_guidance("lecture", clean_vid)
            except Exception:
                feedback_guidance = []

        guidance_section = ""
        if feedback_guidance:
            guidance_items = "\n".join([f"   - {g}" for g in feedback_guidance])
            guidance_section = (
                "\n8. CONTINUOUS QUALITY CALIBRATION (Learned from Past Student/Instructor Feedback):\n"
                f"{guidance_items}\n"
                "You MUST strictly adhere to these calibration rules and prevent repeating these reported flaws.\n"
            )

        valid_cues = [c for c in (cues or []) if (c.get("text") or "").strip()]
        if not valid_cues:
            valid_cues = [{"time": "00:00", "text": f"Lecture overview and introduction for {title}."}]

        substantive_cues = self._filter_substantive_cues(valid_cues)
        total_sub = len(substantive_cues)
        if total_sub > 150:
            step = max(1, total_sub // 100)
            sampled_cues = substantive_cues[::step]
        else:
            sampled_cues = substantive_cues

        transcript_lines = [f"[{c.get('time', '00:00')}] {c.get('text', '').strip()}" for c in sampled_cues]
        transcript_sample = "\n".join(transcript_lines)[:32000]

        system_prompt = (
            "You are an expert university professor and exam creator.\n"
            f"Your task is to generate a challenging, educational {target_count}-question multiple-choice quiz testing core concepts from this lecture transcript.\n\n"
            "Strict Guidelines:\n"
            f"1. Generate exactly {target_count} multiple-choice questions covering different chronological segments of the lecture.\n"
            "2. Concept-First Framing: Each question must directly test an underlying concept, theorem, definition, mechanism, proof, or practical trade-off. "
            "STRICTLY FORBIDDEN: NEVER use episodic phrasing or mention timestamps or lecture titles in the question stem (e.g. 'When the lecturer mentions...', 'At 41:32...', 'In Lecture 5...', 'According to the lecture...'). "
            "The question must be completely self-contained and conceptual.\n"
            "3. STRICTLY PROHIBITED TOPICS: NEVER test introductory greetings, welcome remarks, speaker introductions, pleasantries, attendance, audio/mic checks, screen sharing checks, or administrative remarks (e.g. 'Namaste', 'Good morning', 'Can you hear me', 'Welcome to the session'). Completely exclude all course logistics, administrative announcements, exam formats or question types on mid-term/mid-semester/final exams, exam syllabus coverage or boundaries, submission deadlines, portals, grading policies, or office hours. NEVER create questions where an option is a greeting, exam format detail, or non-academic administrative policy. Only test substantive academic theory, equations, algorithms, and practical applications.\n"
            "4. Timestamp as Validation: The 'timestamp' field serves strictly for factual citation/verification so students can review the lecture. Timestamps must NEVER appear inside the 'question' text itself.\n"
            "5. Formulas & Clean Math (STRICT JSON ESCAPING): Format all math expressions, variables, Greek symbols, and equations with standard LaTeX ($...$ for inline or $$...$$ for display). CRITICAL: Because your output is JSON, you MUST double-escape every LaTeX backslash inside JSON strings as `\\\\` (for example, write `\"$\\\\theta - \\\\eta \\\\times \\\\text{gradient}$\"`, `\"$\\\\alpha\\\\mathbf{u} + \\\\beta\\\\mathbf{v}$\"`, `\"$\\\\frac{1}{n}$\"`), and NEVER omit the leading backslash on Greek letters or math commands (`\\\\theta`, `\\\\eta`, `\\\\times`, `\\\\text{...}`). NEVER duplicate variable characters (do NOT write 'xx' or 'yy').\n"
            "6. Balanced Answer Distribution: Distribute correct answers evenly across all four options (A, B, C, D) — do NOT bias towards option A.\n"
            "7. Question format:\n"
            "   - 'id': integer (1, 2, 3...)\n"
            "   - 'question': clear, conceptually self-contained question text with LaTeX math where applicable\n"
            "   - 'options': array of exactly 4 strings (A, B, C, D)\n"
            "   - 'correct_index': integer (0, 1, 2, or 3) indicating the single correct option\n"
            "   - 'explanation': thorough pedagogical explanation of why this answer is correct, citing the exact timestamp (e.g. [43:34]) and including LaTeX math where applicable\n"
            "   - 'timestamp': timestamp string (e.g. '43:34' or '01:02:13') from the transcript corresponding to this topic\n"
            "   - 'difficulty': 'easy', 'medium', or 'hard'\n"
            f"{guidance_section}"
            "8. Return ONLY a single valid JSON object matching this schema:\n"
            "{\n"
            '  "questions": [\n'
            '    {\n'
            '      "id": 1,\n'
            '      "question": "Which mathematical property distinguishes...",\n'
            '      "options": ["Option A", "Option B", "Option C", "Option D"],\n'
            '      "correct_index": 1,\n'
            '      "explanation": "...",\n'
            '      "timestamp": "MM:SS",\n'
            '      "difficulty": "medium"\n'
            '    }\n'
            '  ]\n'
            "}"
        )
        user_prompt = f"Lecture Title: {title}\n\nTranscript Excerpt:\n{transcript_sample}"

        def _clean_and_parse_json(raw_text: str) -> Optional[List[Dict[str, Any]]]:
            if not raw_text:
                return None
            try:
                data = safe_json_loads_with_latex(raw_text)
            except Exception:
                return None

            raw_qs = data.get("questions") if isinstance(data, dict) else (data if isinstance(data, list) else None)
            if not isinstance(raw_qs, list) or len(raw_qs) == 0:
                return None

            cleaned_qs = []
            for q in raw_qs:
                validated = self._validate_and_sanitize_question(q)
                if not validated:
                    continue
                q_text, shuffled_opts, balanced_idx = validated

                ts = str(q.get("timestamp") or "00:00").strip().replace("[", "").replace("]", "")
                explanation = repair_corrupted_latex_text(str(q.get("explanation") or f"Discussed at [{ts}].")).strip()
                diff = str(q.get("difficulty") or "medium").lower().strip()
                if diff not in ("easy", "medium", "hard"):
                    diff = "medium"

                cleaned_qs.append({
                    "id": len(cleaned_qs) + 1,
                    "question": q_text,
                    "options": shuffled_opts,
                    "correct_index": balanced_idx,
                    "explanation": explanation,
                    "timestamp": ts,
                    "difficulty": diff
                })

            return cleaned_qs[:target_count] if len(cleaned_qs) > 0 else None

        # 1. Groq
        if groq_key:
            for model_name in self.DEFAULT_GROQ_MODELS:
                try:
                    payload = {
                        "model": model_name,
                        "messages": [
                            {"role": "system", "content": system_prompt},
                            {"role": "user", "content": user_prompt}
                        ],
                        "response_format": {"type": "json_object"},
                        "temperature": 0.3,
                        "max_tokens": 4096
                    }
                    r = requests.post(
                        "https://api.groq.com/openai/v1/chat/completions",
                        headers={"Authorization": f"Bearer {groq_key}", "Content-Type": "application/json"},
                        json=payload,
                        timeout=90
                    )
                    if r.status_code == 200:
                        content = r.json()["choices"][0]["message"]["content"]
                        parsed = _clean_and_parse_json(content)
                        if parsed:
                            return {
                                "video_id": clean_vid,
                                "lecture_title": title,
                                "questions": parsed,
                                "total_questions": len(parsed),
                                "model": f"Groq {model_name}",
                                "generated_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
                            }
                except Exception as e:
                    print(f"⚠️ [Groq Quiz Warning] {e}")

        # 2. Gemini
        if gemini_key:
            for model_name in self.DEFAULT_GEMINI_MODELS:
                try:
                    payload = {
                        "contents": [{"role": "user", "parts": [{"text": user_prompt}]}],
                        "systemInstruction": {"parts": [{"text": system_prompt}]},
                        "generationConfig": {"temperature": 0.3, "responseMimeType": "application/json", "maxOutputTokens": 4096}
                    }
                    api_url = f"https://generativelanguage.googleapis.com/v1beta/models/{model_name}:generateContent?key={gemini_key}"
                    resp = requests.post(api_url, headers={"Content-Type": "application/json"}, json=payload, timeout=90)
                    if resp.status_code == 200:
                        content = resp.json()["candidates"][0]["content"]["parts"][0]["text"]
                        parsed = _clean_and_parse_json(content)
                        if parsed:
                            return {
                                "video_id": clean_vid,
                                "lecture_title": title,
                                "questions": parsed,
                                "total_questions": len(parsed),
                                "model": f"Gemini {model_name}",
                                "generated_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
                            }
                except Exception as e:
                    print(f"⚠️ [Gemini Quiz Warning] {e}")

        raise RuntimeError(
            f"Unable to generate quiz for lecture '{title}'. All configured AI models failed or returned invalid responses."
        )

    def generate_course_quiz(
        self,
        course_name: str,
        lectures_data: List[Dict[str, Any]],
        num_questions: Optional[int] = None,
        feedback_guidance: Optional[List[str]] = None,
        difficulty: str = "medium",
        question_types: str = "mixed",
        time_limit_minutes: Optional[int] = None,
        lms_blueprint: Optional[Dict[str, Any]] = None
    ) -> Dict[str, Any]:
        """
        Generate comprehensive, multi-lecture practice quiz testing concepts
        across all lectures in the course using saved summaries and lecture-specific quizzes.
        Generates questions mixing Multiple Choice (MCQ) and Fill in the Blanks calibrated to complexity settings.
        """
        import requests

        clean_course = str(course_name or "").strip()
        course_slug = re.sub(r'[^a-z0-9]+', '-', clean_course.lower()).strip('-')
        if not clean_course or not course_slug:
            raise ValueError("course_name is required.")
        groq_key = os.getenv("GROQ_API_KEY", "")
        gemini_key = os.getenv("GEMINI_API_KEY", "")

        clean_difficulty = str(difficulty or "medium").lower().strip()
        if clean_difficulty not in ("easy", "medium", "hard", "mixed"):
            clean_difficulty = "medium"

        clean_qtypes = str(question_types or "mixed").lower().strip()
        if clean_qtypes not in ("all", "mixed", "mcq", "fill_in_the_blank"):
            clean_qtypes = "mixed"

        if feedback_guidance is None:
            try:
                from backend.database import db_manager
                feedback_guidance = db_manager.get_learned_generation_guidance("course", course_slug)
            except Exception:
                feedback_guidance = []

        guidance_section = ""
        if feedback_guidance:
            guidance_items = "\n".join([f"   - {g}" for g in feedback_guidance])
            guidance_section = (
                "\n9. CONTINUOUS QUALITY CALIBRATION (Learned from Past Student/Instructor Feedback on this course):\n"
                f"{guidance_items}\n"
                "You MUST strictly adhere to these calibration rules and prevent repeating these reported flaws.\n"
            )

        valid_lectures = []
        for l in (lectures_data or []):
            vid = str(l.get("video_id") or l.get("videoId") or "").strip()
            ltitle = str(l.get("title") or l.get("video_title") or f"Lecture {vid}").strip()
            lsum = str(l.get("summary") or "").strip()
            l_qs = l.get("existing_questions") or []
            cues = [c for c in (l.get("cues") or []) if (c.get("text") or "").strip()]
            valid_lectures.append({
                "video_id": vid,
                "title": ltitle,
                "summary": lsum,
                "existing_questions": l_qs,
                "cues": cues
            })

        if not valid_lectures:
            valid_lectures = [{
                "video_id": "overview",
                "title": f"{clean_course} Overview",
                "summary": f"Foundations, key theorems, and core syllabus of {clean_course}.",
                "existing_questions": [],
                "cues": []
            }]

        # Sort lectures chronologically / naturally (Lecture 1 -> Lecture 2 -> Lecture 10)
        valid_lectures.sort(
            key=lambda item: [int(part) if part.isdigit() else part.lower() for part in re.split(r'(\d+)', item.get("title", ""))]
        )

        num_lectures = len(valid_lectures)
        if num_questions is not None and int(num_questions) > 0:
            target_count = int(num_questions)
        else:
            # Exactly 30 questions for comprehensive course-level exam
            target_count = 30

        # Build token-efficient chronological context using saved summaries and lecture questions (avoiding raw cue exhaustion)
        lecture_materials = []
        for l_idx, lect in enumerate(valid_lectures):
            ltitle = lect["title"]
            vid = lect["video_id"]
            lsum = lect.get("summary") or ""
            if not lsum and lect.get("cues"):
                substantive = self._filter_substantive_cues(lect["cues"])
                lsum = " ".join([c.get("text", "").strip() for c in substantive[:20]])
            if not lsum:
                lsum = f"Core topics, definitions, and applications introduced in {ltitle}."

            existing_qs = lect.get("existing_questions") or []
            sample_qs = []
            for q in existing_qs[:4]:
                if isinstance(q, dict) and q.get("question"):
                    q_text = str(q.get("question") or "")[:120]
                    opts = q.get("options") or []
                    c_idx = q.get("correct_index", 0)
                    correct_ans = opts[c_idx] if isinstance(opts, list) and 0 <= c_idx < len(opts) else ""
                    sample_qs.append(f"  * Topic/Concept: {q_text} (Key Concept: {correct_ans})")

            qs_block = ("\nKey Tested Concepts:\n" + "\n".join(sample_qs)) if sample_qs else ""
            lecture_materials.append(
                f"=== LECTURE {l_idx + 1}: {ltitle} (Video ID: {vid}) ===\n"
                f"SUMMARY & CORE THEORIES:\n{lsum[:2500]}\n"
                f"{qs_block}"
            )

        course_context = "\n\n".join(lecture_materials)[:22000]
        per_lecture_min = max(1, target_count // num_lectures)
        target_duration = int(time_limit_minutes) if time_limit_minutes and int(time_limit_minutes) > 0 else max(10, int(target_count))

        if clean_difficulty == "easy":
            complexity_block = (
                "TARGET COMPLEXITY LEVEL: EASY / FOUNDATIONAL REINFORCEMENT\n"
                "- Focus questions on fundamental definitions, primary equations, core architectural terminology, and direct single-step calculations with small numbers.\n"
                "- Avoid nested mathematical substitutions, complex proof derivations, or counter-intuitive paradoxes.\n"
                "- Incorrect distractors must represent realistic, common introductory misconceptions rather than subtle mathematical edge cases.\n"
            )
        elif clean_difficulty == "hard":
            complexity_block = (
                "TARGET COMPLEXITY LEVEL: HARD / ADVANCED RIGOR & DEEP MASTERY\n"
                "- Focus questions on multi-step quantitative calculations, subtle boundary condition anomalies, failure modes under non-standard assumptions, and diagnostic paradoxes.\n"
                "- Challenge students to spot fine theoretical invariants, proof subtleties, and trade-offs under severe resource/dimensional constraints.\n"
                "- Incorrect options should represent sophisticated, deceptive misconceptions requiring precise mathematical elimination.\n"
            )
        elif clean_difficulty == "mixed":
            complexity_block = (
                "TARGET COMPLEXITY LEVEL: CALIBRATED BELL-CURVE EXAM (MIXED COMPLEXITY)\n"
                "- Distribute questions along a calibrated difficulty curve across the exam:\n"
                "  * Approximately 20% Easy foundational questions testing definitions and direct formulas.\n"
                "  * Approximately 50% Medium application questions testing 1-step traces, mechanics, and tradeoffs.\n"
                "  * Approximately 30% Hard analytical challenge questions testing failure modes, paradoxes, and edge-cases.\n"
            )
        else:
            complexity_block = (
                "TARGET COMPLEXITY LEVEL: MEDIUM / STANDARD UNIVERSITY EXAM\n"
                "- Balance questions across 1-step quantitative trace calculations, failure modes, trade-offs, and paradigm fits.\n"
                "- Incorrect options should test genuine common student calculation errors and theoretical pitfalls.\n"
            )

        if clean_qtypes == "mcq":
            qtypes_block = (
                "4. Question Types: 100% MULTIPLE CHOICE QUESTIONS (MCQ only):\n"
                "   - Every single question MUST be of type 'mcq' testing mechanisms, calculations, and trade-offs.\n"
                "   - Do NOT generate any fill_in_the_blank questions; set blank_answer to empty string.\n"
            )
        elif clean_qtypes == "fill_in_the_blank":
            qtypes_block = (
                "4. Question Types: 100% FILL IN THE BLANK:\n"
                "   - Every single question MUST be of type 'fill_in_the_blank'.\n"
                "   - The question stem MUST contain '_____' and have a corresponding non-empty 'blank_answer' matching the correct option.\n"
            )
        else:
            qtypes_block = (
                "4. Question Types (Balanced Mix of MCQ & Fill-in-the-Blank):\n"
                "   - 'mcq': Multiple Choice Question testing mechanisms, numerical evaluations, trade-offs, or paradoxes.\n"
                "   - 'fill_in_the_blank': Sentence with '_____' testing an essential technical term, equation keyword, or variable, with 4 plausible options including the correct fill-in term.\n"
            )

        system_prompt = (
            "You are an expert university professor and rigorous comprehensive exam creator.\n"
            f"Your task is to generate an academically rigorous, balanced {target_count}-question course exam testing concepts across ALL {num_lectures} lectures in '{clean_course}'.\n"
            f"Exam Specifications: Total Questions = {target_count}, Marks per Question = 0.5 (Total Exam Marks = {round(target_count * 0.5, 1)}), Duration = {target_duration} minutes.\n"
            f"{complexity_block}\n\n"
            "Strict Guidelines:\n"
            f"1. Equal Representation Across All Lectures: Distribute questions evenly from Lecture 1 through Lecture {num_lectures} in chronological order. "
            f"Ensure at least {per_lecture_min} question(s) is dedicated to each lecture. Do NOT bias questions toward the latest lecture; every single lecture must be represented.\n"
            "2. Five Universal Academic Question Archetypes (distribute questions across these 5 styles):\n"
            "   - Archetype 1: Concrete Micro-Calculation / 1-Step Trace (~35-40% of questions): Provide 2-4 concrete numerical values, small coordinates, or a simple parameter vector. Ask the student to compute the exact numerical outcome of 1 step/iteration, an affine evaluation, or a metric.\n"
            "   - Archetype 2: Failure Mode & Boundary Anomaly (~20% of questions): Present a concrete scenario where an algorithm, equation, or model produces an unexpected, invalid, or suboptimal output (e.g. unbounded values, undefined division, non-convergence). Ask which fundamental assumption was violated.\n"
            "   - Archetype 3: Metric Pitfall & Diagnostic Paradox (~15% of questions): Present a scenario where a naive metric looks deceptively good or bad (e.g. the accuracy paradox with imbalanced classes, arithmetic vs harmonic means, or nominal vs real rates). Test why the metric misleads and which metric must be monitored.\n"
            "   - Archetype 4: Problem-to-Paradigm Fit (~15% of questions): Describe 2 contrasting problem constraints and ask which algorithmic paradigm, objective function, or system design is justified.\n"
            "   - Archetype 5: Theoretical Mechanics & Invariants (~10% of questions): Test structural properties like convexity vs local minima, linear independence, invariant transformations, or duality.\n"
            "3. Diagnostic Distractors: Every incorrect option must represent a realistic student calculation mistake or genuine theoretical misconception (e.g. inverted ratios, arithmetic instead of harmonic mean, confusing update counts), NEVER obviously absurd filler.\n"
            f"{qtypes_block}"
            "5. Concept-First Framing: Each question must directly test academic theory, algorithms, equations, or definitions. "
            "STRICTLY FORBIDDEN: NEVER use episodic phrasing, lecture titles, or speaker remarks in the question stem (NEVER write 'In Lecture 2...', 'According to the video...', 'At 15:30...'). The question must be standalone.\n"
            "   STRICTLY PROHIBITED: NO COURSE LOGISTICS, EXAM PATTERNS, OR ADMINISTRATIVE HOUSEKEEPING. "
            "Completely exclude all questions testing course logistics, administrative announcements, mid-term/mid-semester/final examination question formats or patterns (e.g. MCQ vs subjective, negative marking, question counts), syllabus boundaries/coverage for upcoming exams (e.g. 'topics covered up to...', 'excluding advanced topics...'), assignment deadlines, submission portals, grading schemes, or office hours. "
            "Every single question must test 100% technical, conceptual, algorithmic, or mathematical subject matter.\n"
            "6. Formulas & Clean Math (STRICT JSON ESCAPING): Format all math expressions, variables, Greek symbols, and equations with standard LaTeX ($...$ for inline or $$...$$ for display). CRITICAL: Because your output is JSON, you MUST double-escape every LaTeX backslash inside JSON strings as `\\\\` (e.g. `\"$E=mc^2$\"`, `\"$W^T x + b$\"`, `\"$\\\\theta - \\\\eta \\\\times \\\\text{gradient}$\"`, `\"$\\\\mathcal{O}(n \\\\log n)$\"`), and NEVER omit the leading backslash on Greek letters or math commands. NEVER duplicate variable characters.\n"
            "7. Balanced Answer Distribution: Distribute correct answers evenly across all four options (A, B, C, D).\n"
            "8. Question Schema:\n"
            "   - 'id': integer (1, 2, ...)\n"
            "   - 'type': 'mcq' or 'fill_in_the_blank'\n"
            "   - 'question': clear question text (must contain '_____' if type is 'fill_in_the_blank')\n"
            "   - 'options': array of exactly 4 strings\n"
            "   - 'correct_index': integer (0, 1, 2, or 3)\n"
            "   - 'blank_answer': string (the correct term that fills the blank if fill_in_the_blank, matching options[correct_index]; empty string for mcq)\n"
            "   - 'marks': 0.5\n"
            "   - 'explanation': thorough pedagogical explanation citing the lecture title and key concept with LaTeX math\n"
            "   - 'lecture_id': exact video_id of the lecture this question tests\n"
            "   - 'lecture_title': title of the lecture this question tests\n"
            "   - 'timestamp': timestamp string (e.g. '12:30')\n"
            "   - 'difficulty': 'easy', 'medium', or 'hard'\n\n"
            f"{guidance_section}"
            "9. Return ONLY a single valid JSON object matching this schema:\n"
            "{\n"
            '  "questions": [\n'
            '    {\n'
            '      "id": 1,\n'
            '      "type": "mcq",\n'
            '      "question": "Which objective function minimizes...",\n'
            '      "options": ["Option A", "Option B", "Option C", "Option D"],\n'
            '      "correct_index": 1,\n'
            '      "blank_answer": "",\n'
            '      "marks": 0.5,\n'
            '      "explanation": "...",\n'
            '      "lecture_id": "...",\n'
            '      "lecture_title": "...",\n'
            '      "timestamp": "10:15",\n'
            '      "difficulty": "medium"\n'
            '    },\n'
            '    {\n'
            '      "id": 2,\n'
            '      "type": "fill_in_the_blank",\n'
            '      "question": "In sequence modeling, _____ is applied to dynamically weight token relationships across all time steps.",\n'
            '      "options": ["Self-Attention", "Dropout", "Gradient Clipping", "Batch Normalization"],\n'
            '      "correct_index": 0,\n'
            '      "blank_answer": "Self-Attention",\n'
            '      "marks": 0.5,\n'
            '      "explanation": "Self-attention dynamically calculates token importance...",\n'
            '      "lecture_id": "...",\n'
            '      "lecture_title": "...",\n'
            '      "timestamp": "24:30",\n'
            '      "difficulty": "medium"\n'
            '    }\n'
            '  ]\n'
            "}"
        )
        blueprint_block = ""
        ref_questions_for_dedup: List[Dict[str, Any]] = []
        if isinstance(lms_blueprint, dict) and lms_blueprint.get("prompt_instructions"):
            blueprint_block = "\n" + str(lms_blueprint["prompt_instructions"])
            ref_questions_for_dedup = lms_blueprint.get("reference_questions") or []

        user_prompt = (
            f"Course: {clean_course}\nTotal Lectures: {num_lectures}\n"
            f"{blueprint_block}\n"
            f"Course Lecture Materials (Summaries & Tested Concepts):\n{course_context}"
        )

        def _clean_and_parse_course_json(raw_text: str) -> Optional[List[Dict[str, Any]]]:
            if not raw_text:
                return None
            try:
                data = safe_json_loads_with_latex(raw_text)
            except Exception:
                return None

            raw_qs = data.get("questions") if isinstance(data, dict) else (data if isinstance(data, list) else None)
            if not isinstance(raw_qs, list) or len(raw_qs) == 0:
                return None

            cleaned_qs = []
            for q in raw_qs:
                validated = self._validate_and_sanitize_question(q)
                if not validated:
                    continue
                q_text, shuffled_opts, balanced_idx = validated

                q_type = str(q.get("type") or "").strip().lower()
                if q_type not in ("mcq", "fill_in_the_blank"):
                    q_type = "fill_in_the_blank" if ("_____" in q_text or "___" in q_text) else "mcq"

                blank_ans = repair_corrupted_latex_text(str(q.get("blank_answer") or "")).strip()
                if q_type == "fill_in_the_blank" and not blank_ans:
                    blank_ans = shuffled_opts[balanced_idx]

                ts = str(q.get("timestamp") or "00:00").strip().replace("[", "").replace("]", "")
                lect_id = str(q.get("lecture_id") or "").strip()
                lect_title = str(q.get("lecture_title") or "").strip()

                if not lect_id or not lect_title:
                    fallback_lect = valid_lectures[len(cleaned_qs) % len(valid_lectures)]
                    lect_id = lect_id or fallback_lect["video_id"]
                    lect_title = lect_title or fallback_lect["title"]

                explanation = repair_corrupted_latex_text(str(q.get("explanation") or f"Taught in '{lect_title}' at [{ts}].")).strip()
                diff = str(q.get("difficulty") or (clean_difficulty if clean_difficulty != "mixed" else "medium")).lower().strip()
                if diff not in ("easy", "medium", "hard"):
                    diff = "medium" if clean_difficulty == "mixed" else clean_difficulty

                cleaned_qs.append({
                    "id": len(cleaned_qs) + 1,
                    "type": q_type,
                    "question": q_text,
                    "options": shuffled_opts,
                    "correct_index": balanced_idx,
                    "blank_answer": blank_ans if q_type == "fill_in_the_blank" else "",
                    "marks": 0.5,
                    "explanation": explanation,
                    "lecture_id": lect_id,
                    "lecture_title": lect_title,
                    "timestamp": ts,
                    "difficulty": diff
                })

            if ref_questions_for_dedup and cleaned_qs:
                from backend.lms_quiz_parser import filter_duplicate_lms_questions
                cleaned_qs = filter_duplicate_lms_questions(cleaned_qs, ref_questions_for_dedup)
                for idx_re, item_re in enumerate(cleaned_qs, start=1):
                    item_re["id"] = idx_re

            return cleaned_qs[:target_count] if len(cleaned_qs) > 0 else None

        # 1. Groq
        if groq_key:
            for model_name in self.DEFAULT_GROQ_MODELS:
                try:
                    payload = {
                        "model": model_name,
                        "messages": [
                            {"role": "system", "content": system_prompt},
                            {"role": "user", "content": user_prompt}
                        ],
                        "response_format": {"type": "json_object"},
                        "temperature": 0.3,
                        "max_tokens": 8192
                    }
                    r = requests.post(
                        "https://api.groq.com/openai/v1/chat/completions",
                        headers={"Authorization": f"Bearer {groq_key}", "Content-Type": "application/json"},
                        json=payload,
                        timeout=90
                    )
                    if r.status_code == 200:
                        content = r.json()["choices"][0]["message"]["content"]
                        parsed = _clean_and_parse_course_json(content)
                        if parsed:
                            return {
                                "course_name": clean_course,
                                "course_slug": course_slug,
                                "lecture_count": num_lectures,
                                "questions": parsed,
                                "total_questions": len(parsed),
                                "marks_per_question": 0.5,
                                "total_marks": round(len(parsed) * 0.5, 1),
                                "duration_minutes": target_duration,
                                "difficulty": clean_difficulty,
                                "question_types": clean_qtypes,
                                "model": f"Groq {model_name}",
                                "generated_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
                            }
                except Exception as e:
                    print(f"⚠️ [Groq Course Quiz Warning] {e}")

        # 2. Gemini
        if gemini_key:
            for model_name in self.DEFAULT_GEMINI_MODELS:
                try:
                    payload = {
                        "contents": [{"role": "user", "parts": [{"text": user_prompt}]}],
                        "systemInstruction": {"parts": [{"text": system_prompt}]},
                        "generationConfig": {"temperature": 0.3, "responseMimeType": "application/json", "maxOutputTokens": 8192}
                    }
                    api_url = f"https://generativelanguage.googleapis.com/v1beta/models/{model_name}:generateContent?key={gemini_key}"
                    resp = requests.post(api_url, headers={"Content-Type": "application/json"}, json=payload, timeout=90)
                    if resp.status_code == 200:
                        content = resp.json()["candidates"][0]["content"]["parts"][0]["text"]
                        parsed = _clean_and_parse_course_json(content)
                        if parsed:
                            return {
                                "course_name": clean_course,
                                "course_slug": course_slug,
                                "lecture_count": num_lectures,
                                "questions": parsed,
                                "total_questions": len(parsed),
                                "marks_per_question": 0.5,
                                "total_marks": round(len(parsed) * 0.5, 1),
                                "duration_minutes": target_duration,
                                "difficulty": clean_difficulty,
                                "question_types": clean_qtypes,
                                "model": f"Gemini {model_name}",
                                "generated_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
                            }
                except Exception as e:
                    print(f"⚠️ [Gemini Course Quiz Warning] {e}")

        raise RuntimeError(
            f"Unable to generate course quiz for '{clean_course}'. All configured AI models failed or returned invalid responses."
        )

    def generate_course_summary(
        self,
        course_name: str,
        lectures_data: List[Dict[str, Any]],
        progress_callback: Optional[Any] = None
    ) -> Dict[str, Any]:
        """
        Synthesize comprehensive course-level summary across all lectures in the course
        using saved lecture summaries (token-efficient, avoiding raw cue exhaustion).
        """
        import logging
        import requests

        cs_logger = logging.getLogger("lecturescribe.course_summary")

        def _emit(step_id: str, stage: str, title: str, detail: str = "", status: str = "running", duration_ms: Optional[int] = None) -> None:
            log_msg = f"[CourseSummary] [{stage}] {title}" + (f" — {detail}" if detail else "")
            if status in ("warn", "error"):
                cs_logger.warning(log_msg)
            else:
                cs_logger.info(log_msg)
            if callable(progress_callback):
                try:
                    progress_callback({
                        "id": step_id,
                        "stage": stage,
                        "title": title,
                        "detail": detail,
                        "status": status,
                        "duration_ms": duration_ms,
                        "timestamp": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
                    })
                except Exception:
                    pass

        t_prep = time.perf_counter()

        clean_course = str(course_name or "").strip()
        course_slug = re.sub(r'[^a-z0-9]+', '-', clean_course.lower()).strip('-')
        if not clean_course or not course_slug:
            raise ValueError("course_name is required.")
        groq_key = os.getenv("GROQ_API_KEY", "")
        gemini_key = os.getenv("GEMINI_API_KEY", "")

        valid_lectures = []
        for l in (lectures_data or []):
            vid = str(l.get("video_id") or l.get("videoId") or "").strip()
            ltitle = str(l.get("title") or l.get("video_title") or f"Lecture {vid}").strip()
            lsum = str(l.get("summary") or "").strip()
            cues = [c for c in (l.get("cues") or []) if (c.get("text") or "").strip()]
            valid_lectures.append({
                "video_id": vid,
                "title": ltitle,
                "summary": lsum,
                "cues": cues
            })

        if not valid_lectures:
            valid_lectures = [{
                "video_id": "overview",
                "title": f"{clean_course} Overview",
                "summary": f"Foundations, curriculum, and core topics of {clean_course}.",
                "cues": []
            }]

        valid_lectures.sort(
            key=lambda item: [int(part) if part.isdigit() else part.lower() for part in re.split(r'(\d+)', item.get("title", ""))]
        )
        num_lectures = len(valid_lectures)

        # Build token-efficient summary syllabus
        syllabus_blocks = []
        from_saved_summary = 0
        from_cue_fallback = 0
        for l_idx, lect in enumerate(valid_lectures):
            ltitle = lect["title"]
            vid = lect["video_id"]
            lsum = lect.get("summary") or ""
            if lsum:
                from_saved_summary += 1
            elif lect.get("cues"):
                from_cue_fallback += 1
                substantive = self._filter_substantive_cues(lect["cues"])
                lsum = " ".join([c.get("text", "").strip() for c in substantive[:20]])
            if not lsum:
                lsum = f"Core concepts and topics of {ltitle}."

            syllabus_blocks.append(
                f"=== LECTURE {l_idx + 1}: {ltitle} (Video ID: {vid}) ===\n"
                f"{lsum[:2500]}"
            )

        course_syllabus = "\n\n".join(syllabus_blocks)[:24000]
        est_tokens = max(1, len(course_syllabus) // 4)
        prep_ms = max(1, int(round((time.perf_counter() - t_prep) * 1000)))
        _emit(
            "prepare_syllabus",
            "prepare",
            f"Assembled syllabus across {num_lectures} lecture{'s' if num_lectures != 1 else ''}",
            f"{from_saved_summary} saved summaries, {from_cue_fallback} cue fallbacks · {len(course_syllabus):,} chars (~{est_tokens:,} tokens)",
            status="done",
            duration_ms=prep_ms,
        )

        system_prompt = (
            "You are a distinguished university professor and academic curriculum chair.\n"
            f"Your task is to synthesize an executive, comprehensive Course-Level Summary for '{clean_course}' across all {num_lectures} lectures.\n\n"
            "Requirements:\n"
            "1. Executive Course Overview: 2-3 substantive academic paragraphs introducing the course curriculum, major theoretical pillars, overarching methodologies, and real-world relevance.\n"
            "2. Thematic Progression & Modules: Group the lectures into 2-4 unified thematic modules describing how earlier concepts form the foundation for subsequent advanced topics.\n"
            "3. Core Equations, Theorems & Definitions: List 4-8 critical mathematical formulas, definitions, or algorithms with standard LaTeX ($...$ or $$...$$) and clean explanations.\n"
            "4. Lecture-by-Lecture Synopsis: For every lecture in chronological order, provide a clear 1-2 paragraph synopsis and 3-4 bulleted key takeaways.\n"
            "5. Master Exam Study Checklist: 6-10 high-yield topics, trade-offs, and conceptual comparisons students must master for comprehensive exams.\n"
            "6. Return ONLY a single valid JSON object matching this schema:\n"
            "{\n"
            '  "executive_summary": "Paragraph 1...\\n\\nParagraph 2...",\n'
            '  "thematic_modules": [\n'
            '    {\n'
            '      "module_title": "Module 1: Foundations...",\n'
            '      "lectures_covered": ["Lecture 1: Intro", "Lecture 2: ..."],\n'
            '      "key_takeaways": ["Takeaway 1", "Takeaway 2"],\n'
            '      "core_theories": "Synthesis of theories..."\n'
            '    }\n'
            '  ],\n'
            '  "core_formulas_and_definitions": [\n'
            '    {\n'
            '      "term": "Loss Function / Mechanism Name",\n'
            '      "name": "Loss Function / Mechanism Name",\n'
            '      "formula_or_def": "$$\\\\mathcal{L}_{\\\\theta} = \\\\frac{1}{m}\\\\sum_{i=1}^m (h_\\\\theta(x^{(i)}) - y^{(i)})^2$$",\n'
            '      "formula": "$$\\\\mathcal{L}_{\\\\theta} = \\\\frac{1}{m}\\\\sum_{i=1}^m (h_\\\\theta(x^{(i)}) - y^{(i)})^2$$",\n'
            '      "significance": "Optimization objective for empirical risk minimization.",\n'
            '      "description": "Optimization objective for empirical risk minimization."\n'
            '    }\n'
            '  ],\n'
            '  "lecture_summaries": [\n'
            '    {\n'
            '      "lecture_id": "...",\n'
            '      "lecture_title": "...",\n'
            '      "topics": ["K-Means", "PCA", "EM Algorithm"],\n'
            '      "synopsis": "1-2 paragraph overview of this lecture...",\n'
            '      "key_points": ["Point 1", "Point 2", "Point 3"]\n'
            '    }\n'
            '  ],\n'
            '  "master_exam_checklist": [\n'
            '    "Compare and contrast...",\n'
            '    "Derive the proof of..."\n'
            '  ]\n'
            "}"
        )
        user_prompt = f"Course: {clean_course}\nTotal Lectures: {num_lectures}\n\nLectures Synthesis Input:\n{course_syllabus}"

        def _clean_and_parse_course_summary_json(raw_text: str) -> Optional[Dict[str, Any]]:
            if not raw_text:
                return None
            try:
                data = safe_json_loads_with_latex(raw_text)
            except Exception:
                return None

            if not isinstance(data, dict):
                return None
            data = repair_latex_in_structure(data)

            exec_sum = str(data.get("executive_summary") or "").strip()
            if not exec_sum:
                return None

            raw_formulas = (
                data.get("core_formulas_and_definitions")
                or data.get("formulas_and_definitions")
                or data.get("formulas")
                or data.get("core_equations")
                or data.get("key_formulas")
                or []
            )
            normalized_formulas = []
            if isinstance(raw_formulas, list):
                for f in raw_formulas:
                    if isinstance(f, dict):
                        term = (
                            f.get("term")
                            or f.get("name")
                            or f.get("title")
                            or f.get("concept")
                            or f.get("formula_name")
                            or "Core Concept"
                        )
                        formula = (
                            f.get("formula_or_def")
                            or f.get("formula")
                            or f.get("equation")
                            or f.get("definition")
                            or f.get("math")
                            or ""
                        )
                        sig = (
                            f.get("significance")
                            or f.get("description")
                            or f.get("explanation")
                            or f.get("notes")
                            or ""
                        )
                        normalized_formulas.append({
                            "term": term,
                            "name": term,
                            "formula_or_def": formula,
                            "formula": formula,
                            "significance": sig,
                            "description": sig
                        })
                    elif isinstance(f, str) and f.strip():
                        normalized_formulas.append({
                            "term": "Key Formula / Definition",
                            "name": "Key Formula / Definition",
                            "formula_or_def": f.strip(),
                            "formula": f.strip(),
                            "significance": "",
                            "description": ""
                        })

            from backend.database import extract_lecture_topics
            raw_lec_summaries = data.get("lecture_summaries") if isinstance(data.get("lecture_summaries"), list) else []
            normalized_lec_summaries = []
            for ls_item in raw_lec_summaries:
                if isinstance(ls_item, dict):
                    ls_copy = dict(ls_item)
                    ls_copy["topics"] = extract_lecture_topics(
                        course_summary_entry=ls_copy,
                        explicit_topics=ls_copy.get("topics") or ls_copy.get("key_topics"),
                    )
                    normalized_lec_summaries.append(ls_copy)

            return {
                "course_name": clean_course,
                "course_slug": course_slug,
                "lecture_count": num_lectures,
                "executive_summary": exec_sum,
                "thematic_modules": data.get("thematic_modules") if isinstance(data.get("thematic_modules"), list) else [],
                "core_formulas_and_definitions": normalized_formulas,
                "lecture_summaries": normalized_lec_summaries,
                "master_exam_checklist": data.get("master_exam_checklist") if isinstance(data.get("master_exam_checklist"), list) else []
            }

        # 1. Groq
        if groq_key:
            for model_name in self.DEFAULT_GROQ_MODELS:
                step_id = f"llm_groq_{model_name}"
                t_model = time.perf_counter()
                _emit(
                    step_id,
                    "llm",
                    f"Synthesizing with Groq {model_name}",
                    "Generating executive overview, thematic modules, formulas, and exam checklist...",
                    status="running",
                )
                try:
                    payload = {
                        "model": model_name,
                        "messages": [
                            {"role": "system", "content": system_prompt},
                            {"role": "user", "content": user_prompt}
                        ],
                        "response_format": {"type": "json_object"},
                        "temperature": 0.3,
                        "max_tokens": 4096
                    }
                    r = requests.post(
                        "https://api.groq.com/openai/v1/chat/completions",
                        headers={"Authorization": f"Bearer {groq_key}", "Content-Type": "application/json"},
                        json=payload,
                        timeout=90
                    )
                    m_ms = max(1, int(round((time.perf_counter() - t_model) * 1000)))
                    if r.status_code == 200:
                        content = r.json()["choices"][0]["message"]["content"]
                        parsed = _clean_and_parse_course_summary_json(content)
                        if parsed:
                            parsed["model"] = f"Groq {model_name}"
                            parsed["generated_at"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
                            _emit(
                                step_id,
                                "llm",
                                f"Synthesized with Groq {model_name}",
                                f"{len(parsed['thematic_modules'])} modules · {len(parsed['core_formulas_and_definitions'])} formulas · {len(parsed['lecture_summaries'])} lectures · {len(parsed['master_exam_checklist'])} exam items",
                                status="done",
                                duration_ms=m_ms,
                            )
                            return parsed
                        _emit(
                            step_id,
                            "llm",
                            f"Groq {model_name} returned invalid JSON",
                            "Trying next fallback model...",
                            status="warn",
                            duration_ms=m_ms,
                        )
                    else:
                        err_snippet = (r.text or "")[:140].replace("\n", " ")
                        _emit(
                            step_id,
                            "llm",
                            f"Groq {model_name} failed (HTTP {r.status_code})",
                            err_snippet or "Falling back to next model...",
                            status="warn",
                            duration_ms=m_ms,
                        )
                except Exception as e:
                    m_ms = max(1, int(round((time.perf_counter() - t_model) * 1000)))
                    _emit(
                        step_id,
                        "llm",
                        f"Groq {model_name} error",
                        str(e)[:160],
                        status="warn",
                        duration_ms=m_ms,
                    )
                    print(f"⚠️ [Groq Course Summary Warning] {e}")

        # 2. Gemini
        if gemini_key:
            for model_name in self.DEFAULT_GEMINI_MODELS:
                step_id = f"llm_gemini_{model_name}"
                t_model = time.perf_counter()
                _emit(
                    step_id,
                    "llm",
                    f"Synthesizing with Gemini {model_name}",
                    "Generating executive overview, thematic modules, formulas, and exam checklist...",
                    status="running",
                )
                try:
                    payload = {
                        "contents": [{"role": "user", "parts": [{"text": user_prompt}]}],
                        "systemInstruction": {"parts": [{"text": system_prompt}]},
                        "generationConfig": {"temperature": 0.3, "responseMimeType": "application/json", "maxOutputTokens": 4096}
                    }
                    api_url = f"https://generativelanguage.googleapis.com/v1beta/models/{model_name}:generateContent?key={gemini_key}"
                    resp = requests.post(api_url, headers={"Content-Type": "application/json"}, json=payload, timeout=90)
                    m_ms = max(1, int(round((time.perf_counter() - t_model) * 1000)))
                    if resp.status_code == 200:
                        content = resp.json()["candidates"][0]["content"]["parts"][0]["text"]
                        parsed = _clean_and_parse_course_summary_json(content)
                        if parsed:
                            parsed["model"] = f"Gemini {model_name}"
                            parsed["generated_at"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
                            _emit(
                                step_id,
                                "llm",
                                f"Synthesized with Gemini {model_name}",
                                f"{len(parsed['thematic_modules'])} modules · {len(parsed['core_formulas_and_definitions'])} formulas · {len(parsed['lecture_summaries'])} lectures · {len(parsed['master_exam_checklist'])} exam items",
                                status="done",
                                duration_ms=m_ms,
                            )
                            return parsed
                        _emit(
                            step_id,
                            "llm",
                            f"Gemini {model_name} returned invalid JSON",
                            "Trying next fallback model...",
                            status="warn",
                            duration_ms=m_ms,
                        )
                    else:
                        err_snippet = (resp.text or "")[:140].replace("\n", " ")
                        _emit(
                            step_id,
                            "llm",
                            f"Gemini {model_name} failed (HTTP {resp.status_code})",
                            err_snippet or "Falling back to next model...",
                            status="warn",
                            duration_ms=m_ms,
                        )
                except Exception as e:
                    m_ms = max(1, int(round((time.perf_counter() - t_model) * 1000)))
                    _emit(
                        step_id,
                        "llm",
                        f"Gemini {model_name} error",
                        str(e)[:160],
                        status="warn",
                        duration_ms=m_ms,
                    )
                    print(f"⚠️ [Gemini Course Summary Warning] {e}")

        _emit(
            "llm_exhausted",
            "error",
            "All AI models failed to generate course summary",
            f"Tried Groq ({len(self.DEFAULT_GROQ_MODELS) if groq_key else 0}) and Gemini ({len(self.DEFAULT_GEMINI_MODELS) if gemini_key else 0}) models",
            status="error",
        )
        raise RuntimeError(
            f"Unable to generate course summary for '{clean_course}'. All configured AI models failed or returned invalid responses."
        )

    def generate_detailed_quiz_explanation(
        self,
        video_id: str,
        lecture_title: str,
        question: str,
        options: List[str],
        correct_index: int,
        explanation: str,
        timestamp: str,
        cues: Optional[List[Dict[str, str]]] = None
    ) -> Dict[str, Any]:
        """
        Generate comprehensive detailed explanation for a quiz question using RAG.
        Combines lecture transcript context, course-wide search, and web search.
        """
        import requests

        clean_vid = str(video_id or "").strip()
        title = lecture_title or "Active Lecture"
        question = repair_corrupted_latex_text(str(question or ""))
        options = [repair_corrupted_latex_text(str(opt)) for opt in (options or [])]
        explanation = repair_corrupted_latex_text(str(explanation or ""))
        groq_key = os.getenv("GROQ_API_KEY", "")
        gemini_key = os.getenv("GEMINI_API_KEY", "")

        # Get lecture cues if not provided
        if not cues:
            try:
                from backend.database import db_manager
                saved = db_manager.get_saved_video(clean_vid)
                cues = saved.get("cues", []) if saved else []
            except Exception:
                cues = []

        # 1. Extract transcript context around the timestamp
        transcript_context = ""
        if cues and timestamp:
            try:
                ts_sec = self._parse_timestamp(timestamp)
                # Get context window: 2 minutes before to 2 minutes after
                window_start = max(0, ts_sec - 120)
                window_end = ts_sec + 120

                window_cues = []
                for c in cues:
                    cue_time = self._parse_timestamp(c.get("time", "00:00"))
                    if window_start <= cue_time <= window_end:
                        window_cues.append(f"[{c.get('time', '00:00')}] {c.get('text', '')}")

                if window_cues:
                    transcript_context = "\n".join(window_cues)
            except Exception as e:
                print(f"⚠️ [Explanation Context Warning] Could not extract transcript context: {e}")

        # 2. Search course lectures for related concepts
        course_context = ""
        try:
            # Extract key terms from the question
            key_terms = re.findall(r'\b[a-zA-Z]{3,}\b', question)
            if key_terms:
                search_query = " ".join(key_terms[:5])
                course_res, _, _ = self.execute_tool(
                    "search_course_lectures",
                    {"query": search_query, "top_k": 3},
                    clean_vid,
                    title
                )
                if course_res and course_res != "[]":
                    course_context = course_res
        except Exception as e:
            print(f"⚠️ [Course Context Warning] {e}")

        # 3. Search web for academic context
        web_context = ""
        try:
            search_query = f"{question} {options[correct_index] if correct_index < len(options) else ''}"
            web_res, _, web_sources = self.execute_tool(
                "search_web_context",
                {"search_query": search_query},
                clean_vid,
                title
            )
            if web_res and web_res != "[]":
                web_context = web_res
        except Exception as e:
            print(f"⚠️ [Web Context Warning] {e}")

        # Build the system prompt
        system_prompt = (
            f"You are an expert Academic AI Tutor for the lecture: '{title}'.\n"
            "Your task is to generate a comprehensive, detailed explanation for a quiz question that a student got wrong.\n\n"
            "Strict Guidelines:\n"
            "1. Structure: Organize your explanation into clear sections:\n"
            "   - **Question Analysis**: Briefly restate what the question is asking\n"
            "   - **Correct Answer**: Clearly state the correct option and why it's correct\n"
            "   - **Why Other Options Are Wrong**: Explain why each incorrect option is incorrect\n"
            "   - **Lecture Context**: Explain how this concept was taught in the lecture with specific references\n"
            "   - **Key Concepts**: Break down the underlying concepts, formulas, or principles\n"
            "   - **Related Topics**: Mention related concepts from other lectures if applicable\n"
            "2. Use the provided transcript context to ground your explanation in what the professor actually said\n"
            "3. Format all math expressions, variables, and equations with standard LaTeX ($...$ for inline or $$...$$ for display)\n"
            "4. If web sources are provided, cite them as [Source Name](URL)\n"
            "5. Be thorough but clear - explain step-by-step so a student can understand\n"
            "6. Include the exact timestamp from the lecture where this was discussed\n"
        )

        user_prompt = f"""Generate a detailed explanation for this quiz question:

**Question**: {question}

**Options**:
"""
        for i, opt in enumerate(options):
            marker = "✓ (CORRECT)" if i == correct_index else "✗"
            user_prompt += f"- {chr(65+i)}. {opt} {marker}\n"

        user_prompt += f"""
**Brief Explanation**: {explanation}

**Timestamp**: {timestamp}

**Transcript Context Around Timestamp**:
{transcript_context if transcript_context else "No transcript context available"}

**Related Course Lecture Context**:
{course_context if course_context else "No additional course context found"}

**Web Academic Sources**:
{web_context if web_context else "No web sources found"}

Please provide a comprehensive, detailed explanation that helps the student understand this concept deeply."""

        # Try Groq first
        if groq_key:
            for model_name in self.DEFAULT_GROQ_MODELS:
                try:
                    payload = {
                        "model": model_name,
                        "messages": [
                            {"role": "system", "content": system_prompt},
                            {"role": "user", "content": user_prompt}
                        ],
                        "temperature": 0.4,
                        "max_tokens": 2048
                    }
                    r = requests.post(
                        "https://api.groq.com/openai/v1/chat/completions",
                        headers={"Authorization": f"Bearer {groq_key}", "Content-Type": "application/json"},
                        json=payload,
                        timeout=60
                    )
                    if r.status_code == 200:
                        detailed_explanation = repair_corrupted_latex_text(r.json()["choices"][0]["message"]["content"].strip())
                        return {
                            "detailed_explanation": detailed_explanation,
                            "model": f"Groq {model_name}",
                            "generated_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
                        }
                except Exception as e:
                    print(f"⚠️ [Groq Explanation Warning] {e}")

        # Try Gemini as fallback
        if gemini_key:
            for model_name in ["gemini-flash-lite-latest", "gemini-3.5-flash-lite", "gemini-3.1-flash-lite-preview", "gemini-3.8-flash"]:
                try:
                    payload = {
                        "contents": [{"role": "user", "parts": [{"text": user_prompt}]}],
                        "systemInstruction": {"parts": [{"text": system_prompt}]},
                        "generationConfig": {"temperature": 0.4, "maxOutputTokens": 2048}
                    }
                    api_url = f"https://generativelanguage.googleapis.com/v1beta/models/{model_name}:generateContent?key={gemini_key}"
                    resp = requests.post(api_url, headers={"Content-Type": "application/json"}, json=payload, timeout=60)
                    if resp.status_code == 200:
                        detailed_explanation = repair_corrupted_latex_text(resp.json()["candidates"][0]["content"]["parts"][0]["text"].strip())
                        return {
                            "detailed_explanation": detailed_explanation,
                            "model": f"Gemini {model_name}",
                            "generated_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
                        }
                except Exception as e:
                    print(f"⚠️ [Gemini Explanation Warning] {e}")

        # Fallback: enhance the brief explanation
        enhanced_explanation = f"""**Detailed Explanation**

**Question Analysis**
{question}

**Correct Answer**
Option {chr(65 + correct_index)} is correct: {options[correct_index] if correct_index < len(options) else ''}

**Why This Is Correct**
{explanation}

**Lecture Context**
This concept was discussed at timestamp {timestamp} in the lecture "{title}".

**Note**: Enhanced explanation generated - full RAG context unavailable due to LLM errors. Please try regenerating later.
"""
        return {
            "detailed_explanation": enhanced_explanation,
            "model": "Fallback Enhanced",
            "generated_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
        }

    @staticmethod
    def check_llm_connectivity() -> Dict[str, Any]:
        """Probes Groq and Gemini connectivity and intent router status."""
        import requests
        results = {}
        active = None
        configured_count = 0

        probes = [
            (
                "groq",
                "Groq GPT-OSS 120B",
                os.getenv("GROQ_API_KEY", ""),
                "https://api.groq.com/openai/v1/models",
                {"Authorization": f"Bearer {os.getenv('GROQ_API_KEY', '')}"}
            ),
            (
                "gemini",
                "Gemini 3.8 Flash",
                os.getenv("GEMINI_API_KEY", ""),
                f"https://generativelanguage.googleapis.com/v1beta/models?key={os.getenv('GEMINI_API_KEY', '')}",
                {}
            ),
        ]

        for provider_key, display_name, key, probe_url, headers in probes:
            if not key:
                results[provider_key] = {"display": display_name, "configured": False, "reachable": False, "error": "API key not configured"}
                continue

            configured_count += 1
            t0 = time.time()
            reachable = False
            err_msg = None
            try:
                r = requests.get(probe_url, headers=headers, timeout=5)
                reachable = (r.status_code == 200)
                if not reachable:
                    err_msg = f"HTTP {r.status_code}"
            except Exception as exc:
                err_msg = str(exc)

            results[provider_key] = {
                "display": display_name,
                "configured": True,
                "reachable": reachable,
                "latency_ms": round((time.time() - t0) * 1000, 2) if reachable else None,
                "error": err_msg
            }
            if active is None and reachable:
                active = provider_key

        groq_key = os.getenv("GROQ_API_KEY", "")
        gemini_key = os.getenv("GEMINI_API_KEY", "")
        router_ready = bool(groq_key or gemini_key)
        results["intent_router"] = {
            "display": "Fast LLM Router (Groq 20B / Gemini)",
            "configured": router_ready,
            "reachable": results.get("groq", {}).get("reachable", False) or results.get("gemini", {}).get("reachable", False),
            "latency_ms": results.get("groq", {}).get("latency_ms") or results.get("gemini", {}).get("latency_ms"),
            "error": None if router_ready else "Missing GROQ_API_KEY and GEMINI_API_KEY"
        }

        return {
            "status": "ready" if any(r["reachable"] for k, r in results.items() if k != "intent_router") else "degraded",
            "active_provider": active,
            "configured_count": configured_count,
            "providers": results
        }


pinecone_rag_engine = Llama3PineconeRAGStore()
