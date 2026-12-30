"""Compact on-disk encoding of a topology payload domain (Topology Packet 1.3.0).

A payload domain is a list of records, and most records of one domain repeat the
same keys and many of the same values: every evidence row names the same
producer, a handful of confidence blocks, one source revision. Written as plain
canonical JSON, that repetition was most of a packet, and Cursor-Governance's
exceeded the 268 MB bundle limit (campaign mtp-v2, lane L-27).

This module changes the encoding on disk, never the records. ``decode_records``
returns exactly the list ``encode_records`` was given, so every reader, which
reads records through the loader, sees what it saw before.

The encoding:

- ``paths``: each distinct key path, a list of keys. A record is flattened into
  (path, value) pairs by descending only into non-empty objects; a list, an
  empty object and every scalar is one value. The empty path stands for a
  record that is not a non-empty object.
- ``shapes``: each distinct tuple of path indices, in the order a record's
  flattened pairs are met (keys sorted).
- ``tables``: aligned with ``paths``. ``null``, or the distinct values of that
  path, most used first, when listing them once is smaller than repeating them.
- ``rows``: one per record, ``[shape, cell, ...]``; a cell is the value itself,
  or its index in that path's table.
- ``derived``: top-level keys left out of a record because the loader derives
  them from the rest of it (an id that is a digest of its own record). A record
  whose stored value differs from the derivation keeps it, so nothing is lost
  if a derivation and a record disagree.
- ``references``: top-level keys whose list items name records of another
  domain; an item found there is written as that record's row number.
- ``records_digest``: the hash of the expanded records' canonical JSON, the
  exact bytes Topology Packet 1.2.0 wrote for the domain. The loader checks it,
  which proves every derivation and reference gave back exactly those records.

Everything is derived from the records in a fixed order, so the same records
always encode to the same bytes, which is what lets a payload hash be checked
by re-encoding the loaded records.

This module imports the standard library only, so a reader outside Topology
(Cognitive.Engine.Graphs) can vendor this one file unchanged. Its derivations
and hashing are frozen with the encoding id (ADR-0074): changing any of them
needs a new id, or every stored 1.3.0 packet would stop loading.
``tests/test_compact_payload.py`` ties them to ``run.evidence.stable_id`` and
``make_evidence_record`` and loads a committed 1.3.0 golden bundle.
"""

from __future__ import annotations

import hashlib
import json
from collections import Counter
from collections.abc import Callable, Mapping, Sequence
from typing import Any

COMPACT_PAYLOAD_ENCODING = "l9.topology-payload-compact/v1"

#: The fields ``run.evidence.semantic_hash`` removes at any depth, frozen here.
VOLATILE_FIELDS = frozenset(
    {
        "created_at",
        "checked_at",
        "generated_at",
        "committed_at",
        "frozen_at",
        "run_id",
        "stage_id",
        "trace_id",
        "workflow_id",
        "artifact_hash",
        "semantic_hash",
        "packet_id",
        "receipt_id",
    }
)


def plain_json_bytes(value: Any) -> bytes:
    """Canonical JSON bytes of data that is already plain JSON."""

    return json.dumps(
        value, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False
    ).encode("utf-8")


def sha256_bytes(value: bytes) -> str:
    return "sha256:" + hashlib.sha256(value).hexdigest()


def plain_semantic_hash(value: Any) -> str:
    """``run.evidence.semantic_hash`` of plain JSON data, with its default fields."""

    def strip(item: Any) -> Any:
        if isinstance(item, dict):
            return {key: strip(entry) for key, entry in item.items() if key not in VOLATILE_FIELDS}
        if isinstance(item, list):
            return [strip(entry) for entry in item]
        return item

    return sha256_bytes(plain_json_bytes(strip(value)))


def plain_stable_id(prefix: str, value: Any) -> str:
    """``run.evidence.stable_id`` of plain JSON data."""

    return f"{prefix}:{plain_semantic_hash(value).removeprefix('sha256:')}"


#: A path is tabled only when its distinct values are fewer than this share of
#: its uses, and only when the table makes the domain smaller.
_TABLE_DISTINCT_RATIO = 0.6

Path = tuple[str, ...]

#: A derivation computes one top-level key of a record from the record without
#: that key and from the domains decoded before it.
Derivation = Callable[[Mapping[str, Any], "DecodeContext"], Any]

_MEMBERS = frozenset(
    {"encoding", "paths", "shapes", "tables", "rows", "derived", "references", "records_digest"}
)


