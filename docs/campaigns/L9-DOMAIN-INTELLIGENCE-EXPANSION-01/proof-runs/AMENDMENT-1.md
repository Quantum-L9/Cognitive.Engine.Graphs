<!-- L9_META
l9_schema: 1
origin: engine-specific
engine: graph
layer: [docs]
tags: [campaign, l9-domain-intelligence-expansion-01, proof, amendment]
owner: engine-team
status: active
/L9_META -->

# Amendment 1 to the pre-registration: where the 20 packets come from

Campaign: L9-DOMAIN-INTELLIGENCE-EXPANSION-01. Lane: DIX-PKT. It amends [PREREG](../proof/PREREG.md), written 2027-01-01.

**Status: PROPOSED. A new freeze is needed.** PREREG sends any change back to its step 1. The new freeze covers the nine files of `proof/`, which stay byte for byte, and this file. The admission and the word to run follow after it, as PREREG says.

**What "since the freeze" means.** Build cost, and the changes that `key_check.py --diff` reads, count from the first freeze, `cd8a34e7f477720346e8c20c94e81c3726a28950`, and not from the new one.

**No arm has run, and no result of any arm exists or was seen when this was chosen.** Hypothesis, questions, key, prompts, scoring and decision rule do not change.

## What changes

PREREG lets arm B search "the published packets" and builds C's graph from the same ones. Entry condition 2 wants packets for exactly the 20 commits. Six of the 20 have none at their commit.

**Now: all 20 packets are compiled locally, at the commits of [CORPUS](../proof/CORPUS.jsonl), with one pair of tools.** B and C use these and no others, digest for digest. Where PREREG says "published packets", read "packets compiled with the pinned tools of the current publication pipeline". The frozen prompt of arm B stays as it is. By the auditor's reading it goes on calling the descriptions "published"; that word is no longer exact for most of the 20.

| Tool | Commit | State |
|---|---|---|
| `l9-meta-injector`, makes the model packet | `ae8682b1c7adfad4a04908474fd6642a1d38be99` | calls itself 4.10.0 |
| `l9-constellation-topology`, makes the Topology packet | `caeaeb129d044735dd4e30e512abd15e90ab9025` | **not released**; the newest release is v5.1.0 |

Nothing is published for this trial.

## Why not the 14 published ones and six local ones

**They were not made by one tool.** All 14 name producer version 4.10.0. That label covers at least five different source trees, from 22 to 31 December 2026. A newer tree reads more text from the same files, so arm B would search richer text for some repositories than for others, depending only on when each was last published. In `l9-harness` the published packet has 1,884 statements and the local one 3,199.

**The control.** Every repository was compiled twice in clean folders, and both builds are equal, for all 20.

- Where the published packet was made by the same source tree, the local one is equal to it: `l9-ci-core` and `l9-ci-debt-resolver`.
- Where it was made by an older tree, the local one differs. Compiled with the tree that made them, `9446c18e` for `l9-harness` and `7745d6bd` for `l9-conformance` and `LLM-Router`, the packets are equal to the published ones. In these three the older tool explains the whole difference. The other nine were not rebuilt that way.
- With Topology v5.1.0, `l9-ci-debt-resolver` gives another packet: version 1.2.0 instead of 1.3.0, the same edges, 11 more diagnostics and 11 more unknowns, and some statements that differ.

## The packets

Digests are the `semantic_hash` of each packet, sha256. "Published" is the Topology packet last published for the same commit. There can be earlier ones: the auditor found three different packets of `l9-harness` for its commit.

