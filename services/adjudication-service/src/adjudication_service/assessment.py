"""Produce a provisional recommendation. This service never submits a claim."""

import os
import re
import secrets
import unicodedata
from datetime import date
from decimal import ROUND_HALF_UP
from decimal import Decimal as D
from difflib import SequenceMatcher
from typing import Any, Literal

import httpx
from fastapi import APIRouter, Header, HTTPException
from pydantic import BaseModel, Field, StrictBool, ValidationError

from .policy_year import PROCEDURES, resolve_rules

router = APIRouter()
Record = dict[str, Any]
ZERO = D(0)
PENNY = D("0.01")


class Submission(BaseModel):
    documents: Record
    policy: Record
    network: StrictBool | None
    network_source: str = "intake"
    historical_refs: list[Record] = Field(default_factory=list)
    terms_snapshot: Record | None = None


class Terms(BaseModel):
    plan: str
    version: str
    source: str
    page: int
    unit: Literal["INR", "percent"]
    normal: int = Field(gt=0)
    icu: int = Field(gt=0)
    copay: int = Field(ge=0, le=100)
    age: int
    cataract: int = Field(gt=0)
    quotes: dict[str, str]
    explanation: str = ""
    model: str | None = None
    model_enabled: bool = False


def as_date(value: object) -> date | None:
    try:
        return date.fromisoformat(str(value))
    except ValueError:
        return None


def amount(value: object) -> D:
    text = str(value).strip().replace(",", "")
    return D(text) if re.fullmatch(r"[0-9]{1,12}(?:\.[0-9]{1,2})?", text) else ZERO


def years(start: date, end: date) -> int:
    return end.year - start.year - int((end.month, end.day) < (start.month, start.day))


def clean(text: str) -> str:
    return " ".join(re.findall(r"\w+", text.casefold()))


def identity(text: str) -> str:
    normalized = unicodedata.normalize("NFKC", text).casefold().strip()
    normalized = re.sub(r"^(?:mr|mrs|ms|dr|shri|smt)\.?\s+", "", normalized)
    return " ".join(re.sub(r"[.,’'‘]", "", normalized).split())


def diagnosis_label(text: str) -> str:
    """Separate a terminal ICD-like code from its description. Keep raw evidence."""
    match = re.fullmatch(
        r"(.+?)\s+\([A-Za-z$][0-9OIQ][0-9](?:\.[A-Za-z0-9]{1,4})?\)(?:\s+[=|i])?",
        text,
    )
    return match[1].strip() if match else text


