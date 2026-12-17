<!-- L9_META
l9_schema: 1
origin: engine-specific
engine: graph
layer: [docs]
tags: [kge, audit, qualification-readiness]
owner: engine-team
status: active
/L9_META -->

# acceptance_witnesses

Run from a CEG checkout (read-only; nothing is written to it):

    PYTHONHASHSEED=0 PYTHONPATH=<scratch>/_deps CEG_ROOT=<checkout> \
      <checkout>/.venv/bin/python -m pytest -p no:cacheprovider -q --rootdir=. .
    PYTHONHASHSEED=0 PYTHONPATH=<scratch>/_deps <checkout>/.venv/bin/python run_qualification.py --out receipts/e1_full.json --seeds 1 2 3 --epochs 40
    PYTHONHASHSEED=0 PYTHONPATH=<scratch>/_deps <checkout>/.venv/bin/python run_icp.py --out receipts/e3_icp.json

`_deps` = scipy 1.16.3, pytest 9.1.1, hypothesis, pyyaml (scratch install; CEG's .venv has numpy 2.5.5 but no scipy/pytest).

| File | Role |
|---|---|
| qual_lib.py | splits, leakage, candidate policies, realistic ranks, MRR/Hits, Brier/log loss/ECE, Platt reference, bootstrap, baselines, receipts |
| kge_adapter.py | in-process scratch unpark (restored), seeded rng, TransE via scoring_mode='tail', digests, diagnostics |
| run_qualification.py | E1/E2/E4/E9 dry run |
| run_icp.py | E3 ICP dry run |
| test_harness_witnesses.py | harness correctness (must pass) |
| test_repair_dependency_witnesses.py | parking controls (must pass) + 13 strict-xfail repair witnesses |
| receipts/ | e1_full, e1_replay_h0/h7, e3_icp receipts and logs |

Baseline on CEG d453bad4: 15 passed, 13 xfailed; each xfail fails for its named reason under --runxfail.
