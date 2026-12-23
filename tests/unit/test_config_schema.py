"""
--- L9_META ---
l9_schema: 1
origin: engine-specific
engine: graph
layer: [test]
tags: [test, unit, config]
owner: engine-team
status: active
--- /L9_META ---

Unit tests for engine/config/schema.py — all Pydantic models.
Target Coverage: 85%+
"""

from __future__ import annotations

from typing import Any
from unittest.mock import patch

import pytest
from pydantic import ValidationError as PydanticValidationError

from engine.config.schema import (
    AuditSpec,
    ComplianceSpec,
    ComputationType,
    DomainMetadata,
    DomainSpec,
    EdgeCategory,
    EdgeDirection,
    EdgeSpec,
    GateSpec,
    GateType,
    GDSSpec,
    KGEBeamSearchSpec,
    KGEEnsembleSpec,
    KGESpec,
    ManagedByType,
    NodeSpec,
    NullBehavior,
    OntologySpec,
    PIISpec,
    PropertySpec,
    PropertyType,
    ScoringAggregation,
    ScoringDimensionSpec,
    ScoringSource,
    SyncEndpointSpec,
    SyncStrategy,
)
from engine.config.settings import Settings

# Validators read the module-level singleton; patch it at its source.
_SETTINGS_TARGET = "engine.config.settings.settings"


def _settings(**overrides: Any) -> Settings:
    """A Settings instance with overrides (avoids .env side effects)."""
    base: dict[str, Any] = {"neo4j_password": "test-pw", "api_secret_key": "test-key", "l9_env": "dev"}
    base.update(overrides)
    return Settings(**base)


# ============================================================================
# HELPERS
# ============================================================================


def _minimal_domain_raw() -> dict:
    """Return minimal valid raw dict for DomainSpec."""
    return {
        "domain": {"id": "test", "name": "Test", "version": "0.0.1"},
        "ontology": {
            "nodes": [
                {
                    "label": "Facility",
                    "managedby": "sync",
                    "candidate": True,
                    "properties": [
                        {"name": "fid", "type": "int", "required": True},
                    ],
                },
                {"label": "Intake", "managedby": "api", "queryentity": True, "properties": []},
            ],
            "edges": [
                {
                    "type": "EXCLUDED_FROM",
                    "from": "Facility",
                    "to": "Facility",
                    "direction": "DIRECTED",
                    "category": "exclusion",
                    "managedby": "sync",
                },
            ],
        },
        "matchentities": {
            "candidate": [{"label": "Facility", "matchdirection": "supply_opportunity_to_buyer_facility"}],
            "queryentity": [{"label": "Intake", "matchdirection": "supply_opportunity_to_buyer_facility"}],
        },
        "queryschema": {"matchdirections": ["supply_opportunity_to_buyer_facility"], "fields": []},
        "traversal": {"steps": []},
        "gates": [],
        "scoring": {"dimensions": []},
    }


# ============================================================================
# TEST CLASSES
# ============================================================================


@pytest.mark.unit
class TestEnums:
    """Test enum values exist."""

    def test_managed_by_type_values(self) -> None:
        """ManagedByType has expected members."""
        assert ManagedByType.SYNC == "sync"
        assert ManagedByType.GDS == "gds"
        assert ManagedByType.STATIC == "static"
        assert ManagedByType.API == "api"

    def test_property_type_values(self) -> None:
        """PropertyType has expected members."""
        assert PropertyType.STRING == "string"
        assert PropertyType.INT == "int"
        assert PropertyType.FLOAT == "float"
        assert PropertyType.BOOL == "bool"
        assert PropertyType.DATETIME == "datetime"

    def test_gate_type_values(self) -> None:
        """GateType has all 11 gate types."""
        assert len(GateType) == 11
        assert GateType.RANGE == "range"
        assert GateType.THRESHOLD == "threshold"
        assert GateType.TRAVERSAL == "traversal"
        assert GateType.GEORADIUS == "georadius"

    def test_null_behavior_has_pass_and_fail(self) -> None:
        """NullBehavior enum has PASS and FAIL."""
        assert NullBehavior.PASS == "pass"
        assert NullBehavior.FAIL == "fail"

    def test_computation_type_values(self) -> None:
        """ComputationType includes KGE."""
        assert ComputationType.KGE == "kge"
        assert ComputationType.GEODECAY == "geodecay"

    def test_scoring_aggregation_values(self) -> None:
        """ScoringAggregation has additive and multiplicative."""
        assert ScoringAggregation.ADDITIVE == "additive"
        assert ScoringAggregation.MULTIPLICATIVE == "multiplicative"

    def test_edge_direction_values(self) -> None:
        """EdgeDirection has DIRECTED and UNDIRECTED."""
        assert EdgeDirection.DIRECTED == "DIRECTED"
        assert EdgeDirection.UNDIRECTED == "UNDIRECTED"

    def test_edge_category_values(self) -> None:
        """EdgeCategory has expected members."""
        assert EdgeCategory.CAPABILITY == "capability"
        assert EdgeCategory.EXCLUSION == "exclusion"

    def test_sync_strategy_values(self) -> None:
        """SyncStrategy has expected values."""
        assert SyncStrategy.UNWINDMERGE == "UNWINDMERGE"
        assert SyncStrategy.UNWINDMATCHSET == "UNWINDMATCHSET"