def resolve(
    pages: list[Record],
    policy: Record,
    issues: set[str],
    flags: set[str],
    age_cutoff: int = 0,
) -> Record:
    fields: Record = {}
    found: dict[str, list[str]] = {}
    name_sources: list[str] = []
    uncertain_names: set[tuple[str, str]] = set()
    reliable_names: set[tuple[str, str]] = set()
    for kind in ("discharge", "bill", "id", "other", "prescription"):
        for page in pages:
            if page["kind"] != kind:
                continue
            for f in page["fields"]:
                name = f["field"]
                text = str(f["value"] if f["value"] is not None else "").strip(" |;:")
                if name in ("patient_name", "age") and kind not in (
                    "discharge",
                    "bill",
                    "id",
                ):
                    continue
                if name == "diagnosis":
                    text = diagnosis_label(text)
                if text:
                    if name == "patient_name":
                        name_sources.append(kind)
                        line = f.get("line")
                        lines = page.get("lines", [])
                        if isinstance(line, int) and 0 <= line < len(lines):
                            confidence = lines[line].get("confidence")
                            if isinstance(confidence, (int, float)):
                                # Match the document service low-confidence boundary.
                                bucket = (
                                    uncertain_names
                                    if confidence < 60 and not f.get("confirmed")
                                    else reliable_names
                                )
                                bucket.add((kind, identity(text)))
                    found.setdefault(name, []).append(text)
    for name in (
        "patient_name",
        "admission_date",
        "discharge_date",
        "diagnosis",
        "total_billed",
    ):
        options = found.get(name, [])
        if name == "total_billed" and len(options) > 1:
            # Only reconcile alternate decimal scale. Never relax malformed money.
            valid = all(
                re.fullmatch(r"[0-9]{1,12}(?:\.[0-9]{1,2})?", v) for v in options
            )
            if valid and len({D(v) for v in options}) == 1 and D(options[0]) > 0:
                issues.discard("conflict_total_billed")
                options = options[:1]
        if not options:
            issues.add("missing_" + name)
        elif len(set(options)) > 1 and name != "patient_name":
            issues.add("conflicting_" + name)
        fields[name] = options[0] if options else None
    # Only select a less noisy name when another document corroborates it.
    names_seen = found.get("patient_name", [])
    if names_seen:
        candidate = re.sub(r"^\d{1,2}\s+", "", names_seen[0]).strip(" ,:;|")
        if candidate and candidate in names_seen[1:]:
            fields["patient_name"] = candidate
            # Ignore a row number only with independent document and core agreement.
            if (
                re.match(r"^\d{1,2}\s+", names_seen[0])
                and len(candidate.split()) >= 2
                and identity(str(policy.get("MemberName") or "")) == identity(candidate)
                and any(
                    kind != name_sources[0] and value == candidate
                    for kind, value in zip(name_sources, names_seen, strict=True)
                )
            ):
                names_seen[0] = candidate
    total = amount(fields["total_billed"])
    if not total:
        issues.add("verify_total")
    fields["total_billed"] = float(total) if total else None
    start = as_date(fields["admission_date"])
    end = as_date(fields["discharge_date"])
    if not start or not end:
        issues.add("verify_dates")
    elif end < start:
        flags.add("impossible_dates")
    elif end == start:
        issues.add("verify_day_care")
    names = found.get("patient_name", [])
    member = policy.get("MemberName")
    if member:
        names.append(str(member))
    if names:
        for name in names:
            left, right = identity(name), identity(str(member or names[0]))
            if left == right and left:
                continue
            a, b = left.split(), right.split()
            similarity = SequenceMatcher(None, left, right).ratio()
            if (
                not left
                or not right
                or sorted(a) == sorted(b)
                or len(a) != len(b)
                or any(
                    x != y and min(len(x), len(y)) == 1
                    for x, y in zip(a, b, strict=True)
                )
                or similarity < 0.8
            ):
                flags.add("name_age_mismatch")
            elif similarity < 1:
                issues.add("verify_spelling")
    for source, reading in uncertain_names:
        if reading == identity(str(member or "")) and not any(
            other != source and value == reading for other, value in reliable_names
        ):
            issues.add("verify_spelling")
    ages = [int(n) for n in found.get("age", []) if re.fullmatch("[0-9]{1,3}", n)]
    dob = as_date(policy.get("DateOfBirth"))
    if start and dob:
        ages.append(years(dob, start))
    # A one-year discrepancy can arise on a birthday. Hold a conflicting
    # co-pay boundary for review without automatically declaring fraud.
    if ages and age_cutoff and min(ages) < age_cutoff <= max(ages):
        issues.add("verify_copay_age")
    if ages and max(ages) - min(ages) > 1:
        flags.add("name_age_mismatch")

    return fields


def eligibility(
    start: date | None, diagnosis: str, policy: Record, issues: set[str]
) -> str:
    first = as_date(policy.get("FirstPolicyStartDate"))
    if not first or not start or not diagnosis:
        issues.add("verify_eligibility")
        return ""
    if start < first:
        issues.add("verify_coverage_dates")
        return ""
    if (start - first).days < 30:
        if re.search(r"\b(?:no|not|non|without) (?:an? )?accident", diagnosis):
            issues.add("verify_accident_exception")
        elif not re.search(r"\baccidents?\b|\baccidental\b", diagnosis):
            return "3.1"
    if years(first, start) < 2 and re.search(
        r"cataract|inguinal hernia|knee replacement|hysterectomy|kidney stones?",
        diagnosis,
    ):
        return "3.2"
    if re.search(
        "cosmetic treatment|self inflicted injury|treatment outside india", diagnosis
    ):
        return "5.2"
    return ""


def is_room_charge(label: str) -> bool:
    # ICU can describe the location of a service, not a second rental.
    if re.search(
        r"\b(?:icu|intensive care unit) (?:nursing|doctor)\b", label
    ) and not re.search(r"\b(?:rent|bed|room)\b", label):
        return False
    # Operating theatre charges are proportionate services under 4.2,
    # even when the bill calls the theatre an "operating room".
    return bool(
        re.search(r"\b(room|icu|intensive care unit)\b", label)
    ) and not re.search(r"\b(?:operating|operation) room\b", label)


