from __future__ import annotations

import json
import os
import time
import hashlib
from typing import List, Dict, Tuple, Optional
from urllib import request
from app.utils.tls import make_ssl_context


# --- Lightweight TTL cache for LLM calls (per-process) ---
_CACHE: Dict[str, Tuple[float, str]] = {}
_CACHE_MAX = int(os.environ.get("MEDMIND_COACH_CACHE_MAX", "64") or "64")
_CACHE_TTL = int(os.environ.get("MEDMIND_COACH_CACHE_TTL", "600") or "600")  # seconds


def _cache_get(key: str) -> Optional[str]:
    now = time.time()
    v = _CACHE.get(key)
    if not v:
        return None
    ts, val = v
    if now - ts > _CACHE_TTL:
        # expired
        try:
            del _CACHE[key]
        except Exception:
            pass
        return None
    return val


def _cache_set(key: str, value: str) -> None:
    # prune if over budget (simple random-ish pruning)
    if len(_CACHE) >= _CACHE_MAX:
        # Delete approximately 1/4 oldest entries
        items = sorted(_CACHE.items(), key=lambda kv: kv[1][0])
        for k, _ in items[: max(1, len(items) // 4)]:
            try:
                del _CACHE[k]
            except Exception:
                pass
    _CACHE[key] = (time.time(), value)


def _http_post(url: str, headers: Dict[str, str], payload: Dict, timeout: int = 15) -> Dict:
    data = json.dumps(payload).encode("utf-8")
    req = request.Request(url, data=data, headers=headers, method="POST")
    ctx = make_ssl_context()
    with request.urlopen(req, timeout=timeout, context=ctx) as resp:
        body = resp.read()
        return json.loads(body.decode("utf-8"))


def try_groq_note(messages: List[Dict[str, str]], model: str = "llama-3.1-8b-instruct") -> str | None:
    api_key = os.environ.get("GROQ_API_KEY")
    if not api_key:
        return None
    try:
        model = os.environ.get("MEDMIND_COACH_MODEL", model)
        temp = float(os.environ.get("MEDMIND_COACH_TEMP", "0.9"))
        presence = float(os.environ.get("MEDMIND_COACH_PRESENCE", "0.3"))
        frequency = float(os.environ.get("MEDMIND_COACH_FREQUENCY", "0.2"))
        max_tokens = int(os.environ.get("MEDMIND_COACH_MAX_TOKENS", "300"))
        # Cache key based on model+params+messages
        key_raw = json.dumps(
            {
                "m": model,
                "t": temp,
                "pp": presence,
                "fp": frequency,
                "msgs": messages,
            },
            ensure_ascii=False,
            separators=(",", ":"),
            sort_keys=True,
        )
        key = "groq:" + hashlib.sha256(key_raw.encode("utf-8")).hexdigest()
        cached = _cache_get(key)
        if cached:
            return cached
        out = _http_post(
            "https://api.groq.com/openai/v1/chat/completions",
            headers={
                "Authorization": f"Bearer {api_key}",
                "Content-Type": "application/json",
            },
            payload={
                "model": model,
                "messages": messages,
                "temperature": temp,
                "presence_penalty": presence,
                "frequency_penalty": frequency,
                "max_tokens": max_tokens,
            },
            timeout=20,
        )
        result = out["choices"][0]["message"]["content"].strip()
        if result:
            _cache_set(key, result)
        return result
    except Exception as e:
        if os.environ.get("MEDMIND_DEBUG_LLM"):
            import traceback, sys
            print("[LLM][groq] request failed:", e, file=sys.stderr)
            traceback.print_exc()
        return None


def try_ollama_note(prompt: str, model: str = "llama3.1:8b-instruct") -> str | None:
    try:
        out = _http_post(
            "http://localhost:11434/api/generate",
            headers={"Content-Type": "application/json"},
            payload={
                "model": model,
                "prompt": prompt,
                "options": {"temperature": 0.7},
                "stream": False,
            },
            timeout=25,
        )
        # Ollama returns { response: str, ... }
        return (out.get("response") or "").strip()
    except Exception as e:
        if os.environ.get("MEDMIND_DEBUG_LLM"):
            import traceback, sys
            print("[LLM][ollama] request failed:", e, file=sys.stderr)
            traceback.print_exc()
        return None


def build_sleep_prompt(sessions: List[Dict]) -> List[Dict[str, str]]:
    # Basic stats for extra context
    durations = [int(s.get("duration_minutes", 0) or 0) for s in sessions]
    nights = len(sessions)
    avg = round(sum(durations) / nights, 1) if nights else 0.0
    user_payload = json.dumps(sessions, ensure_ascii=False, separators=(",", ":"))
    user_text = (
        "You are a friendly sleep coach. Summarize recent sleep in 1 short paragraph,"
        " then give 3 concise, actionable non-medical tips as bullet points."
        " Be varied across runs, adapt to consistency and average duration, and avoid generic filler."
        f" Context: nights={nights}, avg_minutes={avg}. Data (JSON):\n" + user_payload
    )
    return [
        {
            "role": "system",
            "content": (
                "You are not a doctor; provide general wellness guidance only."
                " Keep replies under 140 words. Prefer 3 bullet points with varied tips."
                " If data is sparse (<5 nights), mention that suggestions are tentative."
            ),
        },
        {"role": "user", "content": user_text},
    ]


def coach_note_for_sessions(sessions: List[Dict]) -> Tuple[str, str]:
    """
    Returns (provider, note). Tries Groq first (if GROQ_API_KEY set), then Ollama local.
    If neither is available, returns a deterministic fallback note.
    """
    messages = build_sleep_prompt(sessions)
    note = try_groq_note(messages)
    if note:
        return ("groq", note)

    # Fallback to ollama using a simple prompt
    simple_prompt = messages[-1]["content"]
    note = try_ollama_note(simple_prompt)
    if note:
        return ("ollama", note)

    # Final fallback (no network / no provider): template note
    durations = [s.get("duration_minutes", 0) for s in sessions]
    avg = round(sum(durations) / len(durations), 1) if durations else 0
    nights = len(sessions)
    fallback = (
        f"Last {nights} nights averaged ~{avg} min. Aim for consistent bedtimes,"
        " wind down 60 min before bed, and keep wake time steady. Hydrate early,"
        " limit late caffeine/screens. This is general wellness advice, not medical."
    )
    return ("fallback", fallback)


def _messages_to_prompt(messages: List[Dict[str, str]]) -> str:
    # Convert chat messages to a simple transcript prompt for non-chat endpoints
    lines = []
    for m in messages:
        role = m.get("role", "user").capitalize()
        lines.append(f"{role}: {m.get('content','')}")
    lines.append("Assistant: ")
    return "\n".join(lines)


def coach_chat_reply(sessions: List[Dict], history: List[Dict[str, str]], user_message: str) -> Tuple[str, str]:
    """Chat-style reply with sessions context. Returns (provider, reply)."""
    context = json.dumps(sessions, ensure_ascii=False, separators=(",", ":"))
    sys = {
        "role": "system",
        "content": (
            "You are a friendly sleep coach. You are not a doctor; provide general wellness guidance only."
            " Be concise and supportive. Use the provided sleep data as context when helpful."
            " Do not repeat or paraphrase the user's message."
            " If helpful, ask one brief follow-up question; otherwise skip it."
        ),
    }
    ctx_user = {
        "role": "user",
        "content": f"Here is my recent sleep data (JSON). Use this as context when replying.\n{context}",
    }
    convo = [sys, ctx_user]
    # Keep last few turns to reduce token use
    if history:
        convo.extend(history[-8:])
    convo.append({"role": "user", "content": user_message})

    # Try Groq chat
    note = try_groq_note(convo)
    if note:
        return ("groq", note)
    # Fallback to Ollama using a combined prompt
    prompt = _messages_to_prompt(convo)
    note = try_ollama_note(prompt)
    if note:
        return ("ollama", note)

    # Final fallback (no model available). Create a concise, non-echoing reply
    from datetime import datetime
    import statistics

    durations = [int(s.get("duration_minutes", 0) or 0) for s in sessions]
    avg = round(sum(durations) / len(durations), 1) if durations else 0.0
    # Bedtime variability (UTC-based; rough but useful)
    def minutes_of_day(iso: str) -> int:
        try:
            dt = datetime.fromisoformat(iso.replace("Z", "+00:00"))
            return dt.hour * 60 + dt.minute
        except Exception:
            return 0
    bed_minutes = [minutes_of_day(s.get("start_time", "")) for s in sessions if s.get("start_time")]
    variability = 0
    if len(bed_minutes) >= 2:
        variability = max(bed_minutes) - min(bed_minutes)
    qualities = [q for q in [s.get("quality") for s in sessions] if isinstance(q, int)]
    min_quality = min(qualities) if qualities else None

    # Keyword-based tailoring (no echo)
    text = (user_message or "").lower()
    tips = []

    # Core tip based on average duration
    if avg < 420:
        tips.append("Gradually move bedtime earlier by 15–30 min each night until you average 7–9 hours.")
    elif avg > 540:
        tips.append("Keep a steady schedule and morning light exposure; avoid long lie‑ins to stabilize your rhythm.")
    else:
        tips.append("Protect a consistent 7–9 hour window with a 60‑minute wind‑down routine.")

    if variability and variability > 90:
        tips.append("Keep bed and wake times within a 60–90 minute window to improve consistency.")

    if min_quality is not None and min_quality <= 2:
        tips.append("Optimize the sleep environment: cool (17–19°C), dark, quiet; try a comfortable pillow and bedding.")

    if "paralysis" in text:
        tips.append("Stay well‑rested, manage stress, and try side‑sleeping; if episodes are frequent/severe, consider speaking with a clinician.")
    if "insomnia" in text or "can’t sleep" in text or "cant sleep" in text:
        tips.append("Keep a regular wind‑down, limit clock‑watching, and get out of bed if awake >20 min to reset.")
    if "caffeine" in text or "coffee" in text:
        tips.append("Avoid caffeine 8+ hours before bed; hydrate earlier in the day instead.")
    if "alcohol" in text:
        tips.append("Avoid alcohol close to bedtime; it fragments sleep later in the night.")
    if "nap" in text:
        tips.append("Keep naps to 20–30 minutes and avoid them after mid‑afternoon.")
    if "screen" in text or "phone" in text or "blue" in text:
        tips.append("Reduce screens/bright light in the last hour; use warm‑tone lighting and calming activities.")
    if "exercise" in text or "workout" in text:
        tips.append("Exercise regularly, ideally earlier in the day; avoid high‑intensity sessions within 2–3 hours of bedtime.")

    # Deduplicate and cap to 3 actionable items
    seen = set()
    unique_tips = []
    for t in tips:
        if t not in seen:
            seen.add(t)
            unique_tips.append(t)
        if len(unique_tips) == 3:
            break

    if not unique_tips:
        unique_tips = [
            "Keep a steady bedtime and wake time, and reduce screens in the final hour.",
            "Create a calm wind‑down (stretching, reading, or breathing) for ~20–30 minutes.",
            "Avoid late caffeine and heavy meals close to bedtime.",
        ][:3]

    header = f"Avg sleep ≈ {round(avg/60, 1)} h over {len(sessions)} nights."
    body = " • ".join(unique_tips)
    fallback = (
        f"{header} {body} This is general wellness guidance, not medical advice."
    )
    return ("fallback", fallback)
