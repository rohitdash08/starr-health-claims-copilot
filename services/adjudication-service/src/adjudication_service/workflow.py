"""Bounded officer review. Keep documents and credentials out of graph messages."""

import os
import re
from dataclasses import dataclass, field
from decimal import Decimal
from time import monotonic
from typing import Literal, TypedDict

from langgraph.graph import END, START, StateGraph
from langgraph.runtime import Runtime
from langsmith import tracing_context

from .assessment import (
    Record,
    Submission,
    Terms,
    as_date,
    assess,
    exclusions_only,
    explain_assessment,
    identity,
)


@dataclass
class Review:
    data: Submission
    terms: Terms | None
    key: str = field(repr=False)
    output: Record = field(default_factory=dict)
    started: float = field(default_factory=monotonic)
    steps: list[Record] = field(default_factory=list)

    def mark(self, step: str) -> None:
        elapsed = round((monotonic() - self.started) * 1000)
        self.steps.append({"step": step, "elapsed_ms": elapsed})


class State(TypedDict, total=False):
    recoverable: bool
    corrected: int
    flags: list[str]
    explain: bool
    verified: bool


def strip_prefix(name: str) -> str:
    # Strip formatting only. Never fuzzy-match different name tokens.
    return re.sub(
        r"^(?:\d{1,2}|Mr\.?|Mrs\.?|Ms\.?|Dr\.?)\s+", "", name, flags=re.I
    ).strip(" ,:;|")


def evidence(state: State, runtime: Runtime[Review]) -> State:
    ctx = runtime.context
    member = identity(str(ctx.data.policy.get("MemberName") or ""))
    names = [
        (page["kind"], str(f["value"]))
        for page in ctx.data.documents["pages"]
        if page["kind"] in {"bill", "id", "discharge"}
        for f in page["fields"]
        if f["field"] == "patient_name"
    ]
    possible = len(member.split()) >= 2 and any(
        strip_prefix(name) != name
        and identity(strip_prefix(name)) == member
        and any(other != kind and identity(value) == member for other, value in names)
        for kind, name in names
    )
    ctx.mark("evidence")
    return {"recoverable": possible}


def recover(state: State, runtime: Runtime[Review]) -> State:
    """One pass on a private copy. Never change source evidence or resolve by vote."""
    ctx = runtime.context
    member = identity(str(ctx.data.policy["MemberName"]))
    ctx.data = ctx.data.model_copy(deep=True)
    pages = ctx.data.documents["pages"]
    entries = [
        (p["kind"], f)
        for p in pages
        if p["kind"] in {"bill", "id", "discharge"}
        for f in p["fields"]
        if f["field"] == "patient_name"
    ]
    sources = {kind for kind, f in entries if identity(str(f["value"])) == member}
    count = 0
    for kind, f in entries:
        original = str(f["value"])
        proposed = strip_prefix(original)
        if original != proposed and identity(proposed) == member and sources - {kind}:
            f["value"] = proposed
            count += 1
    ctx.mark("corroborated_name")
    return {"corrected": count}


def investigate(state: State, runtime: Runtime[Review]) -> State:
    ctx = runtime.context
    flags = set()
    dob = as_date(ctx.data.policy.get("DateOfBirth"))
    for page in ctx.data.documents["pages"]:
        if page["kind"] not in {"bill", "id", "discharge"}:
            continue
        for f in page["fields"]:
            if f["field"] not in {"admission_date", "discharge_date"}:
                continue
            when = as_date(f["value"])
            if dob and when and when < dob:
                flags.add("impossible_dates")
    ctx.mark("date_consistency")
    return {"flags": sorted(flags)}


def adjudicate(state: State, runtime: Runtime[Review]) -> State:
    ctx = runtime.context
    if state["flags"]:
        docs = ctx.data.documents
        ctx.data = ctx.data.model_copy(
            update={
                "documents": {
                    **docs,
                    "issues": [*docs.get("issues", []), "check_dates"],
                }
            }
        )
    ctx.output = assess(ctx.data, ctx.terms)
    if state.get("corrected"):
        ctx.output["evidence_notes"].append(
            "numbered_name_confirmed_by_member_and_document"
        )
    ctx.mark("rules_and_fraud")
    enabled = bool(ctx.terms and ctx.terms.model_enabled)
    ctx.output["reasoning"] = {
        "state": "disabled" if ctx.terms else "policy_unavailable"
    }
    return {"explain": enabled}


