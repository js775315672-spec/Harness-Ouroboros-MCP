# OFC preflight-only deployment correction
Original handoff ZIP retained unchanged; H2-G044 / integration lock rev 2 remain frozen.
Fix: nested invariants, complete file map, single active workflow; inherited workflows are relocated byte-for-byte on the experiment branch only.
The two inference YAMLs in this handoff are disabled stubs, not full inference workflows; the frozen Harness2 archive is preserved separately.
No model invocation, CAS consumption, secrets, cache, artifact upload, merge or promotion. Main and protected trees remain unchanged.
Runner check verifies repository integrity only, not actual model readiness or OS isolation.