| Repository | Published | Local Topology packet | Local model packet |
|---|---|---|---|
| `Cognitive.Engine.Graphs` | not published at the pin | `211add31d78fe5b2c9865c5ebe19224179a74676a61e6b5c4dfd09f5a10b505e` | `c4316b8fdc82a17714827525f5666bc0d6a1c6f67232c5ba9f64034b9be1b4b6` |
| `Cursor-Governance` | not published at the pin | `645cada2992614ba63afbf1928de7027edc3cd63396bd53425f5f00636d6a4c4` | `8933bd8054bf62eb212090f49924977113c1f319937ff28424887a37488994f0` |
| `Enrichment.Inference.Engine` | not published at the pin | `d80b4845d8d514abfbf0da80103ee7465e4efd93373f4307887ad4ca8beafe88` | `cfae7baa0fa52d6368f0b93adc78f0b85e2f78ed2f2201c0289681e5f0880566` |
| `Gate_SDK` | `98fadbe65220ea8f17ce680ad16dc25cd481603817234ab36218a4475ba686d8` | `446061e38b5d72f898aab3c6796b94e8fe4c6ba0af742933aca8dfe9defb817d` | `2804e9cf1eb04eea380c28cca94d60522d6293bde519f5905883d366538a4da9` |
| `LLM-Router` | `21c7d7280399a964a7da2d6f59a5c9352e7bec4eca2bcbd77898fcf31d35c4f3` | `3a5471216f718976c4aeef6e6a90625acd92d5f50debcd3fadd98931e8b6ab7d` | `110afca2abea7c65964af6364d6aa7d867b3ff4bbf04aca5c391fc4872c099fe` |
| `SEO-Bot` | `304b056e4cb82f199bba6fe622867bc568bd0451da758873cde6775474676823` | `771dbb66ecd610985c1e331e6c531c0a959bb6a295ec6cd87f44f60344714e34` | `b632c41f1d3854ca973200f1417a50657fdb42ffc0942c9878e2aa7d7060e841` |
| `Website-Bot` | `77794aa02eb29f5290ee447add4c5e69b19f25234077ebc6af00f0e187975ec1` | `c7abf288e3fffe49af8330637dc761b7e7c5f7454c74618b59d3ba8120723d2b` | `7b6c5f7064924eb272d1baf6712ad1896bbdda28a9840218fd31ee67ff818e8d` |
| `l9-semantic-compiler-engine` | not published at the pin | `6fad422b2b4a67e5be9452d94556b1550f2cfb803f7c4c88adbab5c8020558a6` | `d435976a0555be716d4cfe8402065db273c00b873fa7c52355b46c25c3369ccc` |
| `l9-assurance` | `8faeb9d67c47bccd7b73d05a70ebe00407d7dc1db9435faddea663f549df8cfc` | `17240a43c1cf9edfd4ee11482f973a83d8d15953235f7afea82d303d43ad5fa6` | `25d876a85154cd085222bfd69039bfbf4483cc2aa8dfa373168dd90bf7111cb1` |
| `l9-ci-core` | `b48b18fa6f7e4fcd0000490bc64b03de8c8b42ab7271cafb7dddcd3356d0ac69` | `b48b18fa6f7e4fcd0000490bc64b03de8c8b42ab7271cafb7dddcd3356d0ac69` | `3154658f3684894af2f3d056208509a598f88b3d3a26f2a006975de7ac468b0a` |
| `l9-ci-debt-intelligence` | `fee298671fc1913732af77a6c32474fbe61305a0f889f22dc0214d856c37502d` | `c559356442a28a5c818f7a3a493ff9476a31ebdf23beeb498c367e808581461f` | `3ee525d902f7202bd730d3cd91a64a2f2320248b50103a210dd4eba647828b23` |
| `l9-ci-debt-lsp` | `b6bdb807cf5d0fe89dd2afc0c615c5b712900d45686529d5c24fc6ed86c87f07` | `f3011483b2a8d41ce37477b833ae9f4368b269627e5af520fbd179248c56591e` | `fc86788f4e3c710a5a6f3ceec1d55013a6d07f17652873a9bf0d14880f28e775` |
| `l9-ci-debt-resolver` | `35e958b3f3137a0674afa6beb4c9aa64aed20c9c2bf58e8c415dc843eca22d38` | `35e958b3f3137a0674afa6beb4c9aa64aed20c9c2bf58e8c415dc843eca22d38` | `6890e617ba2537317d324c055d8aefbf6a0c53e9008bac63dfd44ca47d23bd4c` |
| `l9-ci-sdk` | `18cda0e06408d60ed666f4659a2bb85b340c5cc42f5068aa1d63e7fc2cc30d6d` | `8be5068e45fb53892deab154927c0acb63f7361c4c7d082b5450dd1b5dc55977` | `2318f9b77d1e8fd41bf7dbf133b457d632d79464a5e5e34b911d10b66cca81bb` |
| `l9-conformance` | `61378ab5d8a3eb6406a17b48d79d3ab0540ab97bd2a76feb4babc68349fcc468` | `fede1ca38250f5fac34f73e899e0c4697183aace6183ef7282526b00fddcefff` | `8329f66f86a8df32c15680ad9e3d1db906b158e86190093a903944d29f40b0ac` |
| `l9-harness` | `d3d9773092b8f8d13176026c862c23fe32f9cceb6e57355f8cef1444b0b250fb` | `7479cdf260328b6b4dbc392a534d93c90cf365fb22507d17373787cd40a13704` | `422b7c2a0055a9a3a91edc35e5e6f9ddd3dc4f944ac620b28ab3eb761eec7186` |
| `l9-observability-core` | `c0a14a1216cbb314e5183bd354d0ec8b1d5997dafdc5fe0adf7350711c6be87f` | `ca0c6b6e44297c1bd2caf602656c684cebb6d7bab0d56026d3f64ade5eac5b8c` | `8263c1bdedc01f0c3f3dfd21f8bb6b8d6d9bfdd9579a552eea762a4b20c8e79f` |
| `l9-pr-repair` | `621e28d435620bac00d98c488fb0cc6d0cddeeabb5b59034c9474179239da4d4` | `1693d2f7534f0ef917db8346a45210560aed862df6678d6d001d91454f42bc68` | `0be1399620d71ae593218e3b0edc1205535e70f5b93c18e375047c43d8c927b4` |
| `l9-dependency-template` | not published at the pin | `3033a41996186f1a1ef50575b3e08e8c18fd949f65e723ef6931a841c9c83aa5` | `9043d820147b3765967e29cb45bfe48531350a0f9925b749e45c2ec084dd2e9e` |
| `l9-node-template` | not published at the pin | `8ae2f42528c27353bd8931044430cd7580a6415cf941927bf3ee467ca3bdc949` | `f9dba296dad42afbc4af414b877c48802e12ea8c75cb7f484bc1e6a14337406b` |