class DecodeContext:
    """Domains already decoded, by name, for references and derivations."""

    def __init__(self) -> None:
        self.domains: dict[str, list[Any]] = {}
        self._ids: dict[tuple[str, str], list[str]] = {}
        self._by_id: dict[tuple[str, str], dict[str, Any]] = {}
        self._rows: dict[tuple[str, str], dict[str, int]] = {}

    def add(self, name: str, records: list[Any]) -> None:
        self.domains[name] = records

    def ids(self, domain: str, key: str) -> list[str]:
        if (domain, key) not in self._ids:
            self._ids[domain, key] = [
                record[key] for record in self.domains.get(domain, ()) if isinstance(record, dict)
            ]
        return self._ids[domain, key]

    def rows(self, domain: str, key: str) -> dict[str, int]:
        if (domain, key) not in self._rows:
            self._rows[domain, key] = {
                identifier: row for row, identifier in enumerate(self.ids(domain, key))
            }
        return self._rows[domain, key]

    def by_id(self, domain: str, key: str) -> dict[str, Any]:
        if (domain, key) not in self._by_id:
            self._by_id[domain, key] = {
                record[key]: record
                for record in self.domains.get(domain, ())
                if isinstance(record, dict) and key in record
            }
        return self._by_id[domain, key]


class CompactPayloadError(ValueError):
    """An encoded payload is malformed; nothing is guessed from it."""


def _key(value: Any) -> str:
    return json.dumps(
        value, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False
    )


def records_digest(records: Sequence[Any]) -> str:
    """The hash of a domain's canonical 1.2.0 payload bytes."""

    return sha256_bytes(plain_json_bytes(list(records)) + b"\n")


def _flatten(value: Any, prefix: Path, out: list[tuple[Path, Any]]) -> None:
    if isinstance(value, dict) and value:
        for key in sorted(value):
            if not isinstance(key, str):
                raise CompactPayloadError("record keys must be strings")
            _flatten(value[key], (*prefix, key), out)
    else:
        out.append((prefix, value))


def encode_records(
    records: Sequence[Any],
    *,
    derivations: Mapping[str, Derivation] | None = None,
    references: Mapping[str, tuple[str, str]] | None = None,
    context: DecodeContext | None = None,
) -> dict[str, Any]:
    """Encode canonical records; ``decode_records`` returns them unchanged.

    ``derivations`` names keys the decoder recomputes; one is used only when
    every record is an object carrying that key. ``references`` maps a key to
    the (domain, id key) its items name; ``context`` holds that domain.
    """

    context = context if context is not None else DecodeContext()
    digest = records_digest(records)
    objects = all(isinstance(record, dict) for record in records)
    derived = sorted(
        key
        for key in (derivations or {})
        if objects and records and all(key in record for record in records)
    )
    linked = sorted(key for key in (references or {}) if objects and records)
    prepared: list[Any] = []
    for record in records:
        if not derived and not linked:
            prepared.append(record)
            continue
        item = dict(record)
        for key in derived:
            rest = {name: value for name, value in record.items() if name != key}
            if (derivations or {})[key](rest, context) == record[key]:
                del item[key]
        for key in linked:
            value = item.get(key)
            if not isinstance(value, list):
                continue
            if any(not isinstance(entry, str) for entry in value):
                raise CompactPayloadError(f"a referencing key {key!r} holds a non-id item")
            domain, id_key = (references or {})[key]
            row_of = context.rows(domain, id_key)
            item[key] = [row_of.get(entry, entry) for entry in value]
        prepared.append(item)

    flattened: list[list[tuple[Path, Any]]] = []
    for record in prepared:
        pairs: list[tuple[Path, Any]] = []
        _flatten(record, (), pairs)
        flattened.append(pairs)

    path_index: dict[Path, int] = {}
    uses: dict[int, Counter[str]] = {}
    first_value: dict[int, dict[str, Any]] = {}
    keyed: list[list[str]] = []
    for pairs in flattened:
        keys: list[str] = []
        for path, value in pairs:
            index = path_index.setdefault(path, len(path_index))
            key = _key(value)
            keys.append(key)
            uses.setdefault(index, Counter())[key] += 1
            first_value.setdefault(index, {}).setdefault(key, value)
        keyed.append(keys)

    tables: list[list[Any] | None] = []
    table_index: list[dict[str, int] | None] = []
    for index in range(len(path_index)):
        counts = uses[index]
        total = sum(counts.values())
        positions: dict[str, int] | None = None
        if len(counts) < _TABLE_DISTINCT_RATIO * total:
            ordered = sorted(counts, key=lambda key: (-counts[key], key))
            candidate = {key: position for position, key in enumerate(ordered)}
            plain = sum(len(key.encode("utf-8")) * counts[key] for key in ordered)
            tabled = sum(
                len(key.encode("utf-8")) + 1 + len(str(candidate[key])) * counts[key]
                for key in ordered
            )
            if tabled < plain:
                positions = candidate
        if positions is None:
            tables.append(None)
        else:
            tables.append([first_value[index][key] for key in positions])
        table_index.append(positions)

    shape_index: dict[tuple[int, ...], int] = {}
    rows: list[list[Any]] = []
    for pairs, keys in zip(flattened, keyed, strict=True):
        indices = tuple(path_index[path] for path, _ in pairs)
        row: list[Any] = [shape_index.setdefault(indices, len(shape_index))]
        for (_, value), key, index in zip(pairs, keys, indices, strict=True):
            positions = table_index[index]
            row.append(value if positions is None else positions[key])
        rows.append(row)

    return {
        "encoding": COMPACT_PAYLOAD_ENCODING,
        "paths": [list(path) for path in path_index],
        "shapes": [list(shape) for shape in shape_index],
        "tables": tables,
        "rows": rows,
        "derived": derived,
        "references": {key: list((references or {})[key]) for key in linked},
        "records_digest": digest,
    }


