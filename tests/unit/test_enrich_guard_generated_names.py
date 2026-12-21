"""
--- L9_META ---
l9_schema: 1
origin: engine-specific
engine: graph
layer: [test]
tags: [test, enrich, two-writer, extension-capture]
owner: engine-team
status: active
--- /L9_META ---

l-enrich-guard (finding F-A): the dormant local enrich writer must not write the
names the two-writer contract generates for itself.

* ``<X>_confidence`` for a provenance-governed ``X`` on the label: sync stores
  the enriched writer's confidence there (A2) and removes it when an observed
  value overwrites ``X``. An enrich write would forge that companion.
* Any ``xenr_*`` name: the captured-extension namespace (D18-D22), written only
  by sync capture and never scored until a reviewed spec declares it.

Both are refused inside the existing refusal, with the same ``ValidationError``
shape, before any Cypher runs. Every existing refusal and allowed write, and the
flag-off path, are unchanged (tests/unit/test_enrich_gate.py keeps covering them).
"""

from __future__ import annotations

from typing import Any
from unittest.mock import MagicMock

import pytest

from engine.config.loader import DomainPackLoader
from engine.config.schema import DomainSpec
from engine.config.settings import settings
from engine.handlers import FeatureNotEnabled, ValidationError, handle_enrich, init_dependencies
from engine.sync.row_contract import EXTENSION_PREFIX, confidence_companion, provenance_governed
from tests.fixtures.domain_contracts import DESIGN_PACKS_ROOT

pytestmark = pytest.mark.unit

GOVERNED = "credit_score"  # Facility: credit_score_provenance is declared enum[observed|enriched]


class _Capture:
    def __init__(self) -> None:
        self.calls: list[tuple[str, dict[str, Any], str]] = []

    async def execute_query(self, *, cypher: str, parameters: dict[str, Any], database: str) -> list[dict[str, Any]]:
        self.calls.append((cypher, parameters, database))
        return [{"enriched_count": 2}]


def _plasticos() -> DomainSpec:
    return DomainPackLoader(config_path=str(DESIGN_PACKS_ROOT)).load_domain("plasticos")


def _wire(spec: DomainSpec) -> tuple[_Capture, MagicMock]:
    driver = _Capture()
    loader = MagicMock()
    loader.load_domain.return_value = spec
    loader.list_domains.return_value = [spec.domain.id]
    init_dependencies(driver, loader)  # type: ignore[arg-type]
    return driver, loader


def _payload(*props: str, label: str = "Facility") -> dict[str, Any]:
    return {"entity_type": label, "enrichments": [{"property": p, "expression": "1"} for p in props]}


def _declared(spec: DomainSpec, label: str) -> set[str]:
    return {p.name for n in spec.ontology.nodes if n.label == label for p in n.properties}


@pytest.fixture
def writer_on(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "enrich_local_writer_enabled", True)


def test_fixture_premises_hold() -> None:
    """The pack really governs X and leaves X_confidence undeclared, so the refusal is the only guard."""
    spec = _plasticos()
    facility = next(n for n in spec.ontology.nodes if n.label == "Facility")
    assert GOVERNED in provenance_governed(facility.properties)
    assert confidence_companion(GOVERNED) not in _declared(spec, "Facility")
    assert EXTENSION_PREFIX == "xenr_"


