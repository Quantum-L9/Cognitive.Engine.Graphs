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

Everything is derived from the records in a fixed order, so the same records
always encode to the same bytes, which is what lets a payload hash be checked
by re-encoding the loaded records.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Sequence
from typing import Any

COMPACT_PAYLOAD_ENCODING = "l9.topology-payload-compact/v1"

#: A path is tabled only when its distinct values are fewer than this share of
#: its uses, and only when the table makes the domain smaller.
_TABLE_DISTINCT_RATIO = 0.6

Path = tuple[str, ...]


class CompactPayloadError(ValueError):
    """An encoded payload is malformed; nothing is guessed from it."""


def _flatten(value: Any, prefix: Path, out: list[tuple[Path, Any]]) -> None:
    if isinstance(value, dict) and value:
        for key in sorted(value):
            if not isinstance(key, str):
                raise CompactPayloadError("record keys must be strings")
            _flatten(value[key], (*prefix, key), out)
    else:
        out.append((prefix, value))


def encode_records(records: Sequence[Any]) -> dict[str, Any]:
    """Encode canonical records; ``decode_records`` returns them unchanged."""

    from l9_constellation_topology.run.evidence import canonical_json

    flattened: list[list[tuple[Path, Any]]] = []
    for record in records:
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
            key = canonical_json(value)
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


def decode_records(document: Any) -> list[Any]:
    """Decode an encoded payload, refusing anything that is not exactly well formed."""

    if not isinstance(document, dict) or document.get("encoding") != COMPACT_PAYLOAD_ENCODING:
        raise CompactPayloadError(f"payload is not {COMPACT_PAYLOAD_ENCODING}")
    if set(document) != {"encoding", "paths", "shapes", "tables", "rows"}:
        raise CompactPayloadError("encoded payload has unexpected or missing members")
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
    return records
