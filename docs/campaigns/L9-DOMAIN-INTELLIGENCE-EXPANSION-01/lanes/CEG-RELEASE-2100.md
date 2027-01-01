<!-- L9_META
l9_schema: 1
origin: domain-specific
engine: graph
layer: [docs, campaign]
tags: [release, changelog, run-sheet, rollback]
owner: engine-team
status: active
/L9_META -->

# CEG-RELEASE-2100: release 2.10.0, prepared and held

Ordered by the CTO as DIX-A96, DIX-A97, DIX-A102, DIX-A106 and DIX-A108.

> **State on 2027-01-01, 20:37 UTC.** The pull request was merged and `v2.10.0` published before the conditions below were
> met: the comment that the receipt of `l9-ops` 0.12.0 names is not confirmed as the approval, and the trial ran without
> that pack. Do not deploy to production on the strength of this file.

## Objective

Release 2.10.0 is ready to go out, and nothing of it has started. This lane changes the version, the changelog and this
file. It puts three settings and a pack into the deployment contract. It releases, tags, merges, deploys and dispatches nothing.

## The number

2.10.0, a minor release.

- **Not a patch:** one domain can have its own settings, `l9-ops` gets a new pack, every match answer gains two keys.
- **Not a major:** nothing a caller, a pack or an operator uses is gone. One value changes its content:
  `scoring_meta.weights_used` was `{}` and now holds the weights that scoring used.

## What changes in the running service

`.l9/deployment.yaml` differs from 2.9.0 in five things. The first two were merged before this lane:

