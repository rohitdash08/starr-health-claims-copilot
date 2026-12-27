"""Starr Health approved M7 amendment, independent of wording editions."""

import re
import unicodedata
from datetime import date
from typing import Any

EFFECTIVE = date(2027, 1, 1)
DAY = r"\bd\s*a\s*y[\s‐‑–—-]*c\s*a\s*r\s*e\b"
PROCEDURES = {
    "cataract surgery": r"\bcataract (?:surgery|extraction|operation|"
    r"removal|phacoemulsification)\b|\bphacoemulsification\b",
    "dialysis": r"\b(?:(?:ha?emo|peritoneal) ?)?dialysis\b",
    "chemotherapy": r"\bchemo ?therapy\b",
    "tonsillectomy": r"\btonsillectomy\b",
    "endoscopy": r"\b(?:endoscopy|endoscopic|colonoscopy|gastroscopy|bronchoscopy)\b",
    "lithotripsy": r"\b(?:lithotripsy|eswl)\b",
}


def minutes(value: str) -> int:
    match = re.fullmatch(r"\s*(\d{1,2}):([0-5]\d)\s*(am|pm)?\s*", value, re.I)
    if not match:
        return -1
    hour = int(match[1])
    if match[3]:
        if not 1 <= hour <= 12:
            return -1
        hour = hour % 12 + 12 * (match[3].lower() == "pm")
    return hour * 60 + int(match[2]) if hour < 24 else -1


def resolve_rules(
    start: date | None,
    end: date | None,
    pages: list[dict[str, Any]],
    issues: set[str],
    network: bool | None,
    source: str,
) -> dict[str, Any]:
    conflict = bool(issues & {"conflict_admission_date", "conflicting_admission_date"})
    amended = bool(start and not conflict and start >= EFFECTIVE)
    version = "unresolved" if conflict or not start else "M7" if amended else "legacy"
    indicators = ["Same admission and discharge date"] if start and start == end else []
    evidence = []
    procedures = set()
    uncertain = False
    clinical: list[tuple[str, Any]] = []
    times: dict[str, set[int]] = {"admission": set(), "discharge": set()}
    for page in pages:
        if page["kind"] != "discharge":
            continue
        for index, row in enumerate(page.get("lines", [])):
            clock = re.search(
                r"(?i)\b(admission|discharge) time\s*[:=-]?\s*(.+)", str(row["text"])
            )
            if clock:
                key = clock[1].lower()
                times[key].add(minutes(clock[2]))
            clinical.append(
                (
                    str(row["text"]),
                    dict(
                        ordinal=page.get("ordinal"), page=page.get("page"), line=index
                    ),
                )
            )
        for field in page.get("fields", []):
            if field["field"] in {"admission_time", "discharge_time"}:
                times[field["field"].split("_")[0]].add(minutes(str(field["value"])))
            if field["field"] in {"diagnosis", "procedure", "treatment", "claim_type"}:
                clinical.append(
                    (
                        str(field["value"]),
                        dict(
                            ordinal=page.get("ordinal"),
                            page=page.get("page"),
                            line=field.get("line"),
                        ),
                    )
                )
    context = " ".join(t.casefold() for t, _ in clinical)
    for text, location in clinical:
        text = " ".join(unicodedata.normalize("NFKC", text).casefold().split())
        marker = bool(re.search(DAY, text))
        matches = {
            name for name, pattern in PROCEDURES.items() if re.search(pattern, text)
        }
        if "lithotripsy" in matches and not re.search(
            r"(?:kidney|renal) (?:stones?|calcul\w*)|nephrolithiasis", context
        ):
            matches.remove("lithotripsy")
        if not marker and not matches:
            continue
        if re.search(
            r"\b(?:no|not|without|denies|planned|advised|"
            r"history of|cancelled|scheduled|recommended|declined)\b",
            text,
        ):
            uncertain = True
            continue
        if marker:
            indicators.append("Discharge summary states day care")
        procedures.update(matches)
        evidence.append(
            dict(
                source=location,
                marker=marker,
                procedures=sorted(matches),
            )
        )
    daycare = bool(indicators)
    if amended and network is None:
        issues.add("verify_hospital_network")
    eligible = False
    duration = None
    if amended and start and end and all(times.values()):
        if any(len(values) != 1 or -1 in values for values in times.values()):
            issues.add("verify_duration")
        else:
            duration = (
                (end - start).days * 1440
                + next(iter(times["discharge"]))
                - next(iter(times["admission"]))
            )
            if duration < 0 or (duration < 1440) != daycare:
                issues.add("verify_duration")
    if amended and (daycare or (uncertain and re.search(DAY, context))):
        if (
            "verify_duration" in issues
            or not daycare
            or not procedures
            or uncertain
            or not start
            or not end
            or (end - start).days not in (0, 1)
            or issues.intersection(
                {
                    "conflict_discharge_date",
                    "conflicting_discharge_date",
                    "conflicting_diagnosis",
                }
            )
            or re.search(r"\b(?:inpatient|in-patient)\s+(?:stay|admission)\b", context)
        ):
            issues.add("verify_day_care")
        else:
            eligible = True
            issues.discard("verify_day_care")
    return dict(
        version=version,
        authority="Starr Health approved policy-year amendment M7" if amended else None,
        admission=start.isoformat() if start and not conflict else None,
        effective=EFFECTIVE.isoformat() if amended else None,
        claim_type="daycare" if daycare else "inpatient",
        indicators=sorted(set(indicators)),
        procedures=sorted(procedures),
        evidence=evidence,
        duration_minutes=duration,
        room_waived=eligible,
        network=network,
        network_source=source,
        plan_rate=0,
        network_rate=0,
        combined_rate=0,
        applied_rate=0,
        deduction=None,
    )
