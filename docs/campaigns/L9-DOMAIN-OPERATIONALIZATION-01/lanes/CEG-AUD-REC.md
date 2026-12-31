<!-- L9_META
l9_schema: 1
origin: engine-specific
engine: graph
layer: [docs]
tags: [campaign, l9-domain-operationalization-01, lane, audit]
owner: engine-team
status: active
/L9_META -->

# Lane CEG-AUD-REC: record this campaign's auditor in this repository

Campaign: L9-DOMAIN-OPERATIONALIZATION-01. Assigned by the CTO, session_01X2K62GfAezbcF68WRQL2Li, on 2026-12-31.

Brief-SHA256: b2adf7ab5dbfb5142b8293df7a5bf08d0781feb0cabe9467b193323864ac5e12

The CTO supplied this digest with the brief.

## Objective

A builder may apply an auditor's commit only when `docs/campaigns/<campaign>/cto-grants.json` names that auditor
on main of the repository the commit is for. The record is on Cursor-Governance main since #2489 (`fa102c28`),
and this repository has none. #933 needs it for the auditor's test of finding F-933-1. This lane adds the same
record.

## The record

`../cto-grants.json` is a byte-for-byte copy of the file on Cursor-Governance main, sha256
`423a036190b88886326c8feb257d1d5f419ea2bdcd605077a0a69c0750c4db1c`. It follows Cursor-Governance
`governance/cto-mode/schemas/cto-grants.schema.json` (`l9.cto-grants/v1`): an empty `grants` list, so it grants
no path, and exactly one auditor.

| Field | Value |
|---|---|
| `session` | `session_01X2K62K81VMxXzaTpYZiN46` |
| `cto_session` | `session_01X2K62GfAezbcF68WRQL2Li` |
| `author` | `Claude <noreply@anthropic.com>` |
| `brief_sha256` | `4ff651cb06a331ef4a5f1012077277d912c1bfde1fdb47d96794eac3bd5d9fc4` |

The CTO supplied all four values. The auditor does not write this file. The builder does not have the auditor's
brief, so it did not recompute `brief_sha256`.

## Acceptance criteria

- AC-1: the JSON file is byte-identical to the one on Cursor-Governance main, and passes that repository's schema
  and `ops/scripts/validate_cto_grants.py`.
- AC-2: the pull request changes only the two files under Write paths.
- AC-3: the merge starts no release and no deployment.

## What the merge starts

These workflows run on a push to main: `audit.yml`, `ci-quality.yml`, `ci.yml`, `codeql.yml`, `compliance.yml`,
`contracts.yml`, `docker-build.yml`, `l9-lint-test.yml`, `lint-autofix.yml`, `node-seam-acceptance.yml` and
`supply-chain.yml`. None of them releases or deploys. As on every merge, `docker-build.yml` publishes the image
under `main`, `latest` and its commit; the image copies nothing from `docs/`. `lint-autofix.yml` may open a pull
request with Ruff's corrections.

A release needs a new version in `pyproject.toml`, from which Core's release runner cuts a tag. The version stays
2.8.0, whose tag exists. A deployment needs `l9-release.yml`, which starts only by hand on a version tag.

## Write paths

- `docs/campaigns/L9-DOMAIN-OPERATIONALIZATION-01/cto-grants.json`
- `docs/campaigns/L9-DOMAIN-OPERATIONALIZATION-01/lanes/CEG-AUD-REC.md`

## Not in this lane

Any path grant, the branch of #933, and any change to the tool that reads the record.