def interpret(state: State, runtime: Runtime[Review]) -> State:
    ctx = runtime.context
    assert ctx.terms is not None
    base = os.getenv("POLICY_INTERNAL_BASE", "http://127.0.0.1:8004").rstrip("/")
    explain_assessment(ctx.output, ctx.terms, base, ctx.key)
    ctx.mark("policy_explanation")
    return {}


def verify_result(out: Record, terms: Terms | None) -> list[str]:
    """Independent arithmetic and citation checks can only add review holds."""
    result = out["result"]
    lines = out["ledger"]
    paid = Decimal(str(result["payable_amount"]))
    total = Decimal(str(result["fields"]["total_billed"] or 0))
    holds = set(out["reasons"]) | set(result["fraud_flags"])
    if not terms:
        holds.add("policy_unavailable")
    if not lines:
        holds.add("incomplete_bill")
    elif sum((Decimal(str(row["billed"])) for row in lines), Decimal(0)) != total:
        holds.add("verify_bill_total")
    if (
        sum((Decimal(str(row["payable"])) for row in lines), Decimal(0)) != paid
        or paid < 0
        or paid > total
    ):
        holds.add("verify_ledger")
    cited = {
        ref["clause"]
        for ref in out["citations"]
        if terms
        and ref["quote"]
        and ref["quote"] == terms.quotes.get(ref["clause"])
        and ref["plan"] == terms.plan
        and ref["version"] == terms.version
        and ref["page"] == terms.page
        and ref["source"] == terms.source
    }
    for row in lines:
        if not 0 <= Decimal(str(row["payable"])) <= Decimal(str(row["billed"])):
            holds.add("verify_ledger")
        if terms and (
            not row["reason"].strip()
            or not row["clauses"]
            or not set(row["clauses"]) <= cited
        ):
            holds.add("verify_citation")
    if terms and len(cited) != len(out["citations"]):
        holds.add("verify_citation")
    expected = (
        "reject"
        if paid == 0
        else "partial"
        if paid < total and not exclusions_only(lines, total, paid)
        else "approve"
    )
    if not holds and result["decision"] != expected:
        holds.add("verify_decision")
    return sorted(holds)


def verify(state: State, runtime: Runtime[Review]) -> State:
    ctx = runtime.context
    out = ctx.output
    holds = verify_result(out, ctx.terms)
    if holds:
        out["result"]["decision"] = "query"
        out["reasons"] = holds
    ctx.mark("verify_decision")
    out["workflow"] = {
        "version": "review-v1.2",
        "steps": ctx.steps,
        "corrections": state.get("corrected", 0),
        "outcome": "review" if holds else "checked",
    }
    return {"verified": True}


def after_evidence(state: State) -> Literal["recover", "investigate"]:
    return "recover" if state["recoverable"] else "investigate"


def after_rules(state: State) -> Literal["interpret", "verify"]:
    return "interpret" if state["explain"] else "verify"


builder = StateGraph(State, context_schema=Review)
builder.add_node("evidence", evidence)
builder.add_node("recover", recover)
builder.add_node("investigate", investigate)
builder.add_node("adjudicate", adjudicate)
builder.add_node("interpret", interpret)
builder.add_node("verify", verify)
builder.add_edge(START, "evidence")
builder.add_conditional_edges("evidence", after_evidence)
builder.add_edge("recover", "investigate")
builder.add_edge("investigate", "adjudicate")
builder.add_conditional_edges("adjudicate", after_rules)
builder.add_edge("interpret", "verify")
builder.add_edge("verify", END)
graph = builder.compile()


def run_review(data: Submission, terms: Terms | None, key: str) -> Record:
    ctx = Review(data, terms, key)
    with tracing_context(enabled=False):
        final = graph.invoke(
            {"corrected": 0}, context=ctx, config={"recursion_limit": 9}
        )
    if not final.get("verified"):
        raise ValueError("Incomplete assessment")
    return ctx.output