Statements are `semantic_claims`, edges are `edge_records`, both of the Topology packet.

| Repository | Statements published | local | Edges published | local | |
|---|---|---|---|---|---|
| `Cognitive.Engine.Graphs` |  | 45265 |  | 3591 |  |
| `Cursor-Governance` |  | 109390 |  | 14901 |  |
| `Enrichment.Inference.Engine` |  | 23805 |  | 3027 |  |
| `Gate_SDK` | 3975 | 3975 | 543 | 543 | counts and edges equal, digest differs |
| `LLM-Router` | 830 | 830 | 632 | 632 | counts and edges equal, digest differs |
| `SEO-Bot` | 5212 | 5212 | 3279 | 3279 | counts and edges equal, digest differs |
| `Website-Bot` | 15871 | 15871 | 8960 | 8960 | counts and edges equal, digest differs |
| `l9-semantic-compiler-engine` |  | 16934 |  | 4135 |  |
| `l9-assurance` | 1460 | 3221 | 661 | 661 | statements differ |
| `l9-ci-core` | 24470 | 24470 | 1810 | 1810 | packets are equal |
| `l9-ci-debt-intelligence` | 7106 | 7106 | 982 | 982 | counts and edges equal, digest differs |
| `l9-ci-debt-lsp` | 3070 | 4613 | 807 | 807 | statements differ |
| `l9-ci-debt-resolver` | 6819 | 6819 | 1052 | 1052 | packets are equal |
| `l9-ci-sdk` | 5202 | 5784 | 1213 | 1213 | statements differ |
| `l9-conformance` | 3194 | 3203 | 566 | 572 | **edges differ** |
| `l9-harness` | 1884 | 3199 | 885 | 885 | statements differ |
| `l9-observability-core` | 2118 | 2118 | 478 | 478 | counts and edges equal, digest differs |
| `l9-pr-repair` | 3237 | 3237 | 543 | 543 | counts and edges equal, digest differs |
| `l9-dependency-template` |  | 935 |  | 226 |  |
| `l9-node-template` |  | 792 |  | 242 |  |

**Statements differ in 5 of the 14**, always with more in the local packet.

**Edges differ in one: `l9-conformance`.** The local packet has six more `DEPENDS_ON` edges, all from one of its files, to the packages `constellation-node-sdk`, `fastapi`, `pydantic`, `pytest`, `pyyaml` and `rfc8785`. Two `CONTAINS` edges carry other attributes. This can add a dependency to arm C's graph that the published packet would not have given. In the other 13 the edges are identical.

## How they are made

Node v22.24.0, Python 3.12, uv 0.13.8. `META` and `TOPO` are checkouts at the commits above. For each repository `NAME` at its commit `SHA`, in an empty folder `W`:

