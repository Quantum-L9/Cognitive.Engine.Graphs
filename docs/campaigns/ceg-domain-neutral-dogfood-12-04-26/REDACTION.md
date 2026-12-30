<!-- L9_META
l9_schema: 1
origin: domain-specific
engine: graph
layer: [docs, campaign]
tags: [l9-org, evidence, redaction]
owner: engine-team
status: active
/L9_META -->

# Redaction of 2026-12-30

This repository is public. Six files of this campaign named files, decision records, declared packages and
languages of three private repositories. That text is replaced: a file name by `redacted/private-NNN`, the
rest by `redacted`. The originals are kept in a private repository of the organization.

**The campaign's result does not move.** Repository names, counts, order, line numbers, revisions, and every
record, edge, evidence and capability id are as they were. No score, rank or finding was computed again,
and "no demonstrated leverage" stands.

What does not match any more, on purpose:

- The records of the runs (`lanes/S2/COMPILE-RECEIPT.md`, `lanes/S2/extract/MANIFEST.jsonl`,
  `lanes/S3/REPRODUCTION.json`, `lanes/VERIFY/S4/replay.jsonl`, `lanes/VERIFY/S4R/replay.jsonl`) name the
  digests of the files they used. Those are the originals below, not the files that stand here now.
- `record_sha256` in a redacted extract record is the digest of the original record.

| File | sha256 of the original |
|---|---|
| `lanes/S2/extract/edge-records.jsonl` | `a546a4b238a4920132b87dba845b7e54122338279b3a7e04e5a868d1dda28c1c` |
| `lanes/S2/extract/repository-records.jsonl` | `64dffba8491984213eb50a9881e440d966db17bd4c0cf7095534283f7dea6dfc` |
| `lanes/S2R/batches.jsonl` | `342bca97f90204b5f274411284da2c7747e368d9ceb321cb90277429bc0b2f1d` |
| `lanes/S2R/manifest.jsonl` | `3ddbc7539fe4a3172d5bcb765afc3432cd3038174b1deead8b1b6b9f5a38c119` |
| `tests/fixtures/design_packs/l9-org/s2-snapshot/batches.jsonl` | `7a0af2e9a0ec15833668a7540cfd3cd4f1041a1db90faaa67e4661b60cfc882e` |
| `tests/fixtures/design_packs/l9-org/s2-snapshot/manifest.jsonl` | `9a191925ee4fc851790b82434837c7f70d4edc9b46f8c32d7549ece86b02aeca` |

The two manifests were generated again by the campaign's own `lower.py` scripts. The earlier files remain in the
Git history.
