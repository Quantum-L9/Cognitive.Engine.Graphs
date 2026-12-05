"""
--- L9_META ---
l9_schema: 1
origin: engine-specific
engine: graph
layer: [tests]
tags: [tests, contracts, domain-spec, schema-version]
owner: engine-team
status: active
--- /L9_META ---

The DomainSpec schema version is enforced, not reviewed (#400 WS-B, B2).

``DOMAIN_SPEC_SCHEMA_LEDGER`` maps each published version to the digest of the
contract it published. These tests fail when ``engine/config/schema.py`` changes
the contract while ``DOMAIN_SPEC_SCHEMA_VERSION`` stays where it was, and when
the version and the ledger disagree with each other.
"""

from __future__ import annotations

import copy
from typing import Any

import pytest

from engine.config.domain_spec_schema_version import DOMAIN_SPEC_SCHEMA_LEDGER, DOMAIN_SPEC_SCHEMA_VERSION
from tools import export_domain_spec_schema as exporter

pytestmark = pytest.mark.unit


def _changed_contract() -> dict[str, Any]:
    """The current contract with one new optional top-level field, as a schema.py edit would produce."""
    body = copy.deepcopy(exporter.contract_body())
    body["properties"]["ledger_probe"] = {"title": "Ledger Probe", "type": "string"}
    return body


def test_current_version_pins_the_current_contract() -> None:
    assert exporter.version_defects() == []
    assert DOMAIN_SPEC_SCHEMA_LEDGER[DOMAIN_SPEC_SCHEMA_VERSION] == exporter.contract_digest()


def test_ledger_ends_at_the_declared_version() -> None:
    assert list(DOMAIN_SPEC_SCHEMA_LEDGER)[-1] == DOMAIN_SPEC_SCHEMA_VERSION


def test_digest_is_key_order_independent_and_sensitive_to_content() -> None:
    body = exporter.contract_body()
    reordered = dict(reversed(list(body.items())))
    assert exporter.contract_digest(reordered) == exporter.contract_digest(body)
    assert exporter.contract_digest(_changed_contract()) != exporter.contract_digest(body)


def test_field_change_without_a_bump_is_refused() -> None:
    defects = exporter.version_defects(exporter.contract_digest(_changed_contract()))
    assert len(defects) == 1
    assert f"changed under version {DOMAIN_SPEC_SCHEMA_VERSION}" in defects[0]
    assert "Bump DOMAIN_SPEC_SCHEMA_VERSION" in defects[0]


def test_field_change_with_a_bump_and_a_ledger_entry_is_admitted() -> None:
    digest = exporter.contract_digest(_changed_contract())
    ledger = {**DOMAIN_SPEC_SCHEMA_LEDGER, "99.0.0": digest}
    assert exporter.version_defects(digest, version="99.0.0", ledger=ledger) == []


def test_bump_without_a_ledger_entry_is_refused() -> None:
    defects = exporter.version_defects(version="99.0.0")
    assert defects == [
        f"DOMAIN_SPEC_SCHEMA_VERSION 99.0.0 is not the ledger's last entry (['{DOMAIN_SPEC_SCHEMA_VERSION}'])"
    ]


@pytest.mark.parametrize(
    ("ledger", "fragment"),
    [
        ({"2.0.0": "sha256:a", "1.0.0": "sha256:b"}, "do not strictly ascend"),
        ({"1.0.0": "sha256:a", "1.0.0-x": "sha256:b"}, "is not MAJOR.MINOR.PATCH"),
        ({}, "is not the ledger's last entry"),
    ],
)
def test_malformed_ledger_is_refused(ledger: dict[str, str], fragment: str) -> None:
    version = list(ledger)[-1] if ledger else "1.0.0"
    defects = exporter.version_defects("sha256:a", version=version, ledger=ledger)
    assert any(fragment in defect for defect in defects), defects


def test_check_fails_when_the_contract_moves_under_the_same_version(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    moved = exporter.contract_digest(_changed_contract())
    monkeypatch.setattr(exporter, "contract_digest", lambda body=None: moved)
    assert exporter.main(["--check"]) == 1
    assert "VERSION: DOMAIN_SPEC_SCHEMA_VERSION does not match the DomainSpec contract" in capsys.readouterr().err