def room_ratio(bill: Record, terms: Terms, si: D, nights: int, issues: set[str]) -> D:
    rooms = [i for i in bill["items"] if is_room_charge(clean(i["label"]))]
    if not rooms:
        issues.add("verify_room")
        return D(1)
    if len(rooms) > 1:
        issues.add("mixed_room_rates")
        return D(1)
    header = " ".join(
        row["text"]
        for row in bill["lines"]
        if re.search(r"\broom\s*:|/day", row["text"], re.I)
    )
    room = clean(header + " " + rooms[0]["label"])
    if re.search(r"\b(?:non|not) icu\b", room):
        rate = terms.normal
    elif re.search(r"\bicu\b|\bintensive care unit\b", room):
        rate = terms.icu
    else:
        rate = terms.normal
    limit = D(rate) if terms.unit == "INR" else D(rate) * si / 100
    match = re.search(r"\b(\d{1,3})\s*(?:days?|nights?)\b", header, re.I)
    if not match:
        match = re.search(r"[x×]\s*(\d{1,3})\b(?![,.]\d|\s*/day)", header, re.I)
    days = int(match[1]) if match else nights
    if days != nights:
        issues.add("verify_room_days")
    charged = amount(rooms[0]["amount"])
    if days <= 0 or not charged:
        issues.add("verify_room_rate")
        return D(1)
    return min(D(1), limit * days / charged)


def classify(label: str, issues: set[str]) -> str:
    if re.search(
        r"admission kit|toiletr|attendant|documentation|gloves?|telephone|cosmetic",
        label,
    ):
        return "5.1"
    if is_room_charge(label):
        return "4.1"
    if re.search(
        r"nursing|doctor|surgeon|anaesthetist|anesthetist|\bot\b|"
        r"\b(?:operation|operating) (?:theatre|theater|room)\b|\bo t\b",
        label,
    ):
        return "4.2"
    if not re.search("pharmacy|medicin|implant|consumable|diagnostic", label):
        issues.add("unclassified_item")
    return "2.1"


def calculate(
    bill: Record,
    fields: Record,
    policy: Record,
    terms: Terms | None,
    issues: set[str],
    flags: set[str],
    rules: Record | None = None,
) -> tuple[D, list[Record]]:
    start = as_date(fields["admission_date"])
    end = as_date(fields["discharge_date"])
    diagnosis = clean(str(fields.get("diagnosis") or ""))
    si = amount(policy.get("SumInsured"))
    if not terms or not si:
        issues.add("policy_unavailable")
    rules = rules if rules is not None else {}
    amended = rules.get("version") == "M7"
    waived = rules.get("room_waived", False)
    if amended and rules["claim_type"] == "daycare":
        for procedure in rules["procedures"]:
            diagnosis += " " + (
                "kidney stones" if procedure == "lithotripsy" else procedure
            )
    waiting = eligibility(start, diagnosis, policy, issues)
    ratio = (
        D(1)
        if waived
        else room_ratio(
            bill, terms, si, (end - start).days if start and end else 0, issues
        )
        if terms
        else ZERO
    )
    items = bill["items"]
    total = amount(fields["total_billed"])
    billed = sum((amount(i["amount"]) for i in items), ZERO)
    if bill.get("reconciliation") == "provisional":
        issues.add("verify_ocr_amount")
    if not items or bill.get("reconciliation") not in {
        "balanced",
        "review",
        "provisional",
    }:
        issues.add("incomplete_bill")
    elif total and total != billed:
        flags.add("total_mismatch")
    lines = []
    for item in items:
        charge = amount(item["amount"])
        if charge <= 0:
            issues.add("check_line_amount")
        label = clean(item["label"])
        line_issues: set[str] = set()
        code = waiting or classify(label, line_issues)
        if waived and any(
            re.search(PROCEDURES[name], label) for name in rules["procedures"]
        ):
            line_issues.discard("unclassified_item")
        issues.update(line_issues)
        if waived and code in ("4.1", "4.2"):
            code = "2.1"
        value = charge
        if code in ("4.1", "4.2"):
            value *= ratio
        if waiting or code == "5.1" or not terms:
            value = ZERO
        lines.append(
            {
                "label": item["label"],
                "billed": float(charge),
                "eligible": value,
                "ordinal": bill.get("ordinal"),
                "page": bill.get("page"),
                "line": item["line"],
                "clauses": [code],
            }
        )
    subtotal = sum((i["eligible"] for i in lines), ZERO)
    target = subtotal
    extra = []
    if terms and "cataract" in diagnosis:
        if re.search("bilateral|both eyes", diagnosis):
            issues.add("verify_eye_count")
        if target > terms.cataract:
            target = D(terms.cataract)
            extra.append("4.3")
    if amended and total and target > total:
        issues.add("check_bill_ceiling")
        target = total
    if amended and target > si:
        target = si
        extra.append("1.3")
    plan_rate = 0
    if terms and terms.copay:
        dob = as_date(policy.get("DateOfBirth"))
        age = years(dob, start) if dob and start else None
        if terms.age and (age is None or not 0 <= age <= 125):
            issues.add("verify_copay_age")
        elif not terms.age or (age is not None and age >= terms.age):
            plan_rate = terms.copay
            extra.append("6.1")
    network_rate = 15 if amended and rules["network"] is False else 0
    combined = plan_rate + network_rate
    applied = min(30, combined) if amended else combined
    base = target
    if applied:
        target *= D(100 - applied) / 100
    rules.update(
        plan_rate=plan_rate,
        network_rate=network_rate,
        combined_rate=combined,
        applied_rate=applied,
        base=float(base.quantize(PENNY, ROUND_HALF_UP)),
        deduction=float(
            base.quantize(PENNY, ROUND_HALF_UP) - target.quantize(PENNY, ROUND_HALF_UP)
        )
        if terms
        else None,
    )
    if target > si:
        target = si
        extra.append("1.3")
    if total and target > total:
        issues.add("check_bill_ceiling")
        target = total
    # Allocate shared deductions cumulatively so rounded amounts reconcile exactly.
    target = target.quantize(PENNY, ROUND_HALF_UP)
    running = previous = ZERO
    for row in lines:
        eligible = row.pop("eligible")
        running += eligible
        cumulative = (
            (running * target / subtotal).quantize(PENNY, ROUND_HALF_UP)
            if subtotal
            else ZERO
        )
        row["payable"] = float(cumulative - previous)
        row["pre_cap"] = float(eligible.quantize(PENNY, ROUND_HALF_UP))
        if eligible:
            row["clauses"].extend(extra)
        row["reason"] = (
            "; ".join(terms.quotes.get(c, c) for c in row["clauses"])
            if terms
            else "Policy unavailable"
        )
        previous = cumulative
    return target, lines


