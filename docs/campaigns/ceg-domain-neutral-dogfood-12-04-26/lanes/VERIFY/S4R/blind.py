"""
--- L9_META ---
l9_schema: 1
origin: engine-specific
engine: graph
layer: [docs]
tags: [campaign, ceg-domain-neutral-dogfood, verify, s4r, evidence]
owner: engine-team
status: active
--- /L9_META ---

S4-R blind scoring (S4R-PREREG §3). S4/blind.py is loaded unchanged (S4 evidence is never edited).
The seed, the directory, and `relabel` and `unblind` are overridden on the loaded module.

Audit B1 (#689): the S4 relabel wrote the sealed map into the same file as the blind answers, so
the scorer could read arm identity. Here the two files are separate:
- `relabel` writes `blind.jsonl` (the seed, the sha256 of the map, and the opaque answers) and
  `sealed_map.jsonl` (the map only, no answers).
- Before scoring, only `blind.jsonl` is committed. `sealed_map.jsonl` stays uncommitted and unread
  until the scores are committed, then it is committed and checked against the digest.
- `unblind` refuses a map whose digest differs from the one committed in `blind.jsonl`.
"""

import hashlib
import importlib.util
import json
import random
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
SEED = "ceg-dn-dogfood-s4r-v1-blind"  # S4R-PREREG §3, fixed before any run

_spec = importlib.util.spec_from_file_location("s4_blind", HERE.parent / "S4" / "blind.py")
if _spec is None or _spec.loader is None:
    raise ImportError("S4/blind.py not found")
s4 = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(s4)
s4.HERE, s4.SEED = HERE, SEED

# CTO note #689: response fields only the CEG-bearing arms see (R1, R3, R4 and the AG-04R flags).
# A field name in an answer would reveal the arm, so it is masked before relabelling, as the S4
# citation tags are. The bare English word "evaluation" is not masked, because answers without
# CEG use it too (the key's Q3 does). Only its code forms are masked: `evaluation`,
# evaluation.<field> and evaluation_id.
# Audit B2 (#689): each name also masks its _suffix variants (evidence_refs_dropped,
# blocking_nodes_truncated). The GAP-4 coordinates served_revision and spec_digest are masked in
# every form. Masking applies to every arm alike, and Q10 is outside the primary verdict.
# Audit B3 (#695, at GO): the S2R Intervention properties reach_modelled, reach_modelled_ref,
# reach_evidence_ref and record_evidence_ref (#688, #692) show in every row's `candidate` map and
# exist at none of the S4 read SHAs, so they are arm tags too. Added after round 1 started and before
# any relabel or score.
CEG_FIELDS = re.compile(
    r"`?\b(?:blocking_nodes|evaluation_id|evidence_refs|known_weight_fraction|abstained|served_revision|spec_digest"
    r"|reach_modelled|reach_evidence_ref|record_evidence_ref)\w*\b`?"
    r"|`evaluation(?:\.\w+)*`|\bevaluation\.\w+(?:\.\w+)*"
)

# Values only the repaired CEG responses carry (fixed at GO, before any run): the tenant l9-org-r,
# the S2R `curated:` evidence refs, `e_<hex>` evaluation ids, and the S2R spec digest. None of
# them exists at the S4 read SHAs, so no other arm can produce one.
CEG_VALUES = re.compile(r"\bl9-org-r\b|\bcurated:[^\s,;)\]`]+|\be_[0-9a-f]{16,}\b|\b(?:sha256:)?ac03b89b[0-9a-f]*")

