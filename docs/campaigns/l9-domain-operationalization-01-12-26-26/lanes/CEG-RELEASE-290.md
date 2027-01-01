<!-- L9_META
l9_schema: 1
origin: domain-specific
engine: graph
layer: [docs, campaign]
tags: [release, changelog, run-sheet, rollback]
owner: engine-team
status: active
/L9_META -->

# CEG-RELEASE-290: release 2.9.0, prepared and held

Brief-SHA256: e31dc7f53ca119e2789802a247f27551402142ea3dc4b6d9096a57a80fc1e132

The CTO supplied this digest. The builder did not recompute it.

## Objective

Release 2.9.0 is ready to go out, and nothing of it has started. This lane changes the version, the changelog and this
file, and states five settings in the deployment contract (below). It releases, tags, merges, deploys and
dispatches nothing.

## The number

2.9.0, a minor release.

- **Not a patch:** it adds abilities and a DomainSpec schema version (2.3.0), and eight settings are on by default.
- **Not a major:** nothing a caller, a pack or an operator uses is gone. The modules removed in #956 were not reached by
  an action, a setting or a pack, and CEG is an application: no product installs the engine as a library.

## What changes in the running service

Since 2.8.0 eight defaults in `engine/config/settings.py` are on (#977). The contract names none of them, so the code's
default holds unless the secret store says otherwise. The changelog lists them. The one that acts at once:
`PACKET_STORE_ENABLED`. Both targets already have `PACKET_STORE_DSN`, which a deployment requires, so every request
and answer is stored from the first one on. Nothing deletes them.

`l9-ops` stays 0.8.0-reviewed (sha256 `0b5d5db2…`), and so does every setting the contract named in 2.8.0.

`.l9/deployment.yaml` differs in three things:

- PlasticOS is 1.11.1-reviewed (sha256 `7928e0c4…`) instead of 1.10.0-reviewed (`efa76cc3…`), on both targets (#977).
- The PacketStore's start script changed in form (#930), so its folder has a new name. A deployment starts that
  PostgreSQL server again; its data volume stays.
- The settings that decide whether old or withdrawn facts count are written down at their defaults:
  `MATCH_FACT_STATUS_ENABLED`, `SYNC_STALE_ROW_GUARD_ENABLED`, `RELATIONSHIP_WITHDRAWAL_ENABLED` and
  `WITHDRAWN_EDGES_EXCLUDED_ENABLED` are `false`, `MATCH_FACT_STATUS_LIMIT` is `50`. Nobody here can see whether the
  secret store sets one of them. The contract outranks the store, so after the deployment the store cannot change
  matching. It holds for both targets: trying the proposed `l9-ops` pack on staging needs its own change to the contract.

## The trial

`l9 release DRY_RUN=1` runs the repository's own checks and tests in a clean clone and builds twice. It publishes
nothing. Its result belongs to one exact commit, so it stands in the pull request's text and not here. **A later commit
on the pull request needs a new trial.** Other merges into `main` do not void it, but the release run then repeats the
checks on a commit the trial did not see.

## Run sheet

Every time was measured on 2.6.2, 2.7.0 and 2.8.0. In all: about 35 minutes.

Before step 1: the order to release and deploy exists and is recorded, and the trial passed on the pull request's head.

### Which commit becomes the release

**The release takes the tip of `main` at the moment it runs, not the merge commit of this pull request.** Other work may
reach `main` at any time, so there are two gaps:

- **Between the trial and the merge.** GitHub merges a branch that lacks the newest `main`, so nothing stops this.
  Look right before step 1; it must print 0. Any other number means that `main` moved: merge it in, run the trial again.

  ```bash
  gh api repos/Quantum-L9/Cognitive.Engine.Graphs/compare/main...<head> --jq .behind_by
  ```

- **Between the merge and the release run,** usually one to two minutes.

What arrives in a gap is released as 2.9.0 without a trial of ours and without a line in the changelog. The run does
repeat all checks and tests on it. Step 2 shows whether that happened, before staging.

```bash
GOV="$HOME/.cursor-governance"; GOV_PY="$GOV/.venv/bin/python"; REPO=Quantum-L9/Cognitive.Engine.Graphs
DEPLOYER=<the repository docs/DEPLOYMENT.md names under "Deploy New Version">
WS=<a checkout of this repository at main>
```

| # | Step | Takes |
|---|---|---|
| 1 | Merge | 1 min |
| 2 | Release | 6 min |
| 3 | Staging: image and request | 5 min |
| 4 | Staging: deployment and check | 5 min |
| 5 | Backup of production | 2 min |
| 6 | Production: image and request | 5 min |
| 7 | Production: deployment and check | 5 min |
| 8 | Look again after an hour | 1 min |

**1. Merge.** Mark the pull request ready, then merge its exact head.

```bash
"$GOV_PY" "$GOV/ops/autonomy/stack_safe_merge.py" --repo $REPO --pr <n> --head-sha <head> --run
```

It must print the merge and a line `RELEASE-DISPATCH … result=dispatched run=<url>`. **So this merge starts the
release.** It deploys nothing. A merge made another way starts no release; step 2 then needs its second command.

**2. Release.** Follow the run that step 1 printed. It repeats the checks, then writes the tag `v2.9.0` and the GitHub
Release.

```bash
gh api repos/<owner>/<name>/actions/runs/<id> --jq '.status+" "+(.conclusion // "")'   # completed success
make -C "$GOV" release WS="$WS" DISPATCH=1 WAIT=1   # only when step 1 dispatched nothing
"$GOV_PY" "$GOV/skills/l9-release-publication/scripts/verify_release_tag.py" --remote $REPO --tag v2.9.0 --kind any --peeled-commit <commit of the run's plan> --require-remote   # MATCH
"$GOV_PY" "$GOV/skills/l9-release-publication/scripts/verify_github_release.py" --remote $REPO --tag v2.9.0 --peeled-commit <the same commit>   # RELEASE_VERIFIED
```

Then compare the tag with `<head>`, the head the trial ran on. This covers both gaps:

```bash
git -C "$WS" fetch origin main --tags && git -C "$WS" log --oneline --no-merges <head>..v2.9.0
git -C "$WS" diff --stat <head> v2.9.0   # of these, engine/, chassis/, scripts/, tools/deps/, Dockerfile, uv.lock and .l9/deployment.yaml reach the service
```

The second prints nothing when the release is what the trial tested; the first names what came in, and a squashed merge
also shows itself there. Anything in the second: read it before staging. A change to the served
packs, a setting or a default stops the release here; the tag stays, nothing is deployed, and the repair is 2.9.1.

**3. Staging, image and request.** The tag starts no deployment by itself.

```bash
gh api -X POST repos/$REPO/actions/workflows/l9-release.yml/dispatches -f ref=v2.9.0 -f "inputs[environment]=staging"
```

The run `L9 Release` on `v2.9.0` must end with `success`. That says only that the request was accepted.

**4. Staging, deployment and check.**

```bash
make -C "$GOV" release WS="$WS" DEPLOY_RESULT=v2.9.0 DEPLOY_ENV=staging WAIT=1
```

It must print `DEPLOYED: Quantum-L9/Cognitive.Engine.Graphs v2.9.0 to staging`. The line `version not reported` is
normal for CEG. Anything else: stop, production is untouched.

**5. Backup of production**, while it still runs 2.8.0. The run and the digest are those of the 2.8.0 deployment.

```bash
RUN=52869105202; PLAN=sha256:12dbc14ff8b1a1f870e0fa9bfeacb7b0d1a54e62e09617f4c5bd81dc2ff98a46
gh api -X POST repos/$DEPLOYER/actions/workflows/backup.yml/dispatches -f ref=main -f "inputs[run]=release" \
  -f "inputs[environment]=production" -f "inputs[deployment-run-id]=$RUN" -f "inputs[expected-plan-digest]=$PLAN"
```

Two runs follow, a short one and the backup itself. Both must end with `success`.

**6. Production, image and request.** As step 3, with `inputs[environment]=production`.

**7. Production, deployment and check.** As step 4, with `DEPLOY_ENV=production`. It must print `DEPLOYED: … v2.9.0 to
production`. Nothing else has to be switched or loaded. The container's log must not show `PacketStore.persist failed`:
then requests are answered, but not stored, and each one waits for the failed attempt.

**8. After an hour,** compare the first hour with the hour before. `worse` is a reason to look at the failed requests,
not a reason to go back by itself.

```bash
make -C "$GOV" cc-read VIEW=health METRIC=infra.observability REPOSITORY=$REPO   # field since_deploy
```

### What else runs in that hour

- The merge starts the usual checks on `main` and builds a container image for it. That image is deployed nowhere.
- Scheduled: the deployer's nightly operations at about 07:13Z (1 to 2 minutes) and CEG's deep test run at about 07:20Z
  (11 to 28 minutes). Neither deploys CEG. A deployment that meets the host's lock waits for it.

### The way back to 2.8.0

A deployment that fails its health check puts 2.8.0 back by itself, and its receipt says whether that worked. Going back
later is a decision of its own and needs its own order. It takes about 1.5 minutes for each target:

```bash
RUN=<the 2.9.0 deployment run of that target, printed by DEPLOY_RESULT>
ID=$(gh api repos/$DEPLOYER/actions/runs/$RUN/artifacts --jq ".artifacts[]|select(.name==\"validated-deployment-$RUN\")|.id")
gh api repos/$DEPLOYER/actions/artifacts/$ID/zip > plan.zip && PLAN=$(unzip -p plan.zip plan.json | jq -r .plan_digest)
gh api -X POST repos/$DEPLOYER/actions/workflows/rollback.yml/dispatches -f ref=main -f "inputs[environment]=<target>" \
  -f "inputs[deployment-run-id]=$RUN" -f "inputs[incident-id]=<a name>" -f "inputs[expected-plan-digest]=$PLAN"
make -C "$GOV" release WS="$WS" DEPLOY_RESULT=v2.8.0 DEPLOY_ENV=<target>
```

- It leads to the version that ran before, and to no other. That is 2.8.0 as long as 2.9.0 was deployed once.
- It does not restore a database. What 2.9.0 stored stays: packets in PostgreSQL; outcomes, weight proposals and scenarios
  in the graph. 2.8.0 does not read them with its own defaults. To delete them is a decision of its own.
- The tag `v2.9.0` stays. A tag is never moved or deleted.

## Acceptance criteria

| # | Criterion | Where |
|---|---|---|
| 1 | The version is 2.9.0 in every file the repository ties to it | `test_repository_spec_dependencies.py`, `uv lock --check` |
| 2 | The changelog has a dated section, true of every change since 2.8.0 that someone who runs or calls CEG notices | `CHANGELOG.md` |
| 3 | The trial passed on the pull request's exact head, and published nothing | the pull request's text |
| 4 | Every difference in the deployment contract is named above | `git diff v2.8.0 -- .l9/deployment.yaml` shows the start script, the PlasticOS pack and the five lines; `test_deployment_staging.py` holds the five |
| 5 | The run sheet has each command, its expected output, its time and the way back | above |
