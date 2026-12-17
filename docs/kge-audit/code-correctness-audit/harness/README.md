<!-- L9_META
l9_schema: 1
origin: engine-specific
engine: graph
layer: [docs]
tags: [kge, audit, code-correctness]
owner: engine-team
status: active
/L9_META -->

Hand transcription of engine/kge at c2093da0a343548392223c1b9c50a06bada85c41 (statements preserved, docstrings/comments dropped) plus stubs for engine.config.settings, engine.config.schema and engine.scoring.pareto. NOT repository code. Used only to execute the witnesses offline.

Run: `cd harness && cp -r ../witnesses . && python -m pytest witnesses -q` (Python 3.12, numpy, scipy, pytest). Expected: 28 failed, 16 passed.
