"""
--- L9_META ---
l9_schema: 1
origin: engine-specific
engine: graph
layer: [test]
tags: [test, unit, feedback, signal-weights, governance, schema, concurrency]
owner: engine-team
status: active
--- /L9_META ---

How weight admission settles the server's answer to ``CREATE CONSTRAINT`` (WP5, FEATURE_GATES §34).

Concurrent first admissions each create the two admission constraints. The
server can answer one of them that the constraint, or an index of its name,
already exists. ``engine/feedback/weight_admission.py`` takes that for success
only once the expected constraint is read back, creates it again where nothing
of that name is left, and refuses with the repair where an index of that name
has no constraint (Neo4j 5.18.1 leaves one when the creating transaction is the
deadlock victim). Every other error is the refusal it always was.

The driver here is an in-memory stand-in for the three statements involved; the
real server's answers and the orphaned index are proved on Neo4j in
``tests/integration/test_weight_admission_orphan_index.py``.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

import pytest
from neo4j.exceptions import ClientError, DatabaseError, Neo4jError

from engine.feedback import signal_weights, weight_admission
from engine.feedback.weight_admission import WeightAdmissionStoreError

pytestmark = pytest.mark.unit

_TENANT = "tenant-db"
_KEY = "ceg_weight_admission_key"
_IDENTITY = signal_weights.DIMENSION_WEIGHT_IDENTITY_CONSTRAINT
_NAME_TAKEN = "Neo.ClientError.Schema.IndexWithNameAlreadyExists"
_UNRELATED = "Neo.ClientError.Schema.ConstraintCreationFailed"


def _answer(code: str) -> Neo4jError:
    return Neo4jError._hydrate_neo4j(code=code, message=f"server said {code}")


def _row(name: str, **changed: Any) -> dict[str, Any]:
    """The SHOW CONSTRAINTS row of the admission constraint ``name``, as Neo4j 5.18 returns it."""
    label, properties = weight_admission.EXPECTED_CONSTRAINTS[name]
    row = {
        "name": name,
        "type": "UNIQUENESS",
        "entityType": "NODE",
        "labelsOrTypes": [label],
        "properties": list(properties),
    }
    return {**row, **changed}


class _Schema:
    """The schema as the three statements see it, with scripted answers to CREATE.

    ``answers`` holds one entry per CREATE, in order: an exception to raise, or
    None to create the constraint. Once it is used up, a CREATE creates.
    ``after_read`` runs after every schema read, so a test can let a peer's
    creation finish, or its leftovers go, between two reads. With
    ``stale_first_read`` the read that opens the ensure sees no constraint, as
    it does for a caller that read before a peer created them.
    """

    def __init__(self) -> None:
        self.constraints: dict[str, dict[str, Any]] = {}
        self.unowned: dict[str, str] = {}
        self.answers: list[BaseException | None] = []
        self.creates: list[str] = []
        self.reads: list[tuple[str, str]] = []
        self.statements: list[str] = []
        self.after_read: Callable[[int], None] | None = None
        self.stale_first_read = False

    async def execute_query(
        self, cypher: str, parameters: dict[str, Any] | None = None, database: str | None = None
    ) -> list[dict[str, Any]]:
        assert database == _TENANT
        self.statements.append(cypher)
        parameters = parameters or {}
        if cypher == signal_weights.ADMISSION_CONSTRAINTS_PRESENT_CYPHER:
            if self.stale_first_read:
                return []
            return [{"name": name} for name in sorted(self.constraints) if name in parameters["names"]]
        if cypher == signal_weights.DUPLICATE_DIMENSION_WEIGHTS_CYPHER:
            return [{"duplicated": 0}]
        name = parameters["name"]
        if cypher == weight_admission.CONSTRAINT_BY_NAME_CYPHER:
            self.reads.append(("constraint", name))
            rows = [dict(self.constraints[name])] if name in self.constraints else []
        else:
            assert cypher == weight_admission.UNOWNED_INDEX_CYPHER
            self.reads.append(("index", name))
            rows = [{"name": name, "state": self.unowned[name]}] if name in self.unowned else []
        if self.after_read is not None:
            self.after_read(len(self.reads))
        return rows

    async def execute_write(
        self, *, cypher: str, parameters: dict[str, Any] | None = None, database: str | None = None
    ) -> dict[str, Any]:
        assert database == _TENANT
        self.statements.append(cypher)
        (name,) = [n for n, statement in signal_weights.ADMISSION_CONSTRAINTS.items() if statement == cypher]
        self.creates.append(name)
        answer = self.answers.pop(0) if self.answers else None
        if answer is not None:
            raise answer
        self.constraints[name] = _row(name)
        return {"status": "ok"}


@pytest.fixture
def schema(monkeypatch: pytest.MonkeyPatch) -> _Schema:
    # The wait between reads is asserted by its count; no test sleeps for it.
    monkeypatch.setattr(weight_admission, "SETTLE_INTERVAL_SECONDS", 0.0)
    return _Schema()


async def _create(schema: _Schema, name: str = _KEY) -> None:
    await weight_admission._create_constraint(
        schema,  # type: ignore[arg-type]
        _TENANT,
        name,
        signal_weights.ADMISSION_CONSTRAINTS[name],
    )


class TestWhatIsPinned:
    def test_every_admission_constraint_has_an_expected_shape_that_its_statement_declares(self) -> None:
        assert set(weight_admission.EXPECTED_CONSTRAINTS) == set(signal_weights.ADMISSION_CONSTRAINTS)
        for name, (label, properties) in weight_admission.EXPECTED_CONSTRAINTS.items():
            statement = signal_weights.ADMISSION_CONSTRAINTS[name]
            assert f":{label})" in statement
            assert all(f".{prop}" in statement for prop in properties)
            assert statement.endswith("IS UNIQUE")

    def test_the_answers_taken_for_already_exists_are_these_five_client_errors(self) -> None:
        assert sorted(weight_admission.ALREADY_EXISTS_CODES) == [
            "Neo.ClientError.Schema.ConstraintAlreadyExists",
            "Neo.ClientError.Schema.ConstraintWithNameAlreadyExists",
            "Neo.ClientError.Schema.EquivalentSchemaRuleAlreadyExists",
            "Neo.ClientError.Schema.IndexAlreadyExists",
            "Neo.ClientError.Schema.IndexWithNameAlreadyExists",
        ]

    def test_the_schema_reads_are_parameterised_show_statements(self) -> None:
        for statement in (weight_admission.CONSTRAINT_BY_NAME_CYPHER, weight_admission.UNOWNED_INDEX_CYPHER):
            assert statement.startswith("SHOW ")
            assert "$name" in statement
        assert "owningConstraint IS NULL" in weight_admission.UNOWNED_INDEX_CYPHER

    def test_an_index_without_a_constraint_is_judged_after_a_bounded_wait(self) -> None:
        waited = (weight_admission.SETTLE_POLLS - 1) * weight_admission.SETTLE_INTERVAL_SECONDS
        assert (weight_admission.SETTLE_POLLS, weight_admission.SETTLE_INTERVAL_SECONDS) == (12, 0.25)
        assert waited == pytest.approx(2.75)
        assert weight_admission.CREATE_ATTEMPTS == 3


class TestACreateThatIsAnswered:
    async def test_a_created_constraint_reads_nothing_back(self, schema: _Schema) -> None:
        await _create(schema)

        assert schema.creates == [_KEY]
        assert schema.reads == []

    @pytest.mark.parametrize(
        "answer",
        [
            _answer(_UNRELATED),
            _answer("Neo.DatabaseError.Schema.ConstraintCreationFailed"),
            ClientError("no code at all"),
        ],
        ids=["client_error", "database_error", "uncoded"],
    )
    async def test_an_unrelated_error_is_the_refusal_it_always_was(self, schema: _Schema, answer: Neo4jError) -> None:
        schema.answers = [answer]
        # Even with the expected constraint present, an unrelated error is not read as success.
        schema.constraints[_KEY] = _row(_KEY)

        with pytest.raises(WeightAdmissionStoreError) as refusal:
            await _create(schema)

        assert str(refusal.value) == f"Weight admission could not create the constraint {_KEY}; nothing was written"
        assert refusal.value.__cause__ is answer
        assert isinstance(answer, ClientError | DatabaseError)
        assert schema.creates == [_KEY]
        assert schema.reads == []


class TestAnAlreadyExistsAnswer:
    @pytest.mark.parametrize("code", sorted(weight_admission.ALREADY_EXISTS_CODES))
    @pytest.mark.parametrize("name", sorted(weight_admission.EXPECTED_CONSTRAINTS))
    @pytest.mark.parametrize("constraint_type", ["UNIQUENESS", "NODE_PROPERTY_UNIQUENESS"])
    async def test_is_success_once_the_expected_constraint_is_read_back(
        self, schema: _Schema, code: str, name: str, constraint_type: str
    ) -> None:
        """A peer created it: the answer is confirmed against the schema, then nothing more is sent."""
        schema.answers = [_answer(code)]
        schema.constraints[name] = _row(name, type=constraint_type)

        await _create(schema, name)

        assert schema.creates == [name]
        assert schema.reads == [("constraint", name)]

    @pytest.mark.parametrize(
        "found",
        [
            {"labelsOrTypes": ["SomethingElse"]},
            {"properties": ["another_property"]},
            {"properties": ["dimension", "tenant", "admission_key"]},
            {"type": "NODE_KEY"},
            {"type": "NODE_PROPERTY_EXISTENCE"},
            {"entityType": "RELATIONSHIP"},
            {"labelsOrTypes": None, "properties": None},
        ],
        ids=["label", "property", "properties", "node_key", "existence", "relationship", "empty"],
    )
    async def test_is_a_refusal_when_another_constraint_holds_the_name(
        self, schema: _Schema, found: dict[str, Any]
    ) -> None:
        answer = _answer("Neo.ClientError.Schema.ConstraintWithNameAlreadyExists")
        schema.answers = [answer]
        schema.constraints[_KEY] = _row(_KEY, **found)

        with pytest.raises(WeightAdmissionStoreError) as refusal:
            await _create(schema)

        message = str(refusal.value)
        assert "\n" not in message
        assert f"needs the constraint {_KEY} in database '{_TENANT}'" in message
        assert "node uniqueness constraint on DimensionWeightChange(admission_key)" in message
        assert "a different constraint holds that name" in message
        assert message.endswith("nothing was written")
        assert refusal.value.__cause__ is answer
        assert schema.creates == [_KEY]

    async def test_is_a_refusal_naming_the_repair_when_an_index_of_that_name_has_no_constraint(
        self, schema: _Schema, caplog: pytest.LogCaptureFixture
    ) -> None:
        """The index a failed creation left: read for the whole wait, then refused. Nothing is dropped."""
        answer = _answer(_NAME_TAKEN)
        schema.answers = [answer]
        schema.unowned[_KEY] = "POPULATING"

        with (
            caplog.at_level("WARNING", logger=weight_admission.logger.name),
            pytest.raises(WeightAdmissionStoreError) as refusal,
        ):
            await _create(schema)

        assert str(refusal.value) == (
            f"Weight admission cannot create the constraint {_KEY} in database '{_TENANT}': an index named {_KEY} "
            "exists there without its constraint (state POPULATING), left by a concurrent creation that failed; "
            f"once no other admission is running, run DROP INDEX {_KEY} in that database and retry; "
            "nothing was written"
        )
        assert "\n" not in str(refusal.value)
        assert refusal.value.__cause__ is answer
        # One CREATE, then the constraint and the index read SETTLE_POLLS times each.
        assert schema.creates == [_KEY]
        assert schema.reads == [("constraint", _KEY), ("index", _KEY)] * weight_admission.SETTLE_POLLS
        assert not [statement for statement in schema.statements if "DROP" in statement.upper()]
        assert schema.unowned == {_KEY: "POPULATING"}
        assert [record.levelname for record in caplog.records] == ["WARNING"]
        assert _KEY in caplog.records[0].getMessage()

    async def test_waits_for_a_creation_in_flight_to_show_its_constraint(self, schema: _Schema) -> None:
        """A normal creation shows its index first: that state is waited out, not refused."""
        schema.answers = [_answer(_NAME_TAKEN)]
        schema.unowned[_KEY] = "POPULATING"

        def peer_finishes(reads: int) -> None:
            if reads == 6:  # after the third pair of reads
                del schema.unowned[_KEY]
                schema.constraints[_KEY] = _row(_KEY)

        schema.after_read = peer_finishes

        await _create(schema)

        assert schema.creates == [_KEY]
        assert schema.reads == [("constraint", _KEY), ("index", _KEY)] * 3 + [("constraint", _KEY)]

    async def test_creates_again_when_nothing_of_that_name_is_left(self, schema: _Schema) -> None:
        """The peer's failed creation was cleaned up between the answer and the read."""
        schema.answers = [_answer(_NAME_TAKEN)]

        await _create(schema)

        assert schema.creates == [_KEY, _KEY]
        assert schema.reads == [("constraint", _KEY), ("index", _KEY)]
        assert schema.constraints[_KEY] == _row(_KEY)

    async def test_creates_again_when_the_waited_for_index_goes_without_a_constraint(self, schema: _Schema) -> None:
        schema.answers = [_answer(_NAME_TAKEN)]
        schema.unowned[_KEY] = "POPULATING"

        def leftovers_go(reads: int) -> None:
            if reads == 4:
                del schema.unowned[_KEY]

        schema.after_read = leftovers_go

        await _create(schema)

        assert schema.creates == [_KEY, _KEY]
        assert schema.reads == [("constraint", _KEY), ("index", _KEY)] * 3

    async def test_stops_creating_after_the_bounded_attempts(self, schema: _Schema) -> None:
        """The server keeps answering "already exists" for something the schema never shows."""
        answers = [_answer(_NAME_TAKEN) for _ in range(weight_admission.CREATE_ATTEMPTS + 2)]
        schema.answers = list(answers)

        with pytest.raises(WeightAdmissionStoreError) as refusal:
            await _create(schema)

        assert str(refusal.value) == f"Weight admission could not create the constraint {_KEY}; nothing was written"
        assert refusal.value.__cause__ is answers[weight_admission.CREATE_ATTEMPTS - 1]
        assert schema.creates == [_KEY] * weight_admission.CREATE_ATTEMPTS
        assert _KEY not in schema.constraints


