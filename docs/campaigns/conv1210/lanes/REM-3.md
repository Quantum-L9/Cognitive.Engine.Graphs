<!-- L9_META
l9_schema: 1
origin: engine-specific
engine: graph
layer: [docs, campaigns]
tags: [campaign, conv1210-rem, rem-3, ceg-rel-sbom, ci, docker]
owner: engine-team
status: active
/L9_META -->

# Lane REM-3 CEG-REL-SBOM — tag-build SBOM release-asset 403 (campaign conv1210-rem)

Brief-Kind: builder

## CONTEXT

Overnight remediation campaign. An integration-reliability defect, verified genuine.

On the release tag v2.5.0, Quantum-L9/Cognitive.Engine.Graphs "Docker Build & Push" failed (run 48633560521):

- The sbom-action tries to attach the SBOM to the GitHub Release.
- The job token has only `contents: read` (`.github/workflows/docker-build.yml:36-40`).
- The result is a 403 at the sbom step (:120-127), and the Trivy SARIF upload (:139-142) never runs.

## SCOPE

Write: Quantum-L9/Cognitive.Engine.Graphs `.github/workflows/docker-build.yml`, plus the lane spec.

Non-goals:

- no change to image contents or tags;
- no permission broadening beyond the one job that needs it;
- no skip.

Stacking base: origin/main.

## SPEC

- Spec file: `docs/campaigns/conv1210/lanes/REM-3.md` (copy this brief into it as the first commit)
- S1: choose the least-privilege fix and justify it in the PR body:
  - either grant `contents: write` only to the SBOM job and only on tag refs;
  - or set sbom-action `upload-release-assets: false` and keep the SBOM as a workflow artifact.
  Check first whether l9-repo-template's release publishes its own SBOM or assets, and prefer whichever option matches that established intent.
- S2: Trivy SARIF still uploads on tag builds, with `security-events: write` on that job only.
- S3: prove the fix with a workflow_dispatch of docker-build on the branch, if one can exercise the path.
  - Do NOT re-run or re-tag v2.5.0, and do not create any tag.
  - If only a tag can exercise the path, explain the corrected permissions and report a CTO-QUESTION instead.
- S4: required CI is green at the PR head and the PR is mergeable clean.

## PUBLISH

Scoped commits, then `l4_local.py authorize-release`, then (as a separate call) `PR_REMEDIATE=0 make pr`. Write a ready-to-merge CTO-STATUS line with the PR and head, then an idle line.