def _is_index(value: Any, bound: int) -> bool:
    return isinstance(value, int) and not isinstance(value, bool) and 0 <= value < bound


def _cell(tables: list[Any], index: int, cell: Any) -> Any:
    table = tables[index]
    if table is None:
        return cell
    if not _is_index(cell, len(table)):
        raise CompactPayloadError("a tabled cell is an index into its table")
    return table[cell]


def _set(record: dict[str, Any], path: list[str], value: Any) -> None:
    node = record
    for key in path[:-1]:
        child = node.setdefault(key, {})
        if not isinstance(child, dict):
            raise CompactPayloadError("an encoded path runs through a value")
        node = child
    if path[-1] in node:
        raise CompactPayloadError("an encoded shape names one path twice")
    node[path[-1]] = value


def decode_records(
    document: Any,
    *,
    derivations: Mapping[str, Derivation] | None = None,
    context: DecodeContext | None = None,
) -> list[Any]:
    """Decode an encoded payload, refusing anything that is not exactly well formed.

    The decoded records must hash to the document's ``records_digest``. Records
    share the list and object values a table holds: read them, never change
    them in place, and copy a record before editing it.
    """

    if not isinstance(document, dict) or document.get("encoding") != COMPACT_PAYLOAD_ENCODING:
        raise CompactPayloadError(f"payload is not {COMPACT_PAYLOAD_ENCODING}")
    if set(document) != _MEMBERS:
        raise CompactPayloadError("encoded payload has unexpected or missing members")
    context = context if context is not None else DecodeContext()
    derived, references, digest = (
        document["derived"],
        document["references"],
        document["records_digest"],
    )
    if not isinstance(derived, list) or not all(
        isinstance(key, str) and key in (derivations or {}) for key in derived
    ):
        raise CompactPayloadError("an encoded payload derives a key this reader cannot derive")
    if not isinstance(references, dict) or not all(
        isinstance(target, list)
        and len(target) == 2
        and all(isinstance(part, str) for part in target)
        for target in references.values()
    ):
        raise CompactPayloadError("encoded references name a (domain, id key) pair")
    if not isinstance(digest, str):
        raise CompactPayloadError("an encoded payload carries its records digest")
    paths, shapes, tables, rows = (
        document["paths"],
        document["shapes"],
        document["tables"],
        document["rows"],
    )
    if not all(isinstance(item, list) for item in (paths, shapes, tables, rows)):
        raise CompactPayloadError("encoded payload members must be lists")
    if len(tables) != len(paths):
        raise CompactPayloadError("encoded payload has one table slot per path")
    for path in paths:
        if not isinstance(path, list) or not all(isinstance(key, str) for key in path):
            raise CompactPayloadError("an encoded path is a list of keys")
    for table in tables:
        if table is not None and not isinstance(table, list):
            raise CompactPayloadError("an encoded table is null or a list")
    for shape in shapes:
        if (
            not isinstance(shape, list)
            or not shape
            or not all(_is_index(index, len(paths)) for index in shape)
        ):
            raise CompactPayloadError("an encoded shape names paths by index")
        if len(shape) > 1 and any(not paths[index] for index in shape):
            raise CompactPayloadError("the empty path stands for a whole record")

    records: list[Any] = []
    for row in rows:
        if not isinstance(row, list) or not row or not _is_index(row[0], len(shapes)):
            raise CompactPayloadError("an encoded row starts with a shape index")
        shape = shapes[row[0]]
        if len(row) != len(shape) + 1:
            raise CompactPayloadError("an encoded row has one cell per path of its shape")
        if not paths[shape[0]]:
            records.append(_cell(tables, shape[0], row[1]))
            continue
        record: dict[str, Any] = {}
        for index, cell in zip(shape, row[1:], strict=True):
            _set(record, paths[index], _cell(tables, index, cell))
        records.append(record)

    for key, (domain, id_key) in references.items():
        identifiers = context.ids(domain, id_key)
        for record in records:
            value = record.get(key) if isinstance(record, dict) else None
            if not isinstance(value, list):
                continue
            resolved: list[Any] = []
            for entry in value:
                if isinstance(entry, int) and not isinstance(entry, bool):
                    if not 0 <= entry < len(identifiers):
                        raise CompactPayloadError(f"a {key!r} row number is out of range")
                    resolved.append(identifiers[entry])
                else:
                    resolved.append(entry)
            record[key] = resolved
    for key in derived:
        derive = (derivations or {})[key]
        for record in records:
            if not isinstance(record, dict):
                raise CompactPayloadError("only an object record has a derived key")
            if key not in record:
                record[key] = derive(record, context)
    if records_digest(records) != digest:
        raise CompactPayloadError("decoded records do not match the payload's records digest")
    return records


