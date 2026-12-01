---
title: "2026-12-01 — Rust Empty-Policy Default-Deny Parity"
last_reviewed: 2026-12-01
owner: agt-maintainers
---

# 2026-12-01 — Rust Empty-Policy Default-Deny Parity

Extends the cross-language contract documented in
[`2026-06-10-policy-default-deny-parity.md`](2026-06-10-policy-default-deny-parity.md).

## What changed and why

The Rust `agentmesh` `PolicyEngine` returned `Allow` when no profile was loaded.
Go, TypeScript, Python, and .NET already fail closed on an empty policy set. An
empty Rust engine therefore authorized every action while the same operational
mistake denied in the other SDKs.

This change makes Rust match the shared empty-policy default:

- `PolicyEngine::new()` still constructs an engine with no profile.
- `PolicyEngine::evaluate` denies when `profile` is `None`.
- `AgentMeshClient` without `policy_yaml` inherits the deny default.
- Callers that need a permissive sandbox must load an explicit allow policy.

Loaded capability profiles keep their existing fall-through behavior for
out-of-scope actions. That path is separate from the empty-profile contract and
is tracked in `policy-engine/tests/parity/drift-catalog.json` language notes when
it remains intentional.

## Threat model impact

| Dimension | Direction |
|---|---|
| Authorization default | Strengthened (fail-open → fail-closed) for empty Rust engines |
| Cross-SDK consistency | Strengthened for the empty-policy case across five languages |
| Policy bypass surface | Reduced: omitting a profile can no longer silently authorize |
| Loaded-profile semantics | Unchanged for capability allowlists and out-of-scope fall-through |

## Tests

- `agent-governance-rust/agentmesh/src/policy.rs`:
  `test_no_profile_denies_by_default`
- `agent-governance-rust/agentmesh/src/lib.rs`:
  `test_client_without_policy_denies_by_default` and allow-all helpers for
  trust/audit happy paths
- Shared expectation table:
  `policy-engine/tests/parity/language-default-deny.json`

## How to update callers

```rust
// before: empty engine allowed every action
let engine = PolicyEngine::new();
assert!(engine.evaluate("shell:rm", None).is_allowed());

// after: load an explicit allow profile when permissive behavior is required
let engine = PolicyEngine::new();
engine.load_from_yaml(r#"
version: "1.0"
agent: local
policies:
  - name: allow-all
    type: capability
    allowed_actions: ["*"]
"#)?;
```
