"""
--- L9_META ---
l9_schema: 1
origin: engine-specific
engine: graph
layer: [test]
tags: [test, unit, native-domain, loader, performance]
owner: engine-team
status: active
--- /L9_META ---

CIC01-C2: receipt mode reuses the YAML parse of unchanged verified revision bytes.

With ``DOMAIN_PACK_REVISION_PARSE_REUSE_ENABLED`` on, ``DomainPackLoader`` keeps,
per tenant, the parsed YAML document of the last revision that passed every
check, held with the sha256 of the bytes it was parsed from. Only that pure
parse is reused. Every load still reads the pointer, the revision bytes and the
receipt, re-verifies them, and runs ``DomainSpec`` validation and complete
admission again on its own deep copy of the document, so no admission verdict
is ever cached. Off (the default), every load parses, exactly as before.

Disposable tmp_path stores only; no design pack is read as a production source.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

import pytest

from engine.config import loader as owner
from engine.config.settings import Settings
from tests.unit.test_domain_pack_loader import _minimal_spec_yaml

pytestmark = pytest.mark.unit

FLAG = "domain_pack_revision_parse_reuse_enabled"
TENANT = "acme"
LOADS = 5
# Per receipt-mode load: current.json, revisions/<sha>/spec.yaml, revisions/<sha>/receipt.json.
FILES_PER_LOAD = 3


def draft(version: str = "1.0.0-reviewed", tenant: str = TENANT) -> bytes:
    return _minimal_spec_yaml(tenant).replace("0.0.1", version).encode()


def publish(tmp_path: Path, data: bytes | None = None, *, tenant: str = TENANT) -> dict[str, Any]:
    """Publish through the operator tool, as the receipt-mode tests do."""
    from tools.publish_domain_pack import publish_pack

    data = data or draft(tenant=tenant)
    path = tmp_path / "input" / hashlib.sha256(data).hexdigest() / tenant / "spec.yaml"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    return publish_pack(
        path,
        tmp_path / "store",
        tenant_id=tenant,
        reviewed_by="Test Reviewer",
        approval_ref="test-only:approval",
        reviewed_input_sha256=hashlib.sha256(data).hexdigest(),
    )


class Calls:
    """Count calls of a loader-module function without changing what it does."""

    def __init__(self, monkeypatch: pytest.MonkeyPatch, name: str) -> None:
        self.count = 0
        original = getattr(owner, name)

        def counted(*args: Any, **kwargs: Any) -> Any:
            self.count += 1
            return original(*args, **kwargs)

        monkeypatch.setattr(owner, name, counted)


@pytest.fixture
def receipt_mode(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(owner.settings, "domain_pack_receipts_enabled", True)
    monkeypatch.setattr(owner.settings, "l9_env", "dev")


@pytest.fixture
def reuse_on(monkeypatch: pytest.MonkeyPatch, receipt_mode: None) -> None:
    monkeypatch.setattr(owner.settings, FLAG, True)


@pytest.fixture
def reuse_off(monkeypatch: pytest.MonkeyPatch, receipt_mode: None) -> None:
    monkeypatch.setattr(owner.settings, FLAG, False)


def _loader(tmp_path: Path) -> owner.DomainPackLoader:
    return owner.DomainPackLoader(str(tmp_path / "store"))


def _revision(tmp_path: Path, sha256: str, tenant: str = TENANT) -> Path:
    return tmp_path / "store" / tenant / "revisions" / sha256


def _rewrite_json(path: Path, **changes: Any) -> None:
    path.parent.chmod(0o755)
    path.chmod(0o644)
    path.write_text(json.dumps({**json.loads(path.read_text()), **changes}))


# ── The flag ─────────────────────────────────────────────────────────────────


def test_flag_is_a_bool_and_ships_off(monkeypatch: pytest.MonkeyPatch) -> None:
    """C-21: declared ``bool``, default off (performance only, not hardening)."""
    monkeypatch.delenv(FLAG.upper(), raising=False)
    assert Settings.model_fields[FLAG].annotation is bool
    assert Settings.model_fields[FLAG].default is False
    assert getattr(Settings(_env_file=None), FLAG) is False


# ── What is reused, and what still runs on every load ────────────────────────


@pytest.mark.usefixtures("reuse_on")
def test_unchanged_bytes_parse_once_and_every_check_still_runs(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    publish(tmp_path)
    loader = _loader(tmp_path)
    parses = Calls(monkeypatch, "_bounded_yaml")
    reads = Calls(monkeypatch, "read_native_file")
    validations = Calls(monkeypatch, "_parse_native_bytes")
    admissions = Calls(monkeypatch, "withholding_reason")
    bindings = Calls(monkeypatch, "validate_native_approval")

    specs = [loader.load_domain(TENANT) for _ in range(LOADS)]

    assert parses.count == 1
    # Pointer, revision bytes and receipt are read, and the receipt bound to the bytes, on every load.
    assert reads.count == FILES_PER_LOAD * LOADS
    assert bindings.count == LOADS
    # DomainSpec validation and complete admission run on every load: no verdict is reused.
    assert validations.count == LOADS
    assert admissions.count == LOADS
    assert all(spec.model_dump() == specs[0].model_dump() for spec in specs)
    assert len({id(spec) for spec in specs}) == LOADS


@pytest.mark.usefixtures("reuse_off")
def test_flag_off_parses_on_every_load_and_keeps_nothing(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    publish(tmp_path)
    loader = _loader(tmp_path)
    parses = Calls(monkeypatch, "_bounded_yaml")
    reads = Calls(monkeypatch, "read_native_file")
    admissions = Calls(monkeypatch, "withholding_reason")

    for _ in range(LOADS):
        loader.load_domain(TENANT)

    assert parses.count == LOADS
    assert reads.count == FILES_PER_LOAD * LOADS
    assert admissions.count == LOADS
    assert not loader._documents


def test_reused_parse_admits_the_same_spec_as_a_fresh_parse(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, receipt_mode: None
) -> None:
    """Flag on returns, field for field, what flag off returns, with the same served revision."""
    published = publish(tmp_path)

    monkeypatch.setattr(owner.settings, FLAG, False)
    fresh_spec, fresh_revision = _loader(tmp_path).load_domain_revision(TENANT)

    monkeypatch.setattr(owner.settings, FLAG, True)
    loader = _loader(tmp_path)
    loader.load_domain(TENANT)  # parses
    reused_spec, reused_revision = loader.load_domain_revision(TENANT)  # reuses

    assert reused_spec == fresh_spec
    assert reused_spec.model_dump(mode="json") == fresh_spec.model_dump(mode="json")
    assert reused_spec.model_fields_set == fresh_spec.model_fields_set
    assert reused_spec.domain.model_fields_set == fresh_spec.domain.model_fields_set
    assert reused_revision == fresh_revision
    assert reused_revision["sha256"] == published["sha256"]
    assert reused_revision["source"] == "receipt"


# ── Changed bytes, changed receipt, changed settings ─────────────────────────


@pytest.mark.usefixtures("reuse_on")
def test_a_changed_revision_is_parsed_again_and_one_entry_is_kept_per_tenant(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from tools.publish_domain_pack import rollback_pack

    first = publish(tmp_path)
    loader = _loader(tmp_path)
    assert loader.load_domain(TENANT).domain.version == "1.0.0-reviewed"
    parses = Calls(monkeypatch, "_bounded_yaml")
    loader.load_domain(TENANT)
    assert parses.count == 0

    second = publish(tmp_path, draft("1.1.0-reviewed"))
    parses.count = 0  # the publisher parses too
    assert loader.load_domain(TENANT).domain.version == "1.1.0-reviewed"
    assert parses.count == 1
    assert loader.load_domain(TENANT).domain.version == "1.1.0-reviewed"
    assert parses.count == 1
    assert [held[0] for held in loader._documents.values()] == [second["sha256"]]

    rollback_pack(tmp_path / "store", tenant_id=TENANT, sha256=first["sha256"])
    parses.count = 0
    assert loader.load_domain(TENANT).domain.version == "1.0.0-reviewed"
    assert parses.count == 1  # the replaced revision's parse was not kept
    assert [held[0] for held in loader._documents.values()] == [first["sha256"]]


@pytest.mark.usefixtures("reuse_on")
def test_a_changed_receipt_is_read_and_bound_on_the_load_that_follows(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    published = publish(tmp_path)
    loader = _loader(tmp_path)
    loader.load_domain(TENANT)
    receipt_path = _revision(tmp_path, published["sha256"]) / "receipt.json"
    seen: list[str] = []
    original = owner.validate_native_approval

    def recording(data: bytes, spec: Any, receipt: owner.DomainApproval) -> None:
        seen.append(receipt.root["reviewed_by"])
        original(data, spec, receipt)

    monkeypatch.setattr(owner, "validate_native_approval", recording)
    parses = Calls(monkeypatch, "_bounded_yaml")

    # A different, still valid receipt: read and bound on that load; the bytes did not change.
    _rewrite_json(receipt_path, reviewed_by="Second Test Reviewer")
    loader.load_domain(TENANT)
    assert seen == ["Second Test Reviewer"]
    assert parses.count == 0

    # A receipt that no longer binds these bytes: refused on that load, and the parse is dropped.
    _rewrite_json(receipt_path, reviewed_input_sha256="0" * 64)
    with pytest.raises(owner.DomainSpecError, match="reviewed input"):
        loader.load_domain(TENANT)
    assert TENANT not in loader._documents

    _rewrite_json(receipt_path, reviewed_input_sha256=published["sha256"])
    assert loader.load_domain(TENANT).domain.id == TENANT
    assert parses.count == 1  # parsed again after the refusal


_THING_ID = b"- {name: thing_id, type: string, required: true}"
# A property the pack may declare until enriched extension capture reserves the prefix (L10, A2).
_WITH_CAPTURED_PREFIX = _THING_ID + b"\n        - {name: xenr_note, type: string}"


@pytest.mark.usefixtures("reuse_on")
@pytest.mark.parametrize(
    ("changes", "refusal"),
    [
        # Guards complete admission requires (checked before DomainSpec validation).
        ({"gate_role_exemption": False}, "validation guards"),
        ({"domain_strict_validation": False}, "validation guards"),
        ({"prohibited_factor_full_coverage": False}, "validation guards"),
        # A defect only admission reports, reached through the reused parse.
        (
            {"sync_enriched_extension_capture_enabled": True, "sync_writer_scoped_line_delete_enabled": True},
            "captured-extension",
        ),
    ],
    ids=["guard-role-exemption", "guard-strict-validation", "guard-prohibited-factors", "admission-extension-prefix"],
)
def test_a_changed_admission_setting_decides_the_very_next_load(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, changes: dict[str, bool], refusal: str
) -> None:
    """Admission is never cached, so a setting that refuses the pack refuses it at once."""
    publish(tmp_path, draft().replace(_THING_ID, _WITH_CAPTURED_PREFIX))
    loader = _loader(tmp_path)
    loader.load_domain(TENANT)
    loader.load_domain(TENANT)
    assert TENANT in loader._documents

    with monkeypatch.context() as changed:
        for setting, value in changes.items():
            changed.setattr(owner.settings, setting, value)
        with pytest.raises((owner.DomainSpecError, owner.DomainNotFoundError), match=refusal):
            loader.load_domain(TENANT)
        assert loader.list_domains() == []
        assert TENANT not in loader._documents

    assert loader.load_domain(TENANT).domain.id == TENANT
    assert loader.list_domains() == [TENANT]


# ── Refusals ─────────────────────────────────────────────────────────────────


@pytest.mark.usefixtures("reuse_on")
@pytest.mark.parametrize(
    "target",
    [
        "pointer-tenant",
        "pointer-sha",
        "pointer-version",
        "receipt-tenant",
        "receipt-sha",
        "receipt-version",
        "receipt-review",
        "receipt-future",
        "bytes",
        "symlink",
    ],
)
def test_tamper_is_refused_on_the_load_that_reads_it_despite_a_reusable_parse(tmp_path: Path, target: str) -> None:
    published = publish(tmp_path)
    loader = _loader(tmp_path)
    loader.load_domain(TENANT)
    loader.load_domain(TENANT)
    assert TENANT in loader._documents

    folder = tmp_path / "store" / TENANT
    revision = _revision(tmp_path, published["sha256"])
    path = folder / "current.json" if target.startswith("pointer") else revision / "receipt.json"
    revision.chmod(0o755)
    path.chmod(0o644)
    if target == "bytes":
        (revision / "spec.yaml").chmod(0o644)
        (revision / "spec.yaml").write_bytes(draft() + b"# tamper\n")
    elif target == "symlink":
        elsewhere = tmp_path / "elsewhere.json"
        elsewhere.write_bytes(path.read_bytes())
        path.unlink()
        path.symlink_to(elsewhere)
    else:
        key, value = {
            "pointer-tenant": ("tenant_id", "wrong"),
            "pointer-sha": ("sha256", "0" * 64),
            "pointer-version": ("version", "9.9.9-reviewed"),
            "receipt-tenant": ("tenant_id", "wrong"),
            "receipt-sha": ("sha256", "0" * 64),
            "receipt-version": ("version", "9.9.9-reviewed"),
            "receipt-review": ("reviewed_by", ""),
            "receipt-future": ("reviewed_at", "2999-01-01T00:00:00+00:00"),
        }[target]
        _rewrite_json(path, **{key: value})

    for _ in range(3):
        with pytest.raises((owner.DomainSpecError, owner.DomainNotFoundError)):
            loader.load_domain(TENANT)
        with pytest.raises((owner.DomainSpecError, owner.DomainNotFoundError)):
            loader.load_domain_revision(TENANT)
    assert loader.list_domains() == []
    assert loader.list_domain_revisions() == []
    assert TENANT not in loader._documents


@pytest.mark.usefixtures("reuse_on")
def test_a_refused_pack_is_never_stored_and_never_served(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """A pack refused from its first load leaves nothing to reuse, however often it is loaded."""
    publish(tmp_path)
    loader = _loader(tmp_path)
    parses = Calls(monkeypatch, "_bounded_yaml")

    with monkeypatch.context() as refusing:
        # Admission refuses the parsed pack (the parse itself succeeds).
        refusing.setattr(owner, "admission_defects", lambda spec, *, complete=False: ["test-only defect"])
        for _ in range(LOADS):
            with pytest.raises(owner.DomainNotFoundError, match="test-only defect"):
                loader.load_domain(TENANT)
        assert not loader._documents
        assert parses.count == LOADS  # nothing was reused between refusals

    assert loader.load_domain(TENANT).domain.id == TENANT
    assert TENANT in loader._documents


@pytest.mark.usefixtures("reuse_on")
def test_bytes_that_do_not_parse_are_refused_every_time(tmp_path: Path) -> None:
    published = publish(tmp_path)
    loader = _loader(tmp_path)
    loader.load_domain(TENANT)
    # A consistent store whose spec is not a mapping: digest, receipt and pointer all agree.
    data = b"- not\n- a mapping\n"
    digest = hashlib.sha256(data).hexdigest()
    old = _revision(tmp_path, published["sha256"])
    new = _revision(tmp_path, digest)
    new.mkdir()
    (new / "spec.yaml").write_bytes(data)
    receipt = json.loads((old / "receipt.json").read_text())
    (new / "receipt.json").write_text(json.dumps({**receipt, "sha256": digest, "reviewed_input_sha256": digest}))
    _rewrite_json(tmp_path / "store" / TENANT / "current.json", sha256=digest)

    for _ in range(3):
        with pytest.raises(owner.DomainSpecError, match="YAML mapping"):
            loader.load_domain(TENANT)
    assert not loader._documents


# ── Tenant isolation and the bound ───────────────────────────────────────────


@pytest.mark.usefixtures("reuse_on")
def test_one_tenants_parse_is_never_used_for_another(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    acme = publish(tmp_path)
    publish(tmp_path, tenant="beta")
    loader = _loader(tmp_path)
    assert loader.load_domain(TENANT).domain.id == TENANT
    assert loader.load_domain("beta").domain.id == "beta"
    assert loader.load_domain(TENANT).domain.id == TENANT
    assert set(loader._documents) == {TENANT, "beta"}

    # Serve acme's exact revision (same bytes, same digest, same receipt) under beta's name.
    beta = tmp_path / "store" / "beta"
    stolen = beta / "revisions" / acme["sha256"]
    stolen.mkdir()
    for name in ("spec.yaml", "receipt.json"):
        (stolen / name).write_bytes((_revision(tmp_path, acme["sha256"]) / name).read_bytes())
    _rewrite_json(beta / "current.json", sha256=acme["sha256"])

    parses = Calls(monkeypatch, "_bounded_yaml")
    with pytest.raises(owner.DomainSpecError, match="declares domain.id"):
        loader.load_domain("beta")
    assert parses.count == 1  # acme's stored parse of the same bytes was not used for beta
    assert "beta" not in loader._documents
    assert loader.load_domain(TENANT).domain.id == TENANT


@pytest.mark.usefixtures("reuse_on")
def test_the_kept_parses_are_bounded_and_least_recently_used_goes_first(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    tenants = ["acme", "beta", "gamma"]
    for tenant in tenants:
        publish(tmp_path, tenant=tenant)
    loader = _loader(tmp_path)
    loader._max_size = 2

    loader.load_domain("acme")
    loader.load_domain("beta")
    loader.load_domain("acme")  # beta is now the least recently used
    loader.load_domain("gamma")
    assert list(loader._documents) == ["acme", "gamma"]

    parses = Calls(monkeypatch, "_bounded_yaml")
    assert loader.load_domain("beta").domain.id == "beta"  # evicted: parsed again
    assert parses.count == 1
    assert len(loader._documents) == 2

    for size in (0, -1):
        loader._max_size = size
        assert loader.load_domain("acme").domain.id == "acme"
        assert not loader._documents


# ── A caller cannot corrupt what is reused ───────────────────────────────────


@pytest.mark.usefixtures("reuse_on")
def test_mutating_a_returned_spec_does_not_change_later_loads(tmp_path: Path) -> None:
    publish(tmp_path)
    loader = _loader(tmp_path)
    pristine = loader.load_domain(TENANT).model_dump(mode="json")

    for _ in range(2):  # once after the parsing load, once after a reusing load
        spec = loader.load_domain(TENANT)
        spec.domain.name = "poisoned"
        spec.ontology.nodes.clear()
        spec.matchentities.candidate.clear()
        spec.queryschema.matchdirections.append("poisoned")
        spec.gates.append("poisoned")  # type: ignore[arg-type]
        later = loader.load_domain(TENANT)
        assert later is not spec
        assert later.model_dump(mode="json") == pristine


@pytest.mark.usefixtures("reuse_on")
def test_corrupting_the_document_handed_to_validation_does_not_change_later_loads(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Whatever validation receives is a private copy: emptying it leaves the kept parse intact."""
    publish(tmp_path)
    loader = _loader(tmp_path)
    handed: list[Any] = []  # kept alive, so their identities stay distinct

    class Corrupting(owner.DomainSpec):
        @classmethod
        def model_validate(cls, obj: Any, *args: Any, **kwargs: Any) -> owner.DomainSpec:
            spec = owner_domain_spec.model_validate(obj, *args, **kwargs)
            handed.append(obj)
            for value in obj.values():
                if isinstance(value, dict | list):
                    value.clear()
            obj.clear()
            return spec

    owner_domain_spec = owner.DomainSpec
    pristine = loader.load_domain(TENANT).model_dump(mode="json")
    monkeypatch.setattr(owner, "DomainSpec", Corrupting)

    dumps = [loader.load_domain(TENANT).model_dump(mode="json") for _ in range(LOADS)]

    assert dumps == [pristine] * LOADS
    assert len({id(document) for document in handed}) == LOADS  # a different document on every load
    kept = loader._documents[TENANT][1]
    assert all(document is not kept for document in handed)
    assert kept  # the kept parse was never emptied