@pytest.mark.usefixtures("writer_on")
class TestGeneratedNamesRefused:
    async def test_confidence_companion_of_a_governed_property_is_refused(self) -> None:
        driver, _ = _wire(_plasticos())
        _s5778_arg10 = confidence_companion(GOVERNED)
        _s5778_arg11 = _payload(_s5778_arg10)
        with pytest.raises(ValidationError, match=r"\['credit_score_confidence'\]") as exc:
            await handle_enrich("plasticos", _s5778_arg11)
        assert exc.value.action == "enrich"
        assert exc.value.tenant == "plasticos"
        assert driver.calls == []

    async def test_every_governed_confidence_companion_is_refused(self) -> None:
        spec = _plasticos()
        for label in ("Facility", "SupplyOpportunity"):
            node = next(n for n in spec.ontology.nodes if n.label == label)
            for name in sorted(provenance_governed(node.properties)):
                companion = confidence_companion(name)
                if companion in _declared(spec, label):
                    continue
                driver, _ = _wire(spec)
                _s5778_arg9 = _payload(companion, label=label)
                with pytest.raises(ValidationError, match="confidence"):
                    await handle_enrich("plasticos", _s5778_arg9)
                assert driver.calls == [], (label, companion)

    @pytest.mark.parametrize("prop", ["xenr_note", "xenr_credit_score", "xenr_"])
    async def test_captured_extension_name_is_refused(self, prop: str) -> None:
        driver, _ = _wire(_plasticos())
        _s5778_arg8 = _payload(prop)
        with pytest.raises(ValidationError, match=EXTENSION_PREFIX) as exc:
            await handle_enrich("plasticos", _s5778_arg8)
        assert exc.value.action == "enrich"
        assert exc.value.tenant == "plasticos"
        assert driver.calls == []

    async def test_extension_name_on_a_label_no_sync_endpoint_writes_is_refused(self) -> None:
        driver, _ = _wire(_plasticos())
        _s5778_arg7 = _payload("xenr_note", label="MaterialIntake")
        with pytest.raises(ValidationError, match=EXTENSION_PREFIX):
            await handle_enrich("plasticos", _s5778_arg7)
        assert driver.calls == []

    async def test_one_generated_name_refuses_the_whole_call(self) -> None:
        driver, _ = _wire(_plasticos())
        _s5778_arg6 = _payload("enrich_note", "xenr_note")
        with pytest.raises(ValidationError):
            await handle_enrich("plasticos", _s5778_arg6)
        _s5778_arg4 = confidence_companion(GOVERNED)
        _s5778_arg5 = _payload("enrich_note", _s5778_arg4)
        with pytest.raises(ValidationError):
            await handle_enrich("plasticos", _s5778_arg5)
        assert driver.calls == []


@pytest.mark.usefixtures("writer_on")
class TestUnchanged:
    async def test_allowed_write_still_writes(self) -> None:
        spec = _plasticos()
        driver, _ = _wire(spec)
        result = await handle_enrich("plasticos", _payload("enrich_note"))
        assert result == {"status": "success", "enriched_count": 2, "entity_type": "Facility", "tenant": "plasticos"}
        ((cypher, _params, database),) = driver.calls
        assert "SET n.enrich_note = 1" in cypher
        assert database == spec.domain.id

    async def test_confidence_name_of_an_ungoverned_property_is_still_allowed(self) -> None:
        """Only the governed X's companion is generated by sync; an ordinary *_confidence name is not touched."""
        spec = _plasticos()
        assert "enrich_note" not in _declared(spec, "Facility")
        driver, _ = _wire(spec)
        await handle_enrich("plasticos", _payload("enrich_note_confidence"))
        assert len(driver.calls) == 1

    async def test_a_name_containing_but_not_starting_with_the_prefix_is_allowed(self) -> None:
        driver, _ = _wire(_plasticos())
        await handle_enrich("plasticos", _payload("note_xenr_"))
        assert len(driver.calls) == 1

    async def test_existing_system_refusal_message_is_unchanged(self) -> None:
        driver, _ = _wire(_plasticos())
        _s5778_arg3 = _payload("_tenant")
        with pytest.raises(ValidationError, match="system properties"):
            await handle_enrich("plasticos", _s5778_arg3)
        assert driver.calls == []

    async def test_existing_sync_owned_refusal_message_is_unchanged(self) -> None:
        driver, _ = _wire(_plasticos())
        _s5778_arg2 = _payload(GOVERNED)
        with pytest.raises(ValidationError, match="sync endpoint of the pack owns"):
            await handle_enrich("plasticos", _s5778_arg2)
        assert driver.calls == []


async def test_flag_off_still_refuses_before_any_spec_load(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "enrich_local_writer_enabled", False)
    driver, loader = _wire(_plasticos())
    for prop in ("xenr_note", confidence_companion(GOVERNED)):
        _s5778_arg1 = _payload(prop)
        with pytest.raises(FeatureNotEnabled):
            await handle_enrich("plasticos", _s5778_arg1)
    assert driver.calls == []
    loader.load_domain.assert_not_called()