@pytest.mark.unit
class TestPropertySpec:
    """Test PropertySpec model."""

    def test_minimal_valid(self) -> None:
        """PropertySpec with required fields only."""
        p = PropertySpec(name="field1", type=PropertyType.STRING)
        assert p.name == "field1"
        assert p.required is False
        assert p.nullable is True

    def test_full_fields(self) -> None:
        """PropertySpec with all optional fields."""
        p = PropertySpec(
            name="status",
            type=PropertyType.ENUM,
            required=True,
            nullable=False,
            values=["active", "inactive"],
            managedby=ManagedByType.SYNC,
            description="Status field",
        )
        assert p.values == ["active", "inactive"]
        assert p.managedby == ManagedByType.SYNC


@pytest.mark.unit
class TestNodeSpec:
    """Test NodeSpec model."""

    def test_minimal_valid(self) -> None:
        """NodeSpec with required fields."""
        n = NodeSpec(label="Facility", managedby=ManagedByType.SYNC)
        assert n.label == "Facility"
        assert n.candidate is False
        assert n.properties == []

    def test_candidate_node(self) -> None:
        """NodeSpec marked as candidate."""
        n = NodeSpec(label="Buyer", managedby=ManagedByType.SYNC, candidate=True)
        assert n.candidate is True


@pytest.mark.unit
class TestEdgeSpec:
    """Test EdgeSpec model."""

    def test_valid_edge(self) -> None:
        """EdgeSpec validates with alias from_ -> from."""
        e = EdgeSpec(
            type="EXCLUDED_FROM",
            **{"from": "A"},
            to="B",
            direction=EdgeDirection.DIRECTED,
            category=EdgeCategory.EXCLUSION,
            managedby=ManagedByType.SYNC,
        )
        assert e.from_ == "A"
        assert e.to == "B"

    def test_populate_by_name(self) -> None:
        """EdgeSpec accepts from_ directly."""
        e = EdgeSpec(
            type="LINK",
            from_="X",
            to="Y",
            direction=EdgeDirection.UNDIRECTED,
            category=EdgeCategory.CONTEXT,
            managedby=ManagedByType.API,
        )
        assert e.from_ == "X"


@pytest.mark.unit
class TestOntologySpec:
    """Test OntologySpec validators."""

    def test_duplicate_node_labels_raises(self) -> None:
        """OntologySpec rejects duplicate node labels."""
        nodes = [
            NodeSpec(label="A", managedby=ManagedByType.SYNC),
            NodeSpec(label="A", managedby=ManagedByType.API),
        ]
        with pytest.raises(PydanticValidationError, match="Duplicate node labels"):
            OntologySpec(nodes=nodes, edges=[])

    def test_duplicate_edge_signatures_raises(self) -> None:
        """OntologySpec rejects duplicate edge type+from+to tuples."""
        edge = EdgeSpec(
            type="REL",
            from_="A",
            to="B",
            direction=EdgeDirection.DIRECTED,
            category=EdgeCategory.CAPABILITY,
            managedby=ManagedByType.SYNC,
        )
        nodes = [
            NodeSpec(label="A", managedby=ManagedByType.SYNC),
            NodeSpec(label="B", managedby=ManagedByType.SYNC),
        ]
        with pytest.raises(PydanticValidationError, match="Duplicate edge type signatures"):
            OntologySpec(nodes=nodes, edges=[edge, edge])

    def test_valid_ontology(self) -> None:
        """OntologySpec passes with unique labels and edges."""
        o = OntologySpec(
            nodes=[
                NodeSpec(label="A", managedby=ManagedByType.SYNC),
                NodeSpec(label="B", managedby=ManagedByType.SYNC),
            ],
            edges=[
                EdgeSpec(
                    type="REL",
                    from_="A",
                    to="B",
                    direction=EdgeDirection.DIRECTED,
                    category=EdgeCategory.CAPABILITY,
                    managedby=ManagedByType.SYNC,
                )
            ],
        )
        assert len(o.nodes) == 2


