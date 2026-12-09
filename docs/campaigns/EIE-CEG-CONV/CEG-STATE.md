<!-- L9_META
l9_schema: 1
origin: engine-specific
engine: graph
layer: [docs]
tags: [campaign, eie-ceg-conv, campaign-state]
owner: engine-team
status: active
/L9_META -->

# EIE-CEG-CONV — CEG state at live heads

Snapshot of `Quantum-L9/Cognitive.Engine.Graphs` for campaign EIE-CEG-CONV,
read from GitHub REST on 2026-12-09 (≈02:15 UTC). Nothing here is copied from
a brief or a handover; every sha below is what the API returned.

- `main` head: `7f43cd0eed1794917053ff5eba360a365acf9fee` (`GET /repos/{o}/{r}/commits/main`).
- Sources: `GET /pulls/{n}` (state, merge sha, head), `GET /pulls/{n}/files`
  (lane, from the lane report path under
  `docs/campaigns/eie-ceg-conv-12-08-26/<LANE>/REPORT.md`),
  `GET /commits/{sha}/check-runs` (CI).

## Campaign PRs #741–#749

| PR | Lane | State | Merge sha | Merged at (UTC) | Head sha |
|---|---|---|---|---|---|
| #741 | CEG-BREAKER-CHARACTERIZE | merged | `4f7101798ce2993c590b40953a09308daefd09a1` | 2026-12-08T22:59:10Z | `195c05b36b6a21a503833f5c49999f5b3929175e` |
| #742 | CEG-RECOVERY-HEALTH | merged | `1b9dae55ebcf83c9972a0dcca13119cb9cd18115` | 2026-12-09T00:36:35Z | `6b9896c097248823e413e761084048c3cc35b4d7` |
| #743 | CEG-PROFILE-COMBINED | merged | `9afbe8a60860d7015c2ef9484cb1f91597cff834` | 2026-12-08T23:28:00Z | `b93c3f696563424efa2d60da14ce08fa87c45379` |
| #744 | CEG-INTAKE-UNREACHABLE-GUARD | merged | `e80aba4ea05273de51a8fda1c3c2db323873e2e1` | 2026-12-08T23:52:13Z | `302197e42e093d8a3e1af0bd8978e070a5c691e2` |
| #745 | CEG-WITHDRAWN-READER-COVERAGE | merged | `45bab5332c0ab580b1247ddea58cfb8daef74553` | 2026-12-08T23:28:18Z | `1b14099465ce789739cb3f5c2877f41cb27185da` |
| #746 | CEG-BREAKER-LEDGER | closed, not merged (superseded by #747) | — | — | `a85f3644e80959d9e88cacc0f884e42eb0ac8d32` |
| #747 | CEG-BREAKER-LEDGER (v2) | merged | `a2b85ae0c9373bd825c580f362b6a44d748a6eef` | 2026-12-08T23:52:29Z | `85e904a7212fe8b0ba685cad86f92593970fdbdd` |
| #748 | CEG-STATE-LIFECYCLE-ACCESSOR | merged | `099ebead941c60c1ef6a7354f76a01c67b7ec04f` | 2026-12-09T01:26:12Z | `9b9d5976f99209ab0e0fec9bcd5caaae4760b346` |
| #749 | CEG-A20-CONTRACT-RED | merged | `7f43cd0eed1794917053ff5eba360a365acf9fee` | 2026-12-09T01:26:27Z | `f5606d1d94ca8b9d54f7d48f96a783af26a07b32` |

Eight lanes, eight merged PRs; #746 is the closed first attempt of
CEG-BREAKER-LEDGER. #749's merge sha is the current `main` head.

Reconciliation with `CTO-HANDOVER.md`: it cites `CEG#742 (6b9896c0)`. GitHub
returns `6b9896c0…` as #742's **head** sha; its merge sha is `1b9dae55…`. The
#748 (`099ebead`) and #749 (`7f43cd0e`) citations match the merge shas.

## Open PRs

CI is the check-run conclusions on the head sha. The combined commit-status API
reports `pending` with zero statuses for every head below, so the check runs are
the whole CI signal.

| PR | Branch | Head sha | CI on head | Note |
|---|---|---|---|---|
| #740 | `agent/cto-intelligence/eie-ceg-conv-d19-register` | `af2c6cada58faf1d0c4416baa450f8f3f5ce5faf` | 27 runs: 20 success, 6 skipped, 1 cancelled (`pr / body`) | EIE-CEG-CONV handoff, D19 closure and decision register; `mergeable_state=blocked` |
| #738 | `dependabot/uv/uvicorn-standard--gte-0.42-and-lt-0.56` | `45534807ae3bc38f5374239dab61228604e0653c` | 47 runs: 30 success, 15 skipped, 1 neutral (Scorecard), 1 failure (`Analyze (central Core)`) | dependabot, not a campaign PR |
| #737 | `dependabot/uv/python-minor-patch-e66d532b89` | `24da70fa88248a369ed9fcf6e58f9e5689e874d7` | 47 runs: 30 success, 15 skipped, 1 neutral (Scorecard), 1 failure (`Analyze (central Core)`) | dependabot, not a campaign PR |
| #736 | `dependabot/github_actions/actions-minor-patch-d626b7ba47` | `c527c24c9b05fa6fcf4c6da721f947ffe4e67f73` | 47 runs: 30 success, 15 skipped, 1 neutral (Scorecard), 1 failure (`Analyze (central Core)`) | dependabot, not a campaign PR |
| #735 | `agent/claude/ceg-dn-handoff` | `978b9840c5a33a601935d07bab7325b62476fca9` | 50 runs: 37 success, 12 skipped, 1 neutral (Scorecard), 0 failures | CEG-DOMAIN-NEUTRAL-DOGFOOD handoff (D19) |

Not diagnosed here (outside this lane's paths): the `pr / body` cancellation on
#740 and the `Analyze (central Core)` failure on the three dependabot heads.
Each needs its owner's diagnosis before the PR can merge.
