"""Frozen policy inputs from wording.py at 34404e8ebb7a7be1b6fc59d0bc055cb9e0dc661a.

The later excerpt expansion kept the same policy version. Keep these original
values independent of the live catalogue. No model or financial rule runs here.
"""

from typing import Any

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


def original_terms(plan: str) -> dict[str, Any]:
    unit, normal, icu, cataract, copay, age = LIMITS[plan]
    quotes = {
        **COMMON,
        "4.1": ROOM[plan],
        "4.3": f"INR {cataract:,} per eye",
        "6.1": COPAY[plan],
    }
    return dict(
        plan=plan,
        version="starr-v1.1",
        source=plan.lower() + "_policy_wording.pdf",
        page=1,
        unit=unit,
        normal=normal,
        icu=icu,
        cataract=cataract,
        copay=copay,
        age=age,
        quotes=quotes,
    )