```bash
(cd META && npm ci --ignore-scripts)
(cd TOPO && uv sync --frozen --no-build --extra dev --no-install-project)

git init --quiet W/NAME
git -C W/NAME remote add origin https://github.com/Quantum-L9/NAME
git -C W/NAME fetch --quiet --no-tags --depth=1 origin SHA
git -C W/NAME checkout --quiet --detach SHA
(cd W && node META/scripts/tracked-metadata-cli.js tracked-coverage NAME --repository Quantum-L9/NAME --revision SHA --out W/tracked-coverage.json)
(cd META && node scripts/repository-model-cli.js W/NAME --name Quantum-L9/NAME --revision git:SHA --tracked-coverage-receipt W/tracked-coverage.json --out W/model)
# "topology" runs main() of l9_constellation_topology.cli from TOPO/src, as the publication workflow does
(cd TOPO && topology compile-packet --repo-root . --input-bundle W/model --expect W/model=Quantum-L9/NAME@SHA --require-pinned-producer --subject Quantum-L9/NAME --out W/topology)
```

The packets are not stored anywhere, and their content is not in this repository. Whoever prepares the arms runs these commands and goes on only if all 40 local digests above come out.

**What a Topology packet holds:** `manifest.json`, `packet.json`, `receipts/validation-receipt.json`, and in `payload/` one JSON file for each kind of record, among them `semantic-claims`, `edge-records`, `evidence`, `repository-records`, `artifact-records`, `capability-records` and `unknowns`. The form in which arm B searches them is taken from the frozen prompt by the harness builder.

## Cost of this step

PREREG section 5 charges every step that makes something an arm uses. This one is charged to B and C. The line for `BUILD.jsonl`:

```json
{"step": "compile the 20 packets and check them against the published ones", "arms": ["B", "C"], "tokens": 8074330, "tool_calls": 51, "wall_seconds": 991, "machine_seconds": 1446}
```

**PREREG leaves a gap.** It defines the tokens of a run, and does not say how the tokens of a build step are counted. Three readings are possible. They rest on 31 requests between 00:08:01 and 00:24:33 UTC, each message counted once; the numbers of each request are in [USAGE-DIX-PKT.jsonl](USAGE-DIX-PKT.jsonl), with the two earlier requests used below, which are not counted.

| Reading | Tokens | For each question, 1/300 |
|---|---|---|
| (a) PREREG's definition for a run: input and output of the last request, less the input of the first | 109,305 | 364 |
| (b) plain sum over all requests, cached input included | 19,535,464 | 65,118 |
| **(c) like (b), without content that belongs to other work. This one decides** | **8,074,330** | **26,914** |

**What (c) leaves out.** The session had done two other pieces of work before, pull requests 960 and 965, and every later request carried their content again. It is taken out as 369,714 tokens for each of the 31 requests:

- 551,869: the input of the last request before the order for this step reached the session, at 00:02:27 UTC.
- less 182,155: the input of the session's very first request, at 22:40:30 UTC on 31 December. That is the fixed start: system prompt, tool descriptions and standing rules. It belongs to no other work and stays counted in every request.

Input never fell from one request to the next in the whole session, so nothing of the earlier content had been dropped. What could not be separated cleanly is counted: the first request also held the brief of the other work, and the requests of this step also answered a few messages about it. So is everything that came after the order, although the step started five and a half minutes later.

**Why (c).** Of two defensible readings, the one that does not favour the hypothesis decides. (b) is not defensible, because it charges the graph with other work. Under (b) no advantage could have been shown. (a) would favour B and C, and is reported only.

**What (c) means for the claim.** It adds 26,914 tokens to every question of B and C. For C to use at most 0.70 times the tokens of A, A must then use more than 38,449 a question, before C has done anything. By quality, C may use 1.05 times the tokens of A. If C's runs use as many as A's, A must use at least 538,280 a question. Both may be out of reach before the start. C against B is not affected, since both carry the same charge.

**The rule holds for every later build step**: the plain sum over all requests, without content that belongs to other work. Each later step runs in a session of its own, so that nothing has to be taken out.

The rule was proposed by the CTO of this lane and decided by the master CTO on 2027-01-01, before any arm had run.

The step includes finding out which tools to use and the whole control. Machine time covers the builds only, those of the control included. Running the commands again without an agent does not remove this line.

## Who may do what

PREREG forbids the builder of the graph to open `proof/`. The builder of these packets opened `PREREG.md` and `CORPUS.jsonl`, by order of the CTO, and did not open `KEY.jsonl`, `QUESTIONS.jsonl` or `PROMPTS.jsonl`. One `git diff --quiet` over the whole folder, to see that it is unchanged, compared their bytes and printed nothing. PREREG describes the questions in one line each. Therefore the builder of these packets:

- used both tools unchanged, and changed no tool, pack or packet;
- does not build the graph, the lowering, the load or the two wrappers of this trial.

Someone who has not opened `proof/` builds those, and says so in writing, as PREREG asks.
