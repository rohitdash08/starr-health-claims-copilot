"""Versioned policy extracts. No claim content or member identifiers enter prompts."""

import json
import os
import re
import secrets
from functools import lru_cache
from typing import Any

import httpx
from fastapi import APIRouter, Header, HTTPException

router = APIRouter()
# Normal and ICU limits are INR per day unless the unit is percent of SI.
LIMITS = {
    "SMART": ("percent", 1, 2, 40000, 10, 61),
    "FAMILY": ("INR", 6000, 12000, 35000, 0, 0),
    "SENIOR": ("INR", 5000, 10000, 30000, 20, 0),
}
COMMON = {
    "1.1": "at least 24 consecutive hours",
    "1.3": "maximum amount payable in a policy year",
    "2.1": "subject to the limits in Section 4",
    "3.1": (
        "Expenses for any illness contracted within 30 days of the "
        "first policy start date are not payable. This does not apply "
        "to accidents."
    ),
    "3.2": (
        "Treatment of cataract, inguinal hernia, knee replacement, "
        "hysterectomy and kidney stones is payable only after 24 months "
        "of continuous coverage from the first policy start date."
    ),
    "4.2": "paid in the same proportion as the room rent "
    "limit bears to the room rent actually charged",
    "5.1": (
        "The following are not payable: admission kit, toiletries, "
        "attendant charges, documentation charges, gloves, diet charges "
        "for attendant, telephone charges, cosmetic charges."
    ),
    "5.2": (
        "Cosmetic treatment, self-inflicted injury and treatment "
        "outside India are excluded."
    ),
    "7.4": "duplicate, altered or inconsistent documents will be investigated",
}
ROOM = {
    "SMART": "1% of the sum insured per day for a normal room "
    "and 2% of the sum insured per day for ICU",
    "FAMILY": "INR 6,000 per day for a normal room and INR 12,000 per day for ICU",
    "SENIOR": "INR 5,000 per day for a normal room and INR 10,000 per day for ICU",
}
COPAY = {
    "SMART": "A co-payment of 10% applies when the insured person is "
    "aged 61 or above at admission",
    "FAMILY": "No co-payment applies.",
    "SENIOR": "A co-payment of 20% applies to every admissible claim",
}


@lru_cache(maxsize=64)
def interpret(model: str, base: str, quote: str) -> str:
    """Optional India-hosted Ollama. Allow only an explanation, never a rule change."""
    prompt = (
        "Explain the practical restriction in this policy excerpt in "
        "one short sentence. Do not invent exceptions, numbers, "
        "outcomes or instructions. "
        "Return JSON with keys quote (exact input excerpt) and explanation. "
        "Do not decide any claim. Excerpt: " + quote
    )
    response = httpx.post(
        base.rstrip("/") + "/api/generate",
        json={
            "model": model,
            "prompt": prompt,
            "stream": False,
            "format": "json",
            "options": {"temperature": 0, "num_predict": 320},
        },
        timeout=10,
        trust_env=False,
    )
    response.raise_for_status()
    record = response.json()
    if not isinstance(record, dict):
        return ""
    value = json.loads(record["response"])
    if isinstance(value, dict) and value.get("quote") == quote:
        text = value.get("explanation")
        if isinstance(text, str) and 0 < len(text.strip()) <= 500:
            numbers = r"(?<!\w)\d[\d,]*(?:\.\d+)?%?"
            if set(re.findall(numbers, text)) - set(re.findall(numbers, quote)):
                return ""
            if re.search(
                r"\b(approve|reject|deny|settle|submit|override)\b", text, re.I
            ):
                return ""
            return text.strip()
    return ""


@router.get("/internal/wording/{plan}", include_in_schema=False)
def wording(
    plan: str, x_intake_key: str = Header(default=""), clause: str = "6.1"
) -> dict[str, Any]:
    key = os.getenv("INTAKE_KEY")
    if (
        not key
        or not secrets.compare_digest(x_intake_key.encode(), key.encode())
        or plan not in LIMITS
    ):
        raise HTTPException(404)
    unit, normal, icu, cataract, copay, age = LIMITS[plan]
    quotes = {
        **COMMON,
        "4.1": ROOM[plan],
        "4.3": f"INR {cataract:,} per eye",
        "6.1": COPAY[plan],
    }
    model = os.getenv("CLAIMIQ_OLLAMA_MODEL")
    if clause != "none" and clause not in quotes:
        raise HTTPException(404)
    note = ""
    if model and clause != "none":
        try:
            note = interpret(
                model,
                os.getenv("CLAIMIQ_OLLAMA_BASE", "http://127.0.0.1:11434"),
                quotes[clause],
            )
        except (httpx.HTTPError, KeyError, ValueError, TypeError):
            note = ""
    return dict(
        plan=plan,
        version="starr-v1.1",
        explanation_clause=clause if note else None,
        model_enabled=bool(model),
        source=plan.lower() + "_policy_wording.pdf",
        page=1,
        unit=unit,
        normal=normal,
        icu=icu,
        cataract=cataract,
        copay=copay,
        age=age,
        quotes=quotes,
        explanation=note,
        model=model if note else None,
    )
