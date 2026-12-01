<!-- L9_META
l9_schema: 1
origin: engine-specific
engine: graph
layer: [docs]
tags: [campaign, last-mile, design-note, gate-config]
owner: engine-team
status: active
/L9_META -->

# Proposal (held): L-GATE-CFG

**Facts (main 7c4ce3c):** response signing via SDK env; docker-compose.prod.yml:45-47 and docker-compose.yml:56-58 use hmac-sha256 with key id graph-engine-v1; .l9/deployment.yaml takes L9_SIGNING_* from Infisical (UNKNOWN); GATE_REGISTRATION_ENABLED "false" in .l9/deployment.yaml:58, "true" in docker-compose.prod.yml:37, docker-compose.yml:40, .env.template:65; engine gate_reregistration_enabled default True (engine/config/settings.py:293, engine/boot.py:104).

**Proposal:** docker-compose.prod.yml GATE_REGISTRATION_ENABLED "false", L9_SIGNING_ALGORITHM ed25519, signing key id from env with no default; .env.template/docs aligned; reregistration off in staging/prod.

**Inputs:** Gate's key id for node graph; operator provisions the ed25519 key in Infisical.

**Held:** protected deploy files need explicit operator approval.
