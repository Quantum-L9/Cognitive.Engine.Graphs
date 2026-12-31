<!-- L9_META
l9_schema: 1
origin: engine-specific
engine: graph
layer: [docs]
tags: [campaign, l9-domain-intelligence-expansion-01, lane, audit]
owner: engine-team
status: active
/L9_META -->

# Lane DIX-AUD-REC: record this campaign's two auditors in this repository

Campaign: L9-DOMAIN-INTELLIGENCE-EXPANSION-01. Assigned by the CTO, session_01X2K62JtcqZC7UMbuju7jiS, on 2026-12-31.

Brief-SHA256: f4c5ab9600feda88a29609b30e18954389d98bc06de1a5d86a6aba70aca3133e

The CTO supplied this digest with the brief.

## Objective

A builder may apply an auditor's commit only when `docs/campaigns/<campaign>/cto-grants.json` names that auditor
on main of the repository the commit is for. This campaign had no such record here. #936 added one for another
campaign and is the pattern.

## The record

`../cto-grants.json` follows Cursor-Governance `governance/cto-mode/schemas/cto-grants.schema.json`
(`l9.cto-grants/v1`). Its `grants` list is empty, so it grants no path. It names exactly two auditors. Both have
`cto_session` `session_01X2K62JtcqZC7UMbuju7jiS` and `author` `Claude <noreply@anthropic.com>`:

| `session` | `brief_sha256` |
|---|---|
| `session_01X2K62HFj2bUEXzS4wPzaQE` | `f224330a36118b9159a4337be5f6d1eb1a305958e2d2c011de1e571805f907a6` |
| `session_01X2K62Ju3P4KyN7bRdP6NAB` | `32af84e112ffa61f3a1b444a378af8be6deb5a0306d48afc1dfb2938cb7da167` |

The CTO supplied every value. The auditors do not write this file. The builder does not have the auditors' briefs,
so it did not recompute the two `brief_sha256` values.

## Acceptance criteria

- AC-1: the file passes that schema and Cursor-Governance `ops/scripts/validate_cto_grants.py`. The builder ran the
  validator on this tree: it passed.
- AC-2: `auditors` holds exactly the two entries above.
- AC-3: the pull request changes only the two files under Write paths, and the merge starts no release and no
  deployment.

## What the merge starts

These workflows run on a push to main: `audit.yml`, `ci-quality.yml`, `ci.yml`, `codeql.yml`, `compliance.yml`,
`contracts.yml`, `docker-build.yml`, `l9-lint-test.yml`, `lint-autofix.yml`, `node-seam-acceptance.yml` and
`supply-chain.yml`. None of them releases or deploys. As on every merge, `docker-build.yml` publishes the image of
main; the image copies nothing from `docs/`.

A release needs a new version in `pyproject.toml`. The version stays 2.8.0, whose tag exists. A deployment needs
`l9-release.yml`, which starts only by hand.

## Write paths

- `docs/campaigns/L9-DOMAIN-INTELLIGENCE-EXPANSION-01/cto-grants.json`
- `docs/campaigns/L9-DOMAIN-INTELLIGENCE-EXPANSION-01/lanes/DIX-AUD-REC.md`

## Not in this lane

Any path grant, any pull request the auditors judge, and any change to the tool that reads the record.