def identical_bill_copies(bills: list[Record]) -> bool:
    """Only collapse pixel-identical evidence with identical extraction in one job."""
    if len(bills) < 2:
        return False
    first = bills[0]
    digest = first.get("digest")
    if not isinstance(digest, str) or not re.fullmatch("[0-9a-f]{64}", digest):
        return False
    if not first.get("items") or not first.get("fields"):
        return False

    def evidence(page: Record) -> Record:
        return {k: v for k, v in page.items() if k not in {"ordinal", "page"}}

    return all(evidence(page) == evidence(first) for page in bills[1:])


def exclusions_only(ledger: list[Record], total: D, payable: D) -> bool:
    """Payment in full of eligible expenses under the project interpretation of 5.1."""
    if not ZERO < payable < total:
        return False
    billed = paid = ZERO
    for line in ledger:
        b, v = D(str(line["billed"])), D(str(line["payable"]))
        codes = line["clauses"]
        if b <= ZERO or not codes:
            return False
        if codes == ["5.1"]:
            if v != ZERO:
                return False
        elif b != v or not set(codes) <= {"2.1", "4.1", "4.2"}:
            return False
        billed += b
        paid += v
    return billed == total and paid == payable


def assess(data: Submission, terms: Terms | None) -> Record:
    docs = data.documents
    pages = docs["pages"]
    raw = set(docs.get("issues", []))
    flags: set[str] = set()
    issues = raw & {
        "verify_replacement",
        "verify_bill_similarity",
        "verify_invoice_collision",
        "unreadable_page",
        "verify_ocr_amount",
        "verify_diagnosis_code",
        "conflict_discharge_date",
        "conflict_admission_date",
        "conflict_total_billed",
        "missing_fields",
    }
    bills = [p for p in pages if p["kind"] == "bill"]
    copies = identical_bill_copies(bills)
    cross_claim = raw & {
        "cross_claim_bill_pixels",
        "cross_claim_bill_invoice",
        "cross_claim_bill_content",
    }
    repeated = raw & {"repeated_bill_invoice", "repeated_bill_pixels"}
    if cross_claim or (repeated and not copies):
        flags.add("duplicate_bill")
    if "check_dates" in raw:
        flags.add("impossible_dates")
    fields = resolve(
        pages,
        data.policy,
        issues,
        flags,
        terms.age if terms and terms.copay else 0,
    )
    rules = resolve_rules(
        as_date(fields["admission_date"]),
        as_date(fields["discharge_date"]),
        pages,
        issues,
        data.network,
        data.network_source,
    )
    if len(bills) != 1 and not copies:
        issues.add("verify_bill_count")
    if not any(p["kind"] == "discharge" for p in pages):
        issues.add("missing_discharge_summary")
    payable = ZERO
    ledger: list[Record] = []
    if bills:
        payable, ledger = calculate(
            bills[0], fields, data.policy, terms, issues, flags, rules
        )
    if docs.get("officer_refresh"):
        # A changed OCR result alone cannot clear material fraud evidence.
        confirmed = set(docs.get("confirmed_fields", []))
        for previous in set(docs.get("prior_flags", [])) - flags:
            if previous == "name_age_mismatch" and (
                confirmed & {"patient_name", "age"}
                and data.policy.get("MemberName")
                and data.policy.get("DateOfBirth")
                and len(
                    {
                        p["kind"]
                        for p in pages
                        if p["kind"] in {"id", "bill", "discharge"}
                        and any(f["field"] == "patient_name" for f in p["fields"])
                    }
                )
                >= 2
            ):
                continue
            if previous == "impossible_dates" and confirmed & {
                "admission_date",
                "discharge_date",
            }:
                continue
            flags.add(previous)
    decision = "approve"
    if issues or flags:
        decision = "query"
    elif not payable:
        decision = "reject"
    elif payable < amount(fields["total_billed"]) and not exclusions_only(
        ledger, amount(fields["total_billed"]), payable
    ):
        decision = "partial"
    codes = {c for row in ledger for c in row["clauses"]}
    if flags:
        codes.add("7.4")
    if "verify_accident_exception" in issues:
        codes.add("3.1")
    if "verify_day_care" in issues and rules["version"] != "M7":
        codes.add("1.1")
    citations = []
    if terms:
        for c in sorted(codes):
            ref: Record = dict(
                clause=c,
                quote=terms.quotes.get(c, ""),
                plan=terms.plan,
                source=terms.source,
                version=terms.version,
                page=terms.page,
            )
            if c == "6.1" and terms.explanation:
                ref.update(explanation=terms.explanation, model=terms.model)
            citations.append(ref)
    return dict(
        policy_rules=rules,
        result=dict(
            claim_type=rules["claim_type"],
            fields=fields,
            decision=decision,
            payable_amount=float(payable),
            fraud_flags=sorted(flags),
        ),
        ledger=ledger,
        citations=citations,
        reasons=sorted(issues | flags),
        evidence_notes=["identical_bill_copies_counted_once"] if copies else [],
    )


