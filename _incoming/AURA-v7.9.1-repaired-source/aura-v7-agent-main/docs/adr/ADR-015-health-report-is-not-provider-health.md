# ADR-015 — Runtime health is distinct from provider availability

**Status:** accepted · implemented in `runtime/myagent/diagnostics/health.py`, exposed by
`Runtime.health()` / `HealthProbe`, rendered by `apps/desktop/src/App.tsx`

## Context

The existing health response used `all(checks.values())` for `alive`, even though one check was
`providers_configured` (an integer). A machine with a perfectly usable local runtime and no API
key therefore reported itself dead. The UI could not tell the user why, and risked treating a
missing cloud configuration like a crashed runtime.

## Decision

- `alive` means the **local core** is available: the store exists and the 14-verb policy registry
  loaded. Only a failed probe or a missing core component triggers the UI's safe mode.
- Provider configuration is a capability count, not a liveness bit. Zero providers yields
  `status: "degraded"`, keeps the shell usable, and returns a fixed Bengali notice that planning
  is unavailable until a provider is configured. No credential value, provider exception, prompt,
  or URL is included.
- Deep health checks FTS with a harmless fixed query. A failure is `fts: false` plus a generic
  degraded notice; exception text is not exposed. Shallow HealthProbe remains lightweight.
- The UI distinguishes `ready` from `degraded`, renders the notice as status text, and only enters
  safe mode when the IPC probe fails or the core says `alive: false`.

## Consequences

- Four tests cover no-provider degradation, ready state, deep FTS failure without exception
  leakage, and missing-core safe mode (`tests/test_health.py`).
- No new IPC operation or payload is needed: the report extends the existing HealthProbe result.
- Provider reachability is **not** asserted here; a configured key only means configured, not
  that the provider is online. The planner's existing retry/fallback path handles request-time
  outages.

## What would force a revisit

If the app gains a local model or offline planner, “no provider configured” must be recalculated
from that capability rather than treated as degraded. If HealthProbe begins doing network probes,
those must be separately opt-in, time-bounded, and never block shell startup.
