# Agent Learnings

This file captures non-obvious patterns and gotchas discovered by agents working in this repo.
Agents should append new learnings here when they discover patterns that would help future sessions.
Review periodically and promote stable learnings to CLAUDE.md or relevant rule files.

## Format
- **[date] Category: description** — brief explanation

## Learnings
<!-- Agents: append new entries below this line -->

- **[2026-12-16] Numerics: vectorise dominance exactly by encoding non-finite as -inf.** `_dominates` lets a finite value beat NaN/inf/None and ties two non-finite values; NumPy comparisons with NaN are always false. Negate minimised dims, then map every non-finite or non-numeric value to `-inf`: plain `>=`/`>` then equals `_dominates` bit for bit. Batched sums must keep the scalar loop's addition order (per-outcome key order, separate multiply and add) or near ties reorder; prove it against a golden replay, not a tolerance.
- **[2026-12-05] Parallel lanes: never point two lanes at the same append-only file.** Two parallel PRs that each appended a section to `docs/contracts/BROAD_EXCEPT_BOUNDARIES.md` collided textually twice, and the publish gate blocked the second push. Give each lane its own file, or sequence the lanes.
- **[2026-12-05] Broad excepts: a default-off flag cannot satisfy L9-PYTHON-BROAD-EXCEPT.** Keeping the broad catch for the flag-off path still leaves `except Exception` in the source, which the scanner flags. Either narrow the catch, with a test proving behavior is identical, or keep it with a `# broad-except retained (#642)` marker and a ledger row.
- **[2026-12-22] CI: a public repository cannot call a reusable workflow that lives in a private one.** The run fails at startup with no job and no log, on every event. `node-seam-acceptance.yml` called Constellation.Gate's `accept-node-seam.yml` that way and never ran once, while binding PRs kept advancing its `uses:` ref. Check the private producer out with a read token and run its own entry script from the checkout instead; a workflow whose runs show zero jobs is a broken caller, not a failing test.