# ── The other entry points follow the same policy ────────────────────────────


@pytest.mark.usefixtures("reuse_on")
async def test_async_loads_and_listings_reuse_and_recheck(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    published = publish(tmp_path)
    loader = _loader(tmp_path)
    parses = Calls(monkeypatch, "_bounded_yaml")
    reads = Calls(monkeypatch, "read_native_file")

    await loader.load_domain_async(TENANT)
    await loader.load_domain_async(TENANT)
    assert loader.list_domains() == [TENANT]
    assert [revision["sha256"] for revision in loader.list_domain_revisions()] == [published["sha256"]]
    assert parses.count == 1
    assert reads.count == FILES_PER_LOAD * 4

    spec_path = _revision(tmp_path, published["sha256"]) / "spec.yaml"
    spec_path.chmod(0o644)
    spec_path.write_bytes(b"tampered")
    with pytest.raises(owner.DomainSpecError):
        await loader.load_domain_async(TENANT)
    assert loader.list_domains() == []
    assert not loader._documents


@pytest.mark.usefixtures("reuse_on")
def test_concurrent_loads_agree_and_stay_bounded(tmp_path: Path) -> None:
    """``load_domain_async`` runs loads on threads: concurrent loads all admit the same spec."""
    from concurrent.futures import ThreadPoolExecutor

    publish(tmp_path)
    publish(tmp_path, tenant="beta")
    loader = _loader(tmp_path)
    loader._max_size = 1  # every commit also evicts the other tenant
    expected = {tenant: loader.load_domain(tenant).model_dump(mode="json") for tenant in (TENANT, "beta")}

    def load(index: int) -> tuple[str, dict[str, Any]]:
        tenant = (TENANT, "beta")[index % 2]
        return tenant, loader.load_domain(tenant).model_dump(mode="json")

    with ThreadPoolExecutor(max_workers=8) as pool:
        results = list(pool.map(load, range(64)))

    assert all(dump == expected[tenant] for tenant, dump in results)
    assert len(loader._documents) <= 1


@pytest.mark.usefixtures("reuse_on")
def test_invalidate_drops_the_kept_parse(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    publish(tmp_path)
    publish(tmp_path, tenant="beta")
    loader = _loader(tmp_path)
    loader.load_domain(TENANT)
    loader.load_domain("beta")
    parses = Calls(monkeypatch, "_bounded_yaml")

    loader.invalidate(TENANT)
    assert set(loader._documents) == {"beta"}
    loader.load_domain(TENANT)
    assert parses.count == 1

    loader.invalidate()
    assert not loader._documents
    loader.load_domain(TENANT)
    loader.load_domain("beta")
    assert parses.count == 3


@pytest.mark.usefixtures("reuse_on")
def test_the_operator_admission_surface_never_reuses(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Publisher, rollback and CLI call the module functions: they parse every time, flag or not."""
    published = publish(tmp_path)
    data = (_revision(tmp_path, published["sha256"]) / "spec.yaml").read_bytes()
    _loader(tmp_path).load_domain(TENANT)
    parses = Calls(monkeypatch, "_bounded_yaml")

    for _ in range(2):
        owner.load_native_revision(tmp_path / "store", TENANT, published["sha256"])
        owner.validate_native_bytes(data, TENANT, complete=True, require_reviewed=True)
    assert parses.count == 4


def test_plain_layout_is_untouched_by_the_flag(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Outside receipt mode the flag does nothing: the legacy cache still serves the spec."""
    monkeypatch.setattr(owner.settings, "domain_pack_receipts_enabled", False)
    monkeypatch.setattr(owner.settings, "l9_env", "dev")
    monkeypatch.setattr(owner.settings, FLAG, True)
    root = tmp_path / "plain"
    (root / TENANT).mkdir(parents=True)
    (root / TENANT / "spec.yaml").write_bytes(draft("1.0.0"))
    loader = owner.DomainPackLoader(str(root))
    parses = Calls(monkeypatch, "_bounded_yaml")

    first = loader.load_domain(TENANT)
    assert loader.load_domain(TENANT) is first
    assert parses.count == 1
    assert not loader._documents