# --- Topology Packet 1.3.0 domains -----------------------------------------
#
# Which keys each payload domain derives, and how. Frozen with the encoding id.

#: The fields of an evidence record its ``evidence_id`` is the digest of
#: (``run.evidence.make_evidence_record``): everything but the id itself, the
#: confidence and the creation time.
EVIDENCE_IDENTITY_FIELDS = (
    "subject_id",
    "field",
    "stage",
    "evidence_class",
    "source_type",
    "source_ref",
    "value",
    "producer",
    "producer_version",
)


def _evidence_id(record: Mapping[str, Any], _: DecodeContext) -> str:
    return plain_stable_id("evidence", {key: record.get(key) for key in EVIDENCE_IDENTITY_FIELDS})


def _claim_id(record: Mapping[str, Any], _: DecodeContext) -> str:
    # ``stages.reconcile_assertions._claim_id``.
    return plain_stable_id(
        "claim",
        {
            "subject_id": record.get("subject_id"),
            "predicate": record.get("predicate"),
            "object": record.get("object"),
        },
    )


def _source_assertion_ids(record: Mapping[str, Any], context: DecodeContext) -> list[str]:
    evidence = context.by_id("evidence", "evidence_id")
    found: list[str] = []
    for reference in record.get("evidence_refs") or ():
        value = evidence.get(reference, {}).get("value")
        if isinstance(value, dict) and isinstance(value.get("assertion_id"), str):
            found.append(value["assertion_id"])
    return found


#: Keys of a domain the 1.3.0 encoding leaves out because the loader derives
#: them. A record whose stored value differs from its derivation keeps it.
PAYLOAD_DERIVATIONS: Mapping[str, Mapping[str, Derivation]] = {
    "evidence": {"evidence_id": _evidence_id},
    "semantic_claims": {"claim_id": _claim_id, "source_assertion_ids": _source_assertion_ids},
}

#: Every domain but evidence writes its ``evidence_refs`` as evidence row numbers.
EVIDENCE_REFERENCES: Mapping[str, tuple[str, str]] = {"evidence_refs": ("evidence", "evidence_id")}


def encode_payload(field: str, records: Sequence[Any], context: DecodeContext) -> dict[str, Any]:
    """Encode one 1.3.0 payload domain; ``evidence`` must be encoded first."""

    if field != "evidence" and "evidence" not in context.domains:
        raise CompactPayloadError("the evidence domain is encoded before any other")
    document = encode_records(
        records,
        derivations=PAYLOAD_DERIVATIONS.get(field),
        references=None if field == "evidence" else EVIDENCE_REFERENCES,
        context=context,
    )
    context.add(field, list(records))
    return document


def decode_compact_payload(field: str, document: Any, context: DecodeContext) -> list[Any]:
    """Decode one 1.3.0 payload domain; ``evidence`` must be decoded first.

    A reader decodes every domain of one packet into one ``DecodeContext``.
    """

    if field != "evidence" and "evidence" not in context.domains:
        raise CompactPayloadError("the evidence domain is decoded before any other")
    records = decode_records(document, derivations=PAYLOAD_DERIVATIONS.get(field), context=context)
    context.add(field, records)
    return records
