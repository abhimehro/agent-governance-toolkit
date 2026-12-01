---
title: "Microsoft Upstream Divergence"
last_reviewed: 2026-12-01
owner: agt-maintainers
---

# Microsoft Upstream Divergence

This repository is maintained as a public fork of
`microsoft/agent-governance-toolkit`. Product and policy behavior should stay
aligned with Microsoft `main`. Fork-only commits are limited to local tooling
(Trunk, Sonar, Causari) unless a change is intentionally ported upstream.

## Quick check

```bash
git fetch https://github.com/microsoft/agent-governance-toolkit.git main
python scripts/check_upstream_divergence.py --upstream FETCH_HEAD
```

With a configured `upstream` remote:

```bash
git remote add upstream https://github.com/microsoft/agent-governance-toolkit.git
git fetch upstream main
python scripts/check_upstream_divergence.py --upstream upstream/main
```

Exit `0` means the fork is not behind Microsoft `main` and every path that
differs from the merge-base is on the intentional allowlist. Exit `1` means the
fork is behind upstream or carries unexpected file diffs. Exit `2` means the
upstream ref is missing locally.

## Intentional fork allowlist

`scripts/check_upstream_divergence.py` currently allows only:

| Path | Why it stays fork-local |
|------|-------------------------|
| `.trunk/` | Trunk lint/format config for this fork |
| `.sonar-config.json` | SonarCloud project binding for `abhimehro` |
| `.causari/` | Causari session metadata |

Do not add product, policy, SDK, or docs paths to the allowlist. Those belong on
Microsoft `main` or must be re-evaluated as real divergence.

## Sync cadence

1. Fetch Microsoft `main`.
2. Run `python scripts/check_upstream_divergence.py --upstream FETCH_HEAD`.
3. If `behind > 0`, merge or rebase Microsoft `main` first.
4. Re-run the checker and keep only allowlisted tooling deltas ahead of upstream.
5. For policy or SDK behavior changes, open or track an upstream contribution
   rather than keeping a long-lived private fork of the contract.

## Related contracts

- Cross-language empty-policy default-deny:
  [`docs/security/audits/2026-12-01-rust-default-deny-parity.md`](../security/audits/2026-12-01-rust-default-deny-parity.md)
- ACS cross-SDK parity fixtures: `policy-engine/tests/parity/`
- Language package matrix: [`docs/PACKAGE-FEATURE-MATRIX.md`](../PACKAGE-FEATURE-MATRIX.md)