@pytest.mark.unit
class TestDomainSpec:
    """Test DomainSpec model and cross-reference validator."""

    def test_minimal_valid_domain_spec(self) -> None:
        """DomainSpec validates minimal valid input."""
        raw = _minimal_domain_raw()
        spec = DomainSpec.model_validate(raw)
        assert spec.domain.id == "test"
        assert spec.domain.version == "0.0.1"

    def test_missing_required_fields_raises(self) -> None:
        """DomainSpec rejects missing required fields."""
        with pytest.raises(PydanticValidationError):
            DomainSpec.model_validate({})

    def test_candidate_label_not_in_ontology_raises(self) -> None:
        """DomainSpec rejects candidate referencing unknown label."""
        raw = _minimal_domain_raw()
        raw["matchentities"]["candidate"] = [{"label": "Unknown", "matchdirection": "x"}]
        with pytest.raises(PydanticValidationError, match="Candidate label"):
            DomainSpec.model_validate(raw)

    def test_query_entity_label_not_in_ontology_raises(self) -> None:
        """DomainSpec rejects query entity referencing unknown label."""
        raw = _minimal_domain_raw()
        raw["matchentities"]["queryentity"] = [{"label": "Missing", "matchdirection": "x"}]
        with pytest.raises(PydanticValidationError, match="Query entity label"):
            DomainSpec.model_validate(raw)

    def test_exclusion_gate_unknown_edge_type_raises(self) -> None:
        """DomainSpec rejects exclusion gate referencing unknown edge type."""
        raw = _minimal_domain_raw()
        raw["gates"] = [
            {
                "name": "bad_gate",
                "type": "exclusion",
                "edgetype": "DOES_NOT_EXIST",
                "fromnode": "Facility",
                "tonode": "Facility",
            }
        ]
        with pytest.raises(PydanticValidationError, match="unknown edge type"):
            DomainSpec.model_validate(raw)

    def test_model_dump_roundtrip(self) -> None:
        """DomainSpec serializes and deserializes cleanly."""
        raw = _minimal_domain_raw()
        spec = DomainSpec.model_validate(raw)
        dumped = spec.model_dump(mode="json")
        assert dumped["domain"]["id"] == "test"

    def test_gds_job_unknown_node_label_raises(self) -> None:
        """DomainSpec rejects GDS job referencing unknown node label."""
        raw = _minimal_domain_raw()
        raw["gdsjobs"] = [
            {
                "name": "bad_job",
                "algorithm": "louvain",
                "schedule": {"type": "manual"},
                "projection": {"nodelabels": ["Ghost"], "edgetypes": ["EXCLUDED_FROM"]},
            }
        ]
        with pytest.raises(PydanticValidationError, match="unknown node label"):
            DomainSpec.model_validate(raw)

    @staticmethod
    def _cap_gate(name: str) -> dict[str, Any]:
        return {"name": name, "type": "threshold", "candidateprop": "fid", "operator": ">=", "queryparam": 1}

    def test_duplicate_gate_names_raise(self) -> None:
        """RU-049 / CEG-COR-076: two gates named 'cap' fail validation, naming the duplicate."""
        raw = _minimal_domain_raw()
        raw["gates"] = [self._cap_gate("cap"), self._cap_gate("cap"), self._cap_gate("other")]
        with pytest.raises(PydanticValidationError, match=r"Duplicate gate name\(s\): \['cap'\]"):
            DomainSpec.model_validate(raw)

    def test_distinct_gate_names_pass(self) -> None:
        """RU-049: distinct gate names validate."""
        raw = _minimal_domain_raw()
        raw["gates"] = [self._cap_gate("cap"), self._cap_gate("other")]
        spec = DomainSpec.model_validate(raw)
        assert [g.name for g in spec.gates] == ["cap", "other"]

    def test_duplicate_gate_names_flag_off_load(self) -> None:
        """RU-049 flag off: duplicates load as before."""
        raw = _minimal_domain_raw()
        raw["gates"] = [self._cap_gate("cap"), self._cap_gate("cap")]
        with patch(_SETTINGS_TARGET, _settings(gate_name_uniqueness=False)):
            spec = DomainSpec.model_validate(raw)
        assert [g.name for g in spec.gates] == ["cap", "cap"]


