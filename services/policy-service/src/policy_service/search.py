"""Exact cosine search over versioned, curated clause excerpts in India."""

import json
import logging
import math
import os
import re
import secrets
from typing import Any

import httpx
import psycopg
from fastapi import APIRouter, Header, HTTPException
from pydantic import BaseModel, Field

from .wording import LIMITS, wording

router = APIRouter()
MODEL = "all-minilm:latest"


def embed(texts: list[str]) -> list[str]:
    response = httpx.post(
        "http://ollama:11434/api/embed",
        json={"model": MODEL, "input": texts, "truncate": False, "keep_alive": "15m"},
        timeout=httpx.Timeout(90 if len(texts) > 1 else 14, connect=2),
        trust_env=False,
    )
    response.raise_for_status()
    rows = response.json()["embeddings"]
    if len(rows) != len(texts):
        raise ValueError("Embedding count")
    for v in rows:
        if len(v) != 384 or not all(math.isfinite(x) for x in v) or not any(v):
            raise ValueError("Invalid embedding")
    return [json.dumps(v, allow_nan=False) for v in rows]


def index() -> int:
    count = 0
    for plan in LIMITS:
        meta = wording(plan, os.environ["INTAKE_KEY"], "none")
        quotes = meta["quotes"]
        vectors = embed(list(quotes.values()))
        with psycopg.connect(connect_timeout=4) as db:
            for (code, text), vec in zip(quotes.items(), vectors, strict=True):
                db.execute(
                    """INSERT INTO app.policy_chunks
                    (plan,version,model,clause,quote,embedding)
                    VALUES(%s,%s,%s,%s,%s,%s::public.vector)
                    ON CONFLICT(plan,version,model,clause) DO UPDATE
                    SET quote=excluded.quote,embedding=excluded.embedding""",
                    (plan, meta["version"], MODEL, code, text, vec),
                )
                count += 1
    return count


class Search(BaseModel):
    plan: str
    version: str
    question: str = Field(min_length=1, max_length=300)


def keywords(text: str) -> set[str]:
    return set(re.findall(r"[a-z0-9]+", text.casefold())) - {
        "the",
        "for",
        "to",
        "a",
        "and",
        "of",
        "is",
        "what",
        "in",
        "on",
        "are",
        "how",
        "does",
    }


@router.post("/internal/policy-search", include_in_schema=False)
def search(
    data: Search, x_intake_key: str = Header(default="")
) -> list[dict[str, Any]]:
    key = os.environ.get("INTAKE_KEY", "")
    if (
        not key
        or not secrets.compare_digest(key.encode(), x_intake_key.encode())
        or data.plan not in LIMITS
    ):
        raise HTTPException(404)
    meta = wording(data.plan, key, "none")
    if data.version != meta["version"]:
        raise HTTPException(404)
    try:
        vector = embed([data.question])[0]
        with psycopg.connect(
            connect_timeout=3, options="-c statement_timeout=2000"
        ) as db:
            rows = db.execute(
                """SELECT clause,quote,
                1-(embedding OPERATOR(public.<=>) %s::public.vector) AS score
                FROM app.policy_chunks WHERE plan=%s AND version=%s AND model=%s
                ORDER BY score DESC,clause""",
                (vector, data.plan, data.version, MODEL),
            ).fetchall()
        # A plan has twelve curated clauses. Rank the validated set before
        # truncating so an exact term cannot disappear behind cosine neighbours.
        query = keywords(data.question)
        candidates = [
            dict(
                plan=data.plan,
                version=data.version,
                source=meta["source"],
                page=meta["page"],
                clause=code,
                quote=text,
                score=score,
            )
            for code, text, score in rows
            if meta["quotes"].get(code) == text
            and (score > 0 or query & keywords(text))
        ]
        candidates.sort(
            key=lambda ref: (
                ref["quote"].casefold() == data.question.strip().casefold(),
                len(query & keywords(ref["quote"])),
                ref["score"],
            ),
            reverse=True,
        )
        return candidates[:3]
    except (psycopg.Error, httpx.HTTPError, ValueError, TypeError, KeyError) as err:
        logging.warning("Policy search unavailable: %s", type(err).__name__)
        raise HTTPException(503, "Policy search unavailable") from err


if __name__ == "__main__":
    print("Indexed clauses:", index())
    for plan in LIMITS:
        meta = wording(plan, os.environ["INTAKE_KEY"], "none")
        refs = search(
            Search(plan=plan, version=meta["version"], question=meta["quotes"]["5.1"]),
            os.environ["INTAKE_KEY"],
        )
        if not refs or refs[0]["clause"] != "5.1":
            raise SystemExit("Policy retrieval check failed")
        print(plan, "5.1 retrieval verified")
