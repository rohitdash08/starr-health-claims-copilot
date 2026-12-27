# 2026-12-27 — M7 Policy Year Amendment

## M7 — Starr Health policy-year amendment

Implemented and verified locally on **27 December 2026**. The production release date is unconfirmed. The policy takes effect on **1 January 2027** by admission date, regardless of processing or release date.

Starr Health requested coverage for eligible short stays and additional cost sharing for care outside its hospital network.

- Same-day admission and discharge or explicit day-care wording in the discharge summary identifies a candidate. Covered procedures are cataract surgery, dialysis, chemotherapy, lithotripsy for kidney stones, tonsillectomy and endoscopic procedures.
- Eligible day-care stays waive the 24-hour minimum, room-rent cap and proportionate deductions. Waiting periods, clause 5.1 non-payables, cataract limits, co-pay and fraud checks still apply.
- Non-network care adds 15 percentage points to the plan or age co-pay after other deductions. The combined rate is capped at 30% and applied once.
- The officer workbench explains claim type, ruleset, network status, room waivers and co-pay calculations. Authorized officers can correct network status through audited reassessment.
- Ready evaluation results add `claim_type` (`inpatient` or `daycare`). Earlier admissions retain legacy rules. Historical results remain readable, and original policy editions, snapshots and recommendation revisions are preserved.

### Local evaluation

All 20 organizer claims completed in both runs. Aggregate field micro F1 (95%), decision accuracy (65%), exact payable agreement (70%) and mean absolute payable error (INR 0.107) were unchanged. On 13 structured policy scenarios, decision accuracy and exact payable agreement each rose from 53.85% to 100%. Mean absolute error fell from INR 3,500 to INR 0. M7 classified all 13 claim types correctly. See the [evaluation results and limitations](README.md#policy-year-comparison).

### Rollout

Pause intake and drain active work before replacing APIs and workers together. Preserve queued requests and verify both sides of the admission cutoff before resuming. No migration, reimport or bulk reassessment is required. See the [rollout and rollback procedure](ARCHITECTURE.md#policy-year-rollout).