class TestEnsuringBothConstraints:
    async def test_a_present_constraint_is_not_created_and_a_missing_one_is(self, schema: _Schema) -> None:
        schema.constraints[_IDENTITY] = _row(_IDENTITY)

        await weight_admission._ensure_constraints(schema, _TENANT)  # type: ignore[arg-type]

        assert schema.creates == [_KEY]
        assert set(schema.constraints) == set(signal_weights.ADMISSION_CONSTRAINTS)

    async def test_an_orphaned_admission_key_index_stops_the_ensure_after_the_identity_constraint(
        self, schema: _Schema
    ) -> None:
        """What every admission of a database meets once a failed concurrent creation left the index."""
        schema.unowned[_KEY] = "POPULATING"
        schema.answers = [None, _answer(_NAME_TAKEN)]

        with pytest.raises(WeightAdmissionStoreError, match=f"run DROP INDEX {_KEY} in that database and retry"):
            await weight_admission._ensure_constraints(schema, _TENANT)  # type: ignore[arg-type]

        assert schema.creates == [_IDENTITY, _KEY]
        assert set(schema.constraints) == {_IDENTITY}

    async def test_a_later_first_caller_passes_on_the_constraints_a_peer_created(self, schema: _Schema) -> None:
        """It read the schema before the peer created them, so both its CREATEs are answered "already exists"."""
        for name in signal_weights.ADMISSION_CONSTRAINTS:
            schema.constraints[name] = _row(name)
        schema.stale_first_read = True
        schema.answers = [
            _answer("Neo.ClientError.Schema.EquivalentSchemaRuleAlreadyExists"),
            _answer("Neo.ClientError.Schema.ConstraintAlreadyExists"),
        ]

        await weight_admission._ensure_constraints(schema, _TENANT)  # type: ignore[arg-type]

        assert schema.creates == [_IDENTITY, _KEY]
        assert schema.reads == [("constraint", _IDENTITY), ("constraint", _KEY)]