# Audit B4 (#695 at 0b32b9b): further keys and values of the real S2R match responses that exist at
# none of the five S4 read SHAs, in neither the question sheet nor the key. They survived the masks
# above, so only a CEG-bearing arm could name them. The verifier confirmed each against the key, the
# question sheet and the five checkouts before adding it. Added during the runs, before any relabel
# or score. Longest first, so a record_ref path is masked whole.
# The two capability ids come from inside the masked curated:BLOCKS refs, which arms quote in part.
# The verifier's sweep of the relabelled answers found them (S2R-only, absent from the key and the
# five checkouts); they were added before blind.jsonl was committed, with scoring.readiness (a pack
# spec path), the RESOLVES and ADVANCES edge types and case-insensitive matching.
_S2R_ONLY_TOKENS = (
    "docs/campaigns/ceg-domain-neutral-dogfood-12-04-26/lanes/S1/EVIDENCE.md#modelling-lane-local-decisions",
    "docs/campaigns/ceg-domain-neutral-dogfood-12-04-26/FIRST-PROOF.md#2-candidates",
    "ceg:relationship-evidence-withdrawal",
    "ceg:contextual-views",
    "relationship-evidence-withdrawal",
    "contextual-views",
    "required_decisions_decided",
    "REQUIRES_DECISION",
    "downstream_reach",
    "effort_efficiency",
    "intervention_kind",
    "intervention_id",
    "no_intervention",
    "objective_id",
    "source_class",
    "scoring.readiness",
    "OBJ-1",
)
# Case-insensitive: an arm writes "Downstream_reach" at the start of a bullet.
CEG_TOKENS = re.compile("|".join(rf"`?{re.escape(t)}`?" for t in _S2R_ONLY_TOKENS), re.IGNORECASE)
# The S2R relationship types RESOLVES and ADVANCES exist at none of the S4 read SHAs. Upper case only,
# so the English verbs "resolves" and "advances", which any arm may use, are kept.
CEG_EDGE_TYPES = re.compile(r"`?\b(?:RESOLVES|ADVANCES)\b`?")


def mask(answer: str) -> str:
    """S4 citation tags, then CEG-only tokens, field names and values, then the SOURCES section, all removed."""
    text = s4.ARM_TAG.sub("[…]", answer.partition("\nSOURCES")[0])
    return CEG_VALUES.sub("[…]", CEG_FIELDS.sub("[…]", CEG_EDGE_TYPES.sub("[…]", CEG_TOKENS.sub("[…]", text))))


def relabel() -> None:
    runs = s4.rows(s4.HERE / "runs.jsonl")
    order = list(range(len(runs)))
    random.Random(int(hashlib.sha256(s4.SEED.encode()).hexdigest(), 16)).shuffle(order)
    head = (s4.HERE / "runs.jsonl").read_text(encoding="utf-8").splitlines()[0]
    sealed = {f"B{n + 1:02d}": runs[i]["run"] for n, i in enumerate(order)}
    map_text = "\n".join([head, json.dumps({"sealed_map": sealed}, sort_keys=True)]) + "\n"
    digest = "sha256:" + hashlib.sha256(map_text.encode()).hexdigest()
    lines = [head, json.dumps({"seed": s4.SEED}), json.dumps({"sealed_map_sha256": digest})]
    for n, i in enumerate(order):
        text = mask(runs[i]["answer"])
        lines.append(json.dumps({"blind_id": f"B{n + 1:02d}", "answer": text}, ensure_ascii=False))
    (s4.HERE / "blind.jsonl").write_text("\n".join(lines) + "\n", encoding="utf-8")
    (s4.HERE / "sealed_map.jsonl").write_text(map_text, encoding="utf-8")


def unblind() -> None:
    map_text = (s4.HERE / "sealed_map.jsonl").read_text(encoding="utf-8")
    committed = next(r["sealed_map_sha256"] for r in s4.rows(s4.HERE / "blind.jsonl") if "sealed_map_sha256" in r)
    if "sha256:" + hashlib.sha256(map_text.encode()).hexdigest() != committed:
        msg = "sealed_map.jsonl does not match the digest committed in blind.jsonl"
        raise ValueError(msg)
    sealed = json.loads(map_text.splitlines()[1])["sealed_map"]
    for r in (r for r in s4.rows(s4.HERE / "scores.jsonl") if "run" in r):
        sys.stdout.write(json.dumps({**r, "blind_id": r["run"], "run": sealed[r["run"]]}, sort_keys=True) + "\n")


def show(blind_id: str | None = None) -> None:
    """The scorer's only reader: blind ids, or one blind answer, from blind.jsonl alone.

    It never opens runs.jsonl or sealed_map.jsonl. The seed is public and the shuffle is
    deterministic, so reading runs.jsonl would undo the blinding (audit note, #689).
    """
    answers = {r["blind_id"]: r["answer"] for r in s4.rows(s4.HERE / "blind.jsonl") if "blind_id" in r}
    sys.stdout.write((answers[blind_id] if blind_id else "\n".join(sorted(answers))) + "\n")


s4.relabel, s4.unblind = relabel, unblind

if __name__ == "__main__":
    if sys.argv[1] == "show":
        show(sys.argv[2] if len(sys.argv) > 2 else None)
    else:
        {"relabel": s4.relabel, "unblind": s4.unblind}[sys.argv[1]]()