@pytest.mark.unit
class TestGateSpec:
    """Test GateSpec model."""

    def test_all_gate_types_valid(self) -> None:
        """GateSpec accepts all GateType enum values."""
        for gt in GateType:
            gate = GateSpec(name=f"test_{gt.value}", type=gt)
            assert gate.type == gt

    def test_null_behavior_default(self) -> None:
        """GateSpec defaults nullbehavior to PASS."""
        gate = GateSpec(name="g1", type=GateType.THRESHOLD)
        assert gate.nullbehavior == NullBehavior.PASS

    _GATE = {"name": "g1", "type": "threshold", "candidateprop": "p", "queryparam": "q", "operator": ">="}

    def test_snake_case_null_behavior_key_rejected(self) -> None:
        """RU-053 / CEG-COR-081: `null_behavior: fail` was ignored (PASS); it now fails validation."""
        with pytest.raises(PydanticValidationError, match=r"unknown key\(s\) \['null_behavior'\]"):
            GateSpec.model_validate({**self._GATE, "null_behavior": "fail"})

    def test_unknown_gate_key_names_the_real_key(self) -> None:
        """RU-053: the refusal points at the declared key the misspelling resembles."""
        with pytest.raises(PydanticValidationError, match="did you mean 'nullbehavior'"):
            GateSpec.model_validate({**self._GATE, "null_behavior": "fail"})

    def test_unknown_gate_key_rejected_in_domain_spec(self) -> None:
        """RU-053: a domain spec whose gate carries an unrecognised key fails validation."""
        raw = _minimal_domain_raw()
        raw["gates"] = [{**self._GATE, "queryparam": 1, "candidateprop": "fid", "threshold": 5}]
        with pytest.raises(PydanticValidationError, match=r"unknown key\(s\) \['threshold'\]"):
            DomainSpec.model_validate(raw)

    def test_declared_gate_keys_accepted(self) -> None:
        """RU-053: every declared key (here `nullbehavior`) still validates."""
        gate = GateSpec.model_validate({**self._GATE, "nullbehavior": "fail"})
        assert gate.nullbehavior == NullBehavior.FAIL

    def test_unknown_gate_key_flag_off_ignored(self) -> None:
        """RU-053 flag off: unknown keys are ignored as before (and nullbehavior stays PASS)."""
        with patch(_SETTINGS_TARGET, _settings(gate_spec_forbid_unknown_keys=False)):
            gate = GateSpec.model_validate({**self._GATE, "null_behavior": "fail"})
        assert gate.nullbehavior == NullBehavior.PASS


@pytest.mark.unit
class TestScoringDimensionSpec:
    """Test ScoringDimensionSpec model."""

    def test_valid_dimension(self) -> None:
        """ScoringDimensionSpec with required fields."""
        d = ScoringDimensionSpec(
            name="geo",
            source=ScoringSource.COMPUTED,
            computation=ComputationType.GEODECAY,
            weightkey="w_geo",
            defaultweight=0.25,
        )
        assert d.defaultwhennull == pytest.approx(0.0)
        assert d.aggregation == ScoringAggregation.ADDITIVE