- **Two settings are on** for the whole process, so for PlasticOS too (#986): `OUTCOME_EVALUATION_BINDING_ENABLED` and
  `MATCH_EVALUATION_COORDINATES_ENABLED`.
- **The PacketStore's schema file changed** (#983), so its folder has a new name. A deployment starts that PostgreSQL
  server again; its data volume stays.
- **Two settings are written down at their default, `"false"`:** `MATCH_GATE_EXCLUSION_DIAGNOSTICS_ENABLED` and
  `MATCH_KNOWNNESS_ABSTAIN_ENABLED`. With either one on, an answer can hold rows marked not eligible, and readers
  refuse such an answer. The contract outranks the secret store, so the store can no longer switch them on.
- **`l9-ops` has five settings of its own** (`DOMAIN_SETTING_OVERRIDES`, #988 and #990). Four are on. The fifth,
  `SYNC_LINE_PROVENANCE_MARKER_ENABLED`, is off: one writer feeds `l9-ops`, so it does not depend on the two-writer
  settings of the process. Every other domain keeps the process
  values, which stay off.
- **`l9-ops` is 0.12.0-reviewed** (sha256 `55b6369d…`) instead of 0.8.0-reviewed (`0b5d5db2…`), on both targets.

**The pack and its settings go live in one deployment, and neither runs without the other.** Without the settings the
pack shows no status, and a reference that is no longer stated looks like one that is. With pack 0.8.0 the settings
work only in part: ended relations still count in two scores, and there is no guard and no status (#991).

**Withdrawal and the stale-row guard go together, on and off.** With withdrawal alone, an older load that arrives late
overwrites newer facts of a repository (#991).

The image also installs OpenTelemetry (#984). PlasticOS's pack and every other setting are those of 2.9.0. #980, #982
and #985 touch tests and offline tools only: the image holds `engine/`, `chassis/` and the entry script.

### Measured: match answers and outcomes

2.9.0 and the candidate each ran with their own contract's settings on one graph, with the packs that 2.9.0 serves
and invented data: 54 PlasticOS matches with 716 rows, over both directions and with callers' own weights, and 3
`l9-ops` matches. All ran again with learned weights in the graph. Requests came as Gate sends them, with an actor that is not the organization.

| Question | Result |
|---|---|
| Candidates, scores, order, every field of a row | equal in all |
| PlasticOS loads: full, newer, older, mistyped, and one labelled as a second writer's | same answers, row by row |
| PlasticOS graph afterwards, every property but times | equal |
| The same again with both two-writer settings, the writer map and the capture on in both versions | equal in all |
| New keys | `match_id` (equal to `query_id`) and `evaluation`, about 560 bytes together |
| Changed value | `scoring_meta.weights_used`: `{}` before, the weight of each score now |
| Outcome without the new coordinates | accepted as before, same answer, also when repeated |
| What is stored in addition | the outcome holds the weights CEG used for its match. Before: none, or those the caller sent |
| Outcome whose match is not known | stored as before |

- **PlasticOS may store a what-if scenario it did not store before.** When a caller names the match direction, a failed
  outcome is compared with the weights of successful ones. With weights on both, CEG can find one that was more than
  1.5 times as high, and did so in the test. With equal weights it found none. No ranking reads these scenarios.
- **Strict readers.** Gate passes an answer on without reading it, and Enrichment takes it as an open mapping; neither
  refuses a new key (read in their code). CEG's own schema of the answer names both keys. The Odoo side reads the
  answer's fields by name and ignores others: read in code, not run.

### Measured: `l9-ops` from 0.8.0 to 0.12.0 and back

One graph, invented packets, 2.9.0 and the candidate's engine in turn:

| Step | What a reader sees |
|---|---|
| 2.10.0, pack and settings, data loaded by 2.9.0 | the same rows and order, each `confirmed`; a reference scores 0.4 instead of 0.8 |
| after two loads that say how completely each source was read | confirmed and unconfirmed ones ranked, ended ones listed apart |
| outcomes | accepted; weights are proposed and none moves |
| 2.10.0, only the status off for `l9-ops` | no status shown, **ended facts stay left out** |
| back on 2.9.0 with pack 0.8.0 | no status shown, **ended facts are ranked again as if they held**, also after today's feed has run |
| forward again | the answers of before; nothing stored was lost |

- **Rows were counted, not only the status:** CEG answers `success` also when it refuses rows. With the settings of the
  contract every row of today's feed and of the new one was stored, also with both two-writer settings on for the
  process, and with only the first. Without the fifth setting of `l9-ops`, the repository rows were refused.
- **Feed.** Today's feed loads with the settings on. The feed that reports ended facts is refused wherever they are off, by 2.9.0 too. So it is switched on after the deployment, and off before a way back to 2.9.0.
- **Known limit of the stale-row guard.** When two repositories provide the same capability and the one with the newer
  packet drops it, a correct load can count that capability's row as stale. The feed's sender then stops the load;
  nothing wrong is stored. Today's packets do not contain the case. The repair belongs in CEG's lowering tool.
- While a deployment places its files, 2.9.0 may read the new pack for a moment. It can: it answers without a status.

### Measured: the packet database

The production image and start command ran on one volume: 2.9.0 with 200 stored pairs, then the new files twice, then
2.9.0 again, then the new files again.

- The policies `erasure_select` and `erasure_delete` **are created on an existing volume**, not only on a new one.
- No stored row, column or grant changed in any step. Every stored match was found by its own organization after every
  step, and never by the other one.
- Back on 2.9.0 the two policies and two new functions stay, and `gdpr_erase_subject` has its old form again. 2.9.0 stores
  and reads as before. The policies show nothing unless the erasure functions ask.
- A dump of the changed schema restores into an empty server of the same image, as the backup's restore test does it.

Erasing a person stays off (`GDPR_ERASURE_ENABLED`). Switching it on is not part of this release.

### Measured: traces

Without `OTEL_EXPORTER_OTLP_ENDPOINT` nothing starts: no thread, no tracer, no log line. With it, one background thread
starts and the process needs about 16 MB more. With nobody listening, requests are answered as before and the log says
so once every five minutes. A deployment names a collector, so **after the deployment traces are sent.** They hold
action, packet id and result, never content.

## The trial

`l9 release DRY_RUN=1` runs the repository's own checks and tests in a clean clone and builds twice. It publishes
nothing. Its result belongs to one exact commit, so it stands in the pull request's text and not here. **A later commit
on the pull request needs a new trial.** Other merges into `main` do not void it, but the release run then repeats the
checks on a commit the trial did not see.

## Run sheet

The times are those of the 2.9.0 sheet, measured on earlier releases. In all: about 40 minutes.

### Before step 1

All of it must be true. Nobody starts at night and looks for the rest later.

- The order to release and to deploy to both targets exists and is recorded.
- The trial passed on the pull request's head.
- The candidate answered the three questions of step 4a on a local graph with the contract's own packs. The trial only builds
  and tests; it asks nothing.
- The receipt of `l9-ops` 0.12.0 names the operator's approval, and every reader of `l9-ops` in use knows the new answers.
- The relations already in production were lowered with the older reading. Whether the newer reading fits beside them is
  tested. Measured so far: the load production holds, sent again to 2.10.0, stored every row and created nothing.
- **These people are reachable until step 7a is done:**

| Needed for | Who |
|---|---|
| The all-clear before steps 1 and 5, and any way back | whoever gave the order |
| The PlasticOS question (4a, 7a) | someone whose Gate key may `match` for `plasticos`. The keys for `l9-ops` may not |
| The `l9-ops` question (4a, 7a) | any session with the `l9-ops` session key of that target |
| The load (4a, 7a) | whoever may start the feed's job. It takes the target as an input and sends only when told to |

- **The scheduled feed stays off** until its own change is merged, 2.10.0 runs in production and the known limit of
  the stale-row guard is repaired. So its job
  does not run by itself during the release. Nobody changes its pinned versions until step 7a is done.

### Which commit becomes the release

**The release takes the tip of `main` at the moment it runs, not the merge commit of this pull request.** Other work may
reach `main` at any time, so there are two gaps:

- **Between the trial and the merge.** GitHub merges a branch that lacks the newest `main`, so nothing stops this.
  Look right before step 1; it must print 0. Any other number means that `main` moved: merge it in, run the trial again.

  ```bash
  gh api repos/Quantum-L9/Cognitive.Engine.Graphs/compare/main...<head> --jq .behind_by
  ```

- **Between the merge and the release run,** usually one to two minutes.

What arrives in a gap is released as 2.10.0 without a trial of ours and without a line in the changelog. The run does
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
| 4a | Staging: one question per domain, one load | 3 min |
| 5 | Backup of production | 2 min |
| 6 | Production: image and request | 5 min |
| 7 | Production: deployment and check | 5 min |
| 7a | Production: one question per domain, one load | 3 min |
| 8 | Look again after an hour | 1 min |

**1. Merge.** Mark the pull request ready, then merge its exact head.

```bash
"$GOV_PY" "$GOV/ops/autonomy/stack_safe_merge.py" --repo $REPO --pr <n> --head-sha <head> --run
```

It must print the merge and a line `RELEASE-DISPATCH … result=dispatched run=<url>`. **So this merge starts the
release.** It deploys nothing. A merge made another way starts no release; step 2 then needs its second command.

**2. Release.** Follow the run that step 1 printed. It repeats the checks, then writes the tag `v2.10.0` and the GitHub
Release.

```bash
gh api repos/<owner>/<name>/actions/runs/<id> --jq '.status+" "+(.conclusion // "")'   # completed success
make -C "$GOV" release WS="$WS" DISPATCH=1 WAIT=1   # only when step 1 dispatched nothing
"$GOV_PY" "$GOV/skills/l9-release-publication/scripts/verify_release_tag.py" --remote $REPO --tag v2.10.0 --kind any --peeled-commit <commit of the run's plan> --require-remote   # MATCH
"$GOV_PY" "$GOV/skills/l9-release-publication/scripts/verify_github_release.py" --remote $REPO --tag v2.10.0 --peeled-commit <the same commit>   # RELEASE_VERIFIED
```

Then compare the tag with `<head>`, the head the trial ran on. This covers both gaps:

```bash
git -C "$WS" fetch origin main --tags && git -C "$WS" log --oneline --no-merges <head>..v2.10.0
git -C "$WS" diff --stat <head> v2.10.0   # of these, engine/, chassis/, scripts/, tools/deps/, Dockerfile, uv.lock and .l9/deployment.yaml reach the service
```

The second prints nothing when the release is what the trial tested; the first names what came in, and a squashed merge
also shows itself there. Anything in the second: read it before staging. A change to the served
packs, a setting or a default stops the release here; the tag stays, nothing is deployed, and the repair is 2.10.1.

**3. Staging, image and request.** The tag starts no deployment by itself.

```bash
gh api -X POST repos/$REPO/actions/workflows/l9-release.yml/dispatches -f ref=v2.10.0 -f "inputs[environment]=staging"
```

The run `L9 Release` on `v2.10.0` must end with `success`. That says only that the request was accepted.

**4. Staging, deployment and check.**

```bash
make -C "$GOV" release WS="$WS" DEPLOY_RESULT=v2.10.0 DEPLOY_ENV=staging WAIT=1
```

It must print `DEPLOYED: Quantum-L9/Cognitive.Engine.Graphs v2.10.0 to staging`. The line `version not reported` is
normal for CEG. Anything else: stop, production is untouched.

**4a. Ask staging, before production.** Health is no proof: `/v1/health` and `/v1/ready` answer 200 when a pack is not served,
and a load can answer `success` and refuse every row. Every line must hold before step 5:

| Ask, through Gate | Must show |
|---|---|
| one PlasticOS match. Ask the same one **before step 1** and keep the answer | the same rows in the same order, and `evaluation.served_revision.version` is `1.11.1-reviewed` |
| one `l9-ops` match | rows, each with `fact_status`, and the version is `0.12.0-reviewed` |
| one **plain** load of today's `l9-ops` feed, in the order below | in every batch `synced_count` is the number of rows sent, there is no `rows` list with refused ones, and `stale_count` is 0. If it is not, look first at the known limit of the stale-row guard, above |

**The load, on each target:** backup; dry run (sending off, outcomes off); the load (sending on, outcomes off); the same
load again, which must create 0 unless new packets were published in between. The dry run only reads and lowers: it asks
neither Gate nor CEG. Its rows are kept for one day, so pass on the run ids at once. **In production the load needs the
master's word of its own,** besides the all-clear for the deployment.

**The reconciled load, which ends older relations, is not part of this release.** It is a later step without a simple
way back. From then on, no plain load: CEG accepts one with newer packets and counts facts twice, and refuses one with
older packets only after it has overwritten the nodes (measured).

If nobody can ask PlasticOS, CEG's start log is the substitute: it holds one line `init_schema at boot for domain=…` for each
pack it serves, so there must be one for `plasticos` and one for `l9-ops`. That shows that the pack is served, not what it
answers; say so in the report.

If one does not hold, stop: production is untouched, and staging goes back or gets 2.10.1. `withheld` or `not found` means the
pack is not served; a refusal that names `sync_version` means the feed is not accepted. For both, look first whether the secret
store sets `SYNC_PROVENANCE_PRECEDENCE_ENABLED` or `SYNC_WRITER_SCOPED_LINE_DELETE_ENABLED`. The contract does not state them,
on purpose. A row without `fact_status` means that the settings for `l9-ops` are not on.

**5. Backup of production**, while it still runs 2.9.0. The run and the digest are those of the 2.9.0 deployment.

```bash
cd "$(mktemp -d)"
make -C "$GOV" release WS="$WS" DEPLOY_RESULT=v2.9.0 DEPLOY_ENV=production   # its last line, `run`, ends in the number
RUN=<that number>
ID=$(gh api repos/$DEPLOYER/actions/runs/$RUN/artifacts --jq ".artifacts[]|select(.name==\"validated-deployment-$RUN\")|.id")
gh api repos/$DEPLOYER/actions/artifacts/$ID/zip > plan.zip && PLAN=$(unzip -p plan.zip plan.json | jq -r .plan_digest)
gh api -X POST repos/$DEPLOYER/actions/workflows/backup.yml/dispatches -f ref=main -f "inputs[run]=release" \
  -f "inputs[environment]=production" -f "inputs[deployment-run-id]=$RUN" -f "inputs[expected-plan-digest]=$PLAN"
```

Two runs follow, a short one and the backup itself. Both must end with `success`. The second one also restores the
backup into throwaway servers, both databases. Without that success, stop before step 6. Packets and facts that arrive after
the backup are not in it, so go on to step 6 at once.

**6. Production, image and request.** As step 3, with `inputs[environment]=production`.

**7. Production, deployment and check.** As step 4, with `DEPLOY_ENV=production`. It must print `DEPLOYED: … v2.10.0 to
production`. Nothing else has to be switched or loaded. The container's log must not show `pair not stored`:
then requests are answered, but not stored.

**7a. Ask production** the same three things as in step 4a. Its secrets are its own, so staging's answers say nothing about it.
If one does not hold, take "The way back".

**8. After an hour,** compare the first hour with the hour before. `worse` is a reason to look at the failed requests,
not a reason to go back by itself.

```bash
make -C "$GOV" cc-read VIEW=health METRIC=infra.observability REPOSITORY=$REPO   # field since_deploy
```

### What else runs in that hour

- The merge starts the usual checks on `main` and builds a container image for it. That image is deployed nowhere.
- Scheduled: the deployer's nightly operations at about 07:13Z (1 to 2 minutes) and CEG's deep test run at about 07:20Z
  (11 to 28 minutes). Neither deploys CEG. A deployment that meets the host's lock waits for it.

### The way back

| What is wrong | Way back | Takes |
|---|---|---|
| **PlasticOS:** not served, other rows or order, failed requests | **2.9.0 at once,** below | about 1.5 minutes for each target |
| **Only `l9-ops`:** its status, its rows, its feed | **stay on 2.10.0;** 2.10.1 switches `MATCH_FACT_STATUS_ENABLED` off for `l9-ops` alone | trial 8 minutes, then steps 1 to 7a |
| Both | 2.9.0 at once | |
| CEG does not start | nothing to do: the deployment puts 2.9.0 back by itself. Read its receipt | |

- **With 2.10.1 ended facts stay left out.** The value stands in the deployment contract, so it cannot be changed without a release.
- **Stop the `l9-ops` feed BEFORE any switching off and before 2.9.0.** A load is otherwise stored by half: its nodes are
  written and its relations refused (#991). 2.10.1 is the exception: it keeps withdrawal, exclusion and guard on.
- **With 2.9.0 ended facts of `l9-ops` look current again** until 2.10.x returns. That is the price, and it is accepted for
  PlasticOS. With 2.9.0 today's feed loads
  newly published packets; it is refused where it names a relation that was stored with a version (#991). A feed that
  reports ended facts is refused: do not start it again on 2.9.0.
- Tell the readers of `l9-ops` which version answers.

### The way back to 2.9.0

**First stop the `l9-ops` feed.** A deployment that fails its health check puts 2.9.0 back by itself, and its receipt says whether that worked. Going back
later is a decision of its own and needs its own order. It takes about 1.5 minutes for each target:

```bash
RUN=<the 2.10.0 deployment run of that target, printed by DEPLOY_RESULT>
ID=$(gh api repos/$DEPLOYER/actions/runs/$RUN/artifacts --jq ".artifacts[]|select(.name==\"validated-deployment-$RUN\")|.id")
gh api repos/$DEPLOYER/actions/artifacts/$ID/zip > plan.zip && PLAN=$(unzip -p plan.zip plan.json | jq -r .plan_digest)
gh api -X POST repos/$DEPLOYER/actions/workflows/rollback.yml/dispatches -f ref=main -f "inputs[environment]=<target>" \
  -f "inputs[deployment-run-id]=$RUN" -f "inputs[incident-id]=<a name>" -f "inputs[expected-plan-digest]=$PLAN"
make -C "$GOV" release WS="$WS" DEPLOY_RESULT=v2.9.0 DEPLOY_ENV=<target>
```

- It leads to the version that ran before, and to no other. That is 2.9.0 as long as 2.10.0 was deployed once.
- It does not restore a database. What 2.10.0 stored stays: packets in PostgreSQL; outcomes, weight proposals and scenarios
  in the graph. 2.9.0 reads them as before; the weights stored with an outcome and the two new policies do not disturb it (measured).
  Outcomes and weights of `l9-ops` stay stored and unused. The pack goes back to 0.8.0 with the release.
- The tag `v2.10.0` stays. A tag is never moved or deleted.

## Acceptance criteria

| # | Criterion | Where |
|---|---|---|
| 1 | The version is 2.10.0 in every file the repository ties to it | `test_repository_spec_dependencies.py`, `uv lock --check` |
| 2 | The changelog has a dated section, true of every change since 2.9.0 that someone who runs or calls CEG notices | `CHANGELOG.md` |
| 3 | The trial passed on the pull request's exact head, and published nothing | the pull request's text |
| 4 | Every difference in the deployment contract is named above | `git diff v2.9.0 -- .l9/deployment.yaml` shows the five settings, the `l9-ops` pack, and the PacketStore's folder, schema file and digest; `test_deployment_staging.py` holds the settings and the pack |
| 5 | The run sheet has each command, its expected output, its time and the way back | above |
