# ClaimIQ officer portal

The [portal](../frontend/src/) is a React and TypeScript SPA built by Vite. The portal proxy forwards same-origin desk requests to Claims. The public evaluation contract is independent of this UI.

## Navigation and ownership

- `src/main.tsx` mounts the application, local fonts, styles and the outer error boundary.
- `app/App.tsx` restores the officer session and checks sample availability. Hash routes are `#/`, `#/signin`, `#/sample` and `#/desk`. Both workspaces support `/queue` and `/<job UUID>` suffixes. A direct claim link restores the workspace before loading evidence.
- `app/Workspace.tsx` owns navigation, queue filters, selection and refresh. Filters and column choices live in memory. Claims supplies paginated rows, counts and totals. Attention groups overlap and must never be summed as unique claims.
- `components/ui.tsx` provides shared loading, recovery, dialog, status and amount controls. `styles/` contains tokens, base styles and responsive layout rules.
- `features/` groups landing, authentication, dashboard, claims, claim-intake, claim-review, documents, reassessment and assistant modules. Review renders the evidence viewer, extracted fields and decision workspace. Financial presentation uses the assessment ledger. Shared caps and co-pay remain combined when the ledger does not allocate them separately.
- `services/api.ts` centralizes authenticated requests, error mapping and upload progress. Public requests omit officer cookies. The role title is descriptive only. The service checks authorization for each request.

## Intake and recovery

The officer supplies a unique claim ID, policy number and network status. The form checks document signatures, sizes and duplicate bytes before sending the existing JSON base64 contract to POST /desk. Use HTTPS or localhost for Web Crypto. Document performs authoritative file and page validation. Claims verifies the receipt before marking the intake available to the assessor. A lost response can follow a successful commit. Search the claim ID before resubmitting.

The detail view polls active jobs and stops on completion or failure. A failed, unreviewed manual intake with a receipt and no assessment can be retried through POST /desk/{job}/retry. The service records the actor and keeps the worker attempt counter. A completed query with unavailable policy evidence requires investigation or reassessment.

Lazy imports defer optional work. Page images load on demand, with visible thumbnails requested only when browsing pages. Object URLs are revoked on unmount. Claim data and conversation history are never written to browser storage.

## Local checks

From frontend run `npm test`, `npm run build` and `node tests/browser.mjs`. The last command requires Chrome and Node with WebSocket support. Set CHROME_PATH for a custom executable. The smoke test starts a loopback fixture server with a fresh temporary Chrome profile. It exercises UI behavior only. Live intake requires separate verification with isolated data and settlement disabled.

## Review state and evidence

[Review](../frontend/src/features/claim-review/Review.tsx) composes the patient header, persisted lifecycle, financial summary and evidence panels.
The lifecycle uses events for the selected revision and attempt. An absent historical event does not establish completion.
The activity timeline renders selected fields in IST and labels current roles explicitly. The underlying audit entries remain unchanged.

Operations owns transient file selections and confirmation dialogs. Assignment, review and reassessment carry version checks.
Refresh after a conflict and inspect the current owner before repeating an action. Original policy access uses an authorized citation reference.
The preview releases its PDF object URL when unmounted.

The [assistant](../frontend/src/features/assistant/Assistant.tsx) stays mounted across tab switches within a review.
Its conversation is scoped to the officer, job and assessment context. Evidence links select the original page and line when available.
The client prevents duplicate sends and applies a 110-second deadline. The service may return deterministic evidence or ask the user to retry.

The dashboard uses server aggregates. See [metric definitions](../ARCHITECTURE.md#five-officer-pilot-and-measurement) and [verification prerequisites](STATUS.md).