@pytest.mark.unit
class TestKGEModels:
    """Test KGE-related Pydantic models."""

    def test_kge_beam_search_spec_defaults(self) -> None:
        """KGEBeamSearchSpec has sensible defaults."""
        s = KGEBeamSearchSpec()
        assert s.beamwidth == 10
        assert s.maxdepth == 3

    def test_kge_ensemble_spec(self) -> None:
        """KGEEnsembleSpec stores strategy and weights."""
        e = KGEEnsembleSpec(strategy="weightedaverage")
        assert e.cypherweight == pytest.approx(0.6)
        assert e.kgeweight == pytest.approx(0.4)

    def test_kge_spec_defaults(self) -> None:
        """KGESpec has CompoundE3D as default model."""
        k = KGESpec()
        assert k.model == "CompoundE3D"
        assert k.embeddingdim == 256


@pytest.mark.unit
class TestComplianceModels:
    """Test compliance-related Pydantic models."""

    def test_audit_spec_defaults(self) -> None:
        """AuditSpec has sensible defaults."""
        a = AuditSpec()
        assert a.enabled is True
        assert a.retentiondays == 90

    def test_pii_spec_defaults(self) -> None:
        """PIISpec defaults to disabled."""
        p = PIISpec()
        assert p.enabled is False
        assert p.handling == "hash"

    def test_compliance_spec_empty(self) -> None:
        """ComplianceSpec can be created with defaults."""
        c = ComplianceSpec()
        assert c.regimes == []


@pytest.mark.unit
class TestSyncModels:
    """Test sync-related models."""

    def test_sync_endpoint_spec(self) -> None:
        """SyncEndpointSpec validates required fields."""
        s = SyncEndpointSpec(path="/sync/facilities", targetnode="Facility", batchstrategy=SyncStrategy.UNWINDMERGE)
        assert s.method == "POST"

    def test_gds_spec_alias(self) -> None:
        """GDSSpec accepts gdsjobs alias."""
        g = GDSSpec(gdsjobs=[])
        assert g.jobs == []


@pytest.mark.unit
class TestDomainMetadata:
    """Test DomainMetadata model."""

    def test_valid_metadata(self) -> None:
        """DomainMetadata with required fields."""
        m = DomainMetadata(id="plasticos", name="PlasticOS", version="1.0.0")
        assert m.alternatedomains == []

    def test_alternate_domains(self) -> None:
        """DomainMetadata stores alternate domains."""
        m = DomainMetadata(id="p", name="P", version="1.0.0", alternatedomains=["alt1"])
        assert m.alternatedomains == ["alt1"]

    @pytest.mark.parametrize("version", ["latest", "v2", "2026-03-01", "1", "1.0", "01.0.0", "1.0.0-beta", "1.0.0 "])
    def test_non_semver_version_rejected(self, version: str) -> None:
        """RU-057 / CEG-COR-152: DOMAIN_SPEC_VERSIONING.md bans non-semver versions."""
        with pytest.raises(PydanticValidationError, match="is not semver"):
            DomainMetadata(id="p", name="P", version=version)

    @pytest.mark.parametrize("version", ["1.2\u0663.3", "1\u0660.0.0", "1.0.1\u0662-reviewed", "2.0.1\u0669"])
    def test_non_ascii_digit_version_rejected(self, version: str) -> None:
        """RU-057: version components are ASCII digits; Python's ``\\d`` also matches e.g. Arabic-Indic digits."""
        with pytest.raises(PydanticValidationError, match="is not semver"):
            DomainMetadata(id="p", name="P", version=version)

    @pytest.mark.parametrize(
        "version", ["0.0.1", "0.1.0", "1.0.0", "1.0.1", "1.1.0", "1.2.0", "2.0.0", "1.0.0-reviewed", "0.1.0-seed"]
    )
    def test_semver_version_accepted(self, version: str) -> None:
        """RU-057: semver with an optional DOMAIN_SPEC_VERSIONING stage suffix validates."""
        assert DomainMetadata(id="p", name="P", version=version).version == version

    def test_non_semver_version_rejected_in_domain_spec(self) -> None:
        """RU-057: the refusal reaches a full DomainSpec load."""
        raw = _minimal_domain_raw()
        raw["domain"]["version"] = "latest"
        with pytest.raises(PydanticValidationError, match="'latest' is not semver"):
            DomainSpec.model_validate(raw)

    def test_non_semver_version_flag_off_accepted(self) -> None:
        """RU-057 flag off: any string version is accepted, as before."""
        with patch(_SETTINGS_TARGET, _settings(domain_version_semver_enforced=False)):
            assert DomainMetadata(id="p", name="P", version="latest").version == "latest"