# Policy topics only. Never send OCR, patient details or financial amounts to search.
CLAUSE_TOPICS = {
    "1.1": "hospitalisation consecutive hours",
    "1.3": "maximum amount payable in policy year",
    "2.1": "inpatient medicines implants and diagnostics",
    "3.1": "initial waiting period for illness and accidents",
    "3.2": "specific waiting period continuous coverage",
    "4.1": "room rent limit per day",
    "4.2": "proportionate deduction nursing charges and surgeon fees",
    "4.3": "cataract sub-limit per eye",
    "5.1": "non-payable items admission kit and gloves",
    "5.2": "excluded cosmetic treatment outside India",
    "6.1": "co-payment",
}


def explain_assessment(output: Record, terms: Terms, base: str, key: str) -> None:
    """Select one applicable policy tool call. Never send claim data or modify rules."""
    refs = {ref["clause"]: ref for ref in output["citations"]}
    order = (
        "6.1",
        "3.1",
        "3.2",
        "5.2",
        "4.3",
        "4.2",
        "4.1",
        "5.1",
        "2.1",
        "1.1",
        "1.3",
    )
    code = next((c for c in order if c in refs), None)
    if not terms.model_enabled or code is None:
        output["reasoning"] = {
            "state": "disabled" if not terms.model_enabled else "no_clause"
        }
        return
    trace = {"state": "unavailable", "clause": code}
    output["reasoning"] = trace
    if os.getenv("CLAIMIQ_POLICY_SEARCH") == "true":
        # Retrieval can support a selected rule but cannot select or change it.
        trace["retrieval"] = "unavailable"
        try:
            response = httpx.post(
                f"{base}/internal/policy-search",
                json={
                    "plan": terms.plan,
                    "version": terms.version,
                    "question": CLAUSE_TOPICS[code],
                },
                headers={"X-Intake-Key": key},
                trust_env=False,
                timeout=24,
            )
            response.raise_for_status()
            rows = response.json()
            if isinstance(rows, list):
                trace["retrieval"] = (
                    "verified"
                    if any(
                        isinstance(row, dict)
                        and all(
                            row.get(k) == refs[code].get(k)
                            for k in (
                                "plan",
                                "version",
                                "source",
                                "page",
                                "clause",
                                "quote",
                            )
                        )
                        for row in rows
                    )
                    else "no_matching_clause"
                )
        except (httpx.HTTPError, ValueError, KeyError):
            pass
    try:
        response = httpx.get(
            f"{base}/internal/wording/{terms.plan}",
            params={"clause": code},
            headers={"X-Intake-Key": key},
            timeout=httpx.Timeout(105, connect=5),
            trust_env=False,
        )
        response.raise_for_status()
        record = response.json()
        if not isinstance(record, dict):
            return
        interpreted = Terms.model_validate(record)
    except (httpx.HTTPError, ValueError, TypeError) as exc:
        trace["error"] = type(exc).__name__.lower()
        return
    if not interpreted.explanation.strip() or not interpreted.model:
        trace["error"] = str(record.get("explanation_error") or "empty_explanation")
        return
    if (
        record.get("explanation_clause") != code
        or interpreted.plan != terms.plan
        or interpreted.version != terms.version
        or interpreted.source != terms.source
        or interpreted.page != terms.page
        or interpreted.quotes.get(code) != refs[code]["quote"]
    ):
        trace["state"] = "citation_mismatch"
        return
    refs[code].update(explanation=interpreted.explanation, model=interpreted.model)
    trace["state"] = "explained"


