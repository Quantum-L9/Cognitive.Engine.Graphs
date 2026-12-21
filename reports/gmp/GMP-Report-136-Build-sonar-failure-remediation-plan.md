# GMP-136

**Task:** Build sonar failure remediation plan
**Tier:** RUNTIME

## TODOs

- T0:  REPLACE Create branch fix/sonar-failure-remediation from fetched origin/main because the open pull-request board has no unique chain tip. Leave dirty AGENTS.md, CLAUDE.md, and the root work-queue markdown unstaged.
- T1:  REPLACE Change make test-deep coverage from --cov=engine to --cov=engine --cov=tools so coverage.xml matches pyproject.toml source and main Sonar imports tools coverage. Then measure combined unit coverage; if it is under 80 percent, add targeted tools tests before claiming the quality gate is repaired.
- T2:  REPLACE Re-raise asyncio.CancelledError after cleanup in engine/boot.py shutdown and flush-loop flag-off paths, then update tests/unit/test_boot_cancellation.py and docs/FEATURE_GATES.md.
- T3:  REPLACE Remediate 20 shell:S5332 findings in tools/infra/precommit_smoke.sh and tools/infra/test_everything.sh for loopback and docker-internal HTTP health checks.
- T4:  REPLACE Seed the numpy Generator in engine/kge/compound_e3d.py and repair remaining reliability findings in tools/cypher_lint.py, chassis/chassis_app.py, and .github/scripts/setup-repo-vars.sh.
- T5:  REPLACE Split python:S5778 exception tests so each assertion has one throwing invocation across the 52 named test files.
- T6:  REPLACE Extract helpers until python:S3776 cognitive complexity is at most 15 in the 67 named source files, preserving public behavior.
- T7:  REPLACE Repair the remaining open maintainability findings, including duplicated literals, unused parameters, regex complexity, and suppression-comment syntax, in the named files.
- T8:  REPLACE Run local coverage, make test, make check, and .pre-commit-config.yaml, then publish and read the SonarCloud pull-request quality gate.
