# Frontend design contract

The user chose ECC's frontend design guidance in place of Google Stitch. ECC
provides design and engineering workflows; it does not itself generate Stitch
screens. This document records the first implementation slice; it does not
claim the complete frontend is delivered.

## Product and audience

The first slice serves risk analysts and investigators who need to sign in to
an organization and locate its merchants. Their primary action is opening the
merchant list; investigation and model-lifecycle screens follow as separate
milestones. Organization data must come from the authenticated `/api/v1`
endpoints. The previous static dashboard has been removed; its legacy
synthetic-only API endpoints remain separate from tenant workflows.

## Direction

Use a quiet, dense operational interface: warm neutral surfaces, charcoal text,
clear table hierarchy, restrained risk colors, and a persistent context label
showing the organization and role. Avoid fabricated portfolio totals and
misleading health or fraud claims. The design should feel like a working risk
desk rather than a marketing page. This follows the master's fintech direction
and ECC's guidance for repeated operational workflows.

## Checkable constraints

- Test desktop at 1440×900 and mobile at 390×844; keep controls readable and
  usable without horizontal page overflow.
- Login uses labeled email, password, and organization slug controls; report
  errors without exposing internal details. Do not store credentials in source.
- Only display tenant merchants returned by the API. Preserve server-side
  pagination and show meaningful loading, empty, and error states.
- Expose a clear sign-out control. Expired or revoked access must return the
  user to authentication, without claiming the server session was revoked.
- Keyboard focus is visible; labels and status messages are accessible; honor
  reduced-motion preferences.
- Navigation must not imply that unfinished workflows already work.
- The investigation workspace shows tenant cases and their recorded activity,
  supports comments and permitted status changes, and requires a decision and
  note for terminal transitions. Updates include the displayed case version;
  stale or uncertain updates require a refresh before another action.
- Read-only roles can inspect cases without mutation controls. Model scores are
  displayed as scores, not as probabilities of fraud.
- Assessment evidence is read independently from the case, with its own error
  and retry state. Observed direction and model attribution are distinct, and
  heuristic fallback is explicitly identified.
- Administrators can assign active members; investigators and analysts can
  self-assign or unassign. Assignment updates include the displayed version.
- Merchant-day CSV uploads are limited to admins and analysts. Show partial
  results and row errors, and reuse the request key for retries of the same
  selected file while the page remains open.
- Assessment creation uses a tenant's stored merchant-day observation, shows
  insufficient-data results without inventing scores, and opens the related
  investigation when one was created. Only admins and analysts can create it.
- Merchant details show organization-scoped, paginated observation and
  assessment history. History reads have independent retry states; analysts
  and admins can prefill a new assessment from an observation, while all
  permitted roles can open a linked investigation.
- Assessment and case views expose human feedback independently from model
  evidence. Analysts and investigators can submit a labeled outcome with
  notes; only administrators can verify pending feedback.
- The Audit Center reads the tenant-scoped audit API with pagination and
  retry/empty states. It displays stored actor, action, entity, timestamp, and
  payload data without inventing portfolio activity.
- The Model Laboratory reads the release registry. Administrators can register
  candidates and promote controlled stages; other roles see lineage without
  mutation controls. The UI labels promotion as intent and does not claim
  evaluation gates or live artifact switching occurred.
- The account form requires password confirmation, explains the backend's
  minimum length, and offers keyboard-accessible password visibility controls.
  Registration uses the existing disabled-by-default bootstrap endpoint; a
  public production onboarding mechanism is still required.

## Required state review

Record screenshots and observations for loading, empty, error, partial,
success, and permission states before claiming the UI is verified. If a state
cannot be exercised, record it as untested rather than passing the design gate.

The browser workflow runs axe-core WCAG-tagged automated checks on sign-in,
the merchant directory, an investigation, and the mobile read-only view. It
also checks selected keyboard interactions. Automated checks cannot establish
WCAG conformance; manual keyboard, screen-reader, zoom, and remaining state
reviews are still required.