@router.post("/internal/assess", include_in_schema=False)
def endpoint(data: Submission, x_intake_key: str = Header(default="")) -> Record:
    key = os.getenv("INTAKE_KEY")
    if not key or not secrets.compare_digest(key.encode(), x_intake_key.encode()):
        raise HTTPException(404)
    plan = data.policy.get("Plan")
    terms = None
    if data.terms_snapshot is not None:
        try:
            terms = Terms.model_validate(data.terms_snapshot)
        except ValidationError:
            raise HTTPException(409, "Invalid historical snapshot") from None
        # Explanation retrieval independently verifies version, clause and quote.
        # The persisted terms remain the only financial input for this replay.
    elif plan in ("SMART", "SENIOR", "FAMILY"):
        base = os.getenv("POLICY_INTERNAL_BASE", "http://127.0.0.1:8004").rstrip("/")
        try:
            response = httpx.get(
                f"{base}/internal/wording/{plan}",
                params={
                    "clause": "none",
                    **({"include_prior": "true"} if data.historical_refs else {}),
                },
                headers={"X-Intake-Key": key},
                trust_env=False,
                timeout=15,
            )
            response.raise_for_status()
            catalogue = response.json()
            terms = Terms.model_validate(catalogue)
            if terms.plan != plan:
                raise ValueError
            # Only citation-only replays can select an archived edition. Never
            # mix quotations across editions or override a supplied snapshot.
            refs = data.historical_refs
            if (
                refs
                and not historical_match(terms, refs)
                and catalogue.get("prior_terms")
            ):
                archived = Terms.model_validate(catalogue["prior_terms"])
                if archived.plan == plan and historical_match(archived, refs):
                    terms = archived
        except (httpx.HTTPError, ValidationError, ValueError):
            raise HTTPException(503, "Policy lookup failed") from None
    from .workflow import run_review

    if data.historical_refs or data.terms_snapshot:
        if terms is None or terms.plan != plan:
            raise HTTPException(409, "Historical plan mismatch")
        if any(ref.get("version") != terms.version for ref in data.historical_refs):
            raise HTTPException(409, "Policy version changed")
        if not historical_match(terms, data.historical_refs):
            raise HTTPException(409, "Historical citation mismatch")
    result = run_review(data, terms, key)
    if terms:
        result["terms_snapshot"] = terms.model_dump(exclude={"model", "explanation"})
    return result


def historical_match(terms: Terms, refs: list[Record]) -> bool:
    return all(
        ref.get("plan") == terms.plan
        and ref.get("version") == terms.version
        and ref.get("source") == terms.source
        and ref.get("page", terms.page) == terms.page
        and isinstance(ref.get("clause"), str)
        and bool(ref.get("quote"))
        and terms.quotes.get(ref.get("clause", "")) == ref["quote"]
        for ref in refs
    )
