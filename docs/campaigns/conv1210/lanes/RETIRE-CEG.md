<!-- L9_META
l9_schema: 1
origin: engine-specific
engine: graph
layer: [docs]
tags: [campaign, conv1210, lane-spec, retire-ceg]
owner: engine-team
status: active
/L9_META -->

# Lane RETIRE-CEG — retire bespoke release/deploy workflows in CEG (campaign conv1210)

Brief-Kind: builder

## CONTEXT

Founder directive (2026-12-11, relayed by the master): "No bespoke deployment pipelines where the
centralized machinery already satisfies the requirements." Master ruling: GO for workflow
retirement; protected files are HELD.

Centralized path in Quantum-L9/Cognitive.Engine.Graphs:

- Core release engine via the l9-repo-template Release schedule, which produced v2.5.0
  (run 48632694520).
- `.github/workflows/l9-release.yml`, which dispatches `l9.release.requested.v2` to l9-deploy.
- `.l9/deployment.yaml` (l9.deployment-profile/v2).

## SCOPE

Write, Quantum-L9/Cognitive.Engine.Graphs:

- delete `.github/workflows/k8s-deploy.yml`;
- delete `.github/workflows/release-drafter.yml`, plus its config (`.github/release-drafter.yml`)
  if present;
- deploy-path docs (README / docs runbooks) that point at k8s, compose or Helm, so they point only
  at l9-deploy;
- the lane spec.

HELD — do NOT edit or delete (rule 93 protected, needs a human APPROVED): `docker-compose*.yml`,
`Dockerfile*`, any k8s/helm/kustomize/deploy manifest directory.

Read-only: Quantum-L9/l9-ci-core, Quantum-L9/l9-repo-template, Quantum-L9/l9-deploy.

Non-goals:

- no change to docker-build.yml or l9-release.yml;
- no deleting GitHub Releases or tags.

Stacking base: origin/main. Fresh worktree (`bash ops/scripts/agent_worktree_start.sh --agent-id
<id> --task-id RETIRE-CEG` or a fresh clone).

## SPEC

- **T1. Coverage proof (PR body).** For each retired workflow, list every job and its function, and
  name the centralized capability that covers it, with file:line in Core, the template or
  l9-deploy:
  - release notes, changelog, tag, GitHub Release and assets: Core `tools/l9_release`;
  - image build and push on tag: docker-build.yml, kept;
  - deploy: l9-release.yml → l9-deploy deploy-dispatch.

  Any function with NO centralized equivalent is a CTO-QUESTION before deletion; do not silently
  drop it.
- **T2. Workflow removal.** Delete the two workflow files and the release-drafter config. Confirm
  that no other workflow `uses:` or `workflow_run`-depends on them (grep `.github/`). Confirm that
  no branch-protection required check names a job from them: read the required checks with
  `gh api repos/Quantum-L9/Cognitive.Engine.Graphs/branches/main/protection/required_status_checks`
  if readable; otherwise report UNKNOWN.
- **T3. Docs.** Update only the deploy-path wording so it names l9-deploy as the sole deploy path.
- **T4. HELD diff, prepared only.** Put in the PR body, under a heading "HELD: protected removal
  diff (needs APPROVED)", the exact `git rm` list and the exact diff that would:
  - remove `docker-compose.prod.yml` as a deploy path;
  - remove the k8s/helm/kustomize manifest tree(s), if CEG has any;
  - remove their doc references.

  Do NOT commit it.
- **T5. Stale draft releases.** CEG has an unpublished draft release `v2.5.1` (2026-10-22, from
  release-drafter). Read Core `tools/l9_release/publish.py` and `plan.py` (l9-ci-core main), plus
  the GitHub REST semantics they use. Answer, with file:line, whether an existing DRAFT with
  tag_name `v2.5.1` would make the Core engine fail or refuse to cut `v2.5.1`. Report the verdict
  in the PR body and as a CTO-STATUS line. Do not delete the draft.
- **T6.** Required CI is green at the PR head and the PR is mergeable clean.

## PUBLISH

Scoped commits, then `l4_local.py authorize-release`, then (as a separate call)
`PR_REMEDIATE=0 make pr`. Write a ready-to-merge CTO-STATUS line with the PR and head, then an idle
line. Follow the dirty-tree recovery procedure from the CTO's standing directive; never use bypass
flags.

## Lane-local decisions (builder)

- **D1. Registry entries follow the files.** `tools/l9_meta_injector.py` `FILE_REGISTRY` registers
  both retired workflows. Its `check` (run by `make validate` in the required Analyze job) counts a
  registered-but-absent file as `MISSING`, a failing status (`FAILING_STATUSES`). The entries are
  removed with the files, and the matching optional (`required: false`) entries in
  `tools/l9_template_manifest.yaml` go too, so neither registry names a file that no longer exists.
- **D2. k8s-deploy Slack notification dropped (CTO ANSWER 2026-12-11).** The step only announced
  the k8s pipeline's own outcome; with the pipeline retired there is no event left to report. Known
  delta: deploy notifications now come from l9-deploy run status/receipts; no Slack hook. No
  replacement notification is in scope. The k8s-only repository variables and secret notes
  (`.github/env.template` section 4, `SLACK_NOTIFICATIONS_ENABLED`, `KUBECONFIG`,
  `SLACK_WEBHOOK_URL`; `.github/scripts/setup-repo-vars.sh` reminder) are removed with it.
