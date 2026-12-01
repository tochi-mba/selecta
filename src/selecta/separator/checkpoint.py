"""Read the float tensors of a TensorFlow checkpoint without TensorFlow.

Spleeter's pretrained models ship as TensorFlow 1 checkpoints (a tensor bundle: `model.index` and
`model.data-00000-of-00001`). SelectaDJ runs the same network in PyTorch (`spleeter.py`) and
exports it to ONNX for browsers (`tools/spleeter_onnx_export.py`), so it only needs the weights,
not TensorFlow. The bundle format is small and stable:

- `model.index` is a LevelDB-format table. Its 48-byte footer points at an index block, whose
  entries point at data blocks; each block holds prefix-compressed keys and ends with its restart
  array. A key is a tensor's name (the empty key is the bundle header) and its value is a
  `BundleEntryProto`: dtype, shape, shard, offset and size.
- `model.data-*` holds each tensor's raw little-endian bytes at that offset.

Only what Spleeter's checkpoints use is read: one shard, little-endian, float32 tensors (other
dtypes, such as the step counter, are skipped). Anything else is refused rather than guessed.
"""

from __future__ import annotations

import struct
from collections.abc import Iterator, Mapping
from dataclasses import dataclass

import numpy as np

TABLE_MAGIC = 0xDB4775248B80FB57
FOOTER_BYTES = 48
BLOCK_TRAILER_BYTES = 5
DT_FLOAT = 1


class CheckpointError(ValueError):
    """The bytes are not a checkpoint this reader understands."""


@dataclass(frozen=True)
class Entry:
    name: str
    dtype: int
    shape: tuple[int, ...]
    shard: int
    offset: int
    size: int


def _varint(data: bytes, at: int) -> tuple[int, int]:
    value, shift = 0, 0
    while True:
        if at >= len(data):
            raise CheckpointError("A number runs past the end of its block.")
        byte = data[at]
        at += 1
        value |= (byte & 0x7F) << shift
        if not byte & 0x80:
            return value, at
        shift += 7
        if shift > 63:
            raise CheckpointError("A number is too long.")


def _snappy(data: bytes) -> bytes:
    """Snappy's raw format, for a table written with block compression."""
    length, at = _varint(data, 0)
    out = bytearray()
    while at < len(data):
        tag = data[at]
        at += 1
        kind = tag & 3
        if kind == 0:  # literal
            size = tag >> 2
            if size >= 60:
                extra = size - 59
                size = int.from_bytes(data[at:at + extra], "little")
                at += extra
            size += 1
            out += data[at:at + size]
            at += size
            continue
        if kind == 1:
            size = ((tag >> 2) & 7) + 4
            back = ((tag >> 5) << 8) | data[at]
            at += 1
        elif kind == 2:
            size = (tag >> 2) + 1
            back = int.from_bytes(data[at:at + 2], "little")
            at += 2
        else:
            size = (tag >> 2) + 1
            back = int.from_bytes(data[at:at + 4], "little")
            at += 4
        if back <= 0 or back > len(out):
            raise CheckpointError("A compressed block refers outside itself.")
        for _ in range(size):
            out.append(out[-back])
    if len(out) != length:
        raise CheckpointError("A compressed block has the wrong length.")
    return bytes(out)


def _block(table: bytes, offset: int, size: int) -> bytes:
    end = offset + size
    if offset < 0 or end + BLOCK_TRAILER_BYTES > len(table):
        raise CheckpointError("A block lies outside the index file.")
    kind = table[end]
    raw = table[offset:end]
    if kind == 0:
        return raw
    if kind == 1:
        return _snappy(raw)
    raise CheckpointError(f"Unknown block compression {kind}.")


def _entries(block: bytes) -> Iterator[tuple[bytes, bytes]]:
    if len(block) < 4:
        raise CheckpointError("A block is too short.")
    restarts = struct.unpack_from("<I", block, len(block) - 4)[0]
    limit = len(block) - 4 - 4 * restarts
    if limit < 0:
        raise CheckpointError("A block's restart array is too long.")
    at, key = 0, b""
    while at < limit:
        shared, at = _varint(block, at)
        unshared, at = _varint(block, at)
        length, at = _varint(block, at)
        if shared > len(key) or at + unshared + length > limit:
            raise CheckpointError("A block entry is malformed.")
        key = key[:shared] + block[at:at + unshared]
        at += unshared
        yield key, block[at:at + length]
        at += length


def _handle(data: bytes, at: int = 0) -> tuple[int, int, int]:
    offset, at = _varint(data, at)
    size, at = _varint(data, at)
    return offset, size, at


def _fields(data: bytes) -> Iterator[tuple[int, int, int | bytes]]:
    """(field number, wire type, value) for each field of one protobuf message."""
    at = 0
    while at < len(data):
        tag, at = _varint(data, at)
        number, wire = tag >> 3, tag & 7
        if wire == 0:
            value, at = _varint(data, at)
            yield number, wire, value
        elif wire == 1:
            yield number, wire, int.from_bytes(data[at:at + 8], "little")
            at += 8
        elif wire == 2:
            length, at = _varint(data, at)
            yield number, wire, data[at:at + length]
            at += length
        elif wire == 5:
            yield number, wire, int.from_bytes(data[at:at + 4], "little")
            at += 4
        else:
            raise CheckpointError(f"Unknown protobuf wire type {wire}.")


def _shape(data: bytes) -> tuple[int, ...]:
    dims: list[int] = []
    for number, _, value in _fields(data):
        if number == 2 and isinstance(value, bytes):
            size = 0
            for inner, _, inner_value in _fields(value):
                if inner == 1 and isinstance(inner_value, int):
                    size = inner_value
            dims.append(size)
        elif number == 3 and value:
            raise CheckpointError("A tensor has an unknown rank.")
    return tuple(dims)


def _entry(name: str, data: bytes) -> Entry:
    found: dict[int, int | bytes] = {}
    for number, _, value in _fields(data):
        if number == 7:
            raise CheckpointError(f"{name} is stored in slices, which this reader does not read.")
        found[number] = value
    shape = found.get(2, b"")
    return Entry(
        name=name,
        dtype=int(found.get(1, 0)),  # type: ignore[arg-type]
        shape=_shape(shape if isinstance(shape, bytes) else b""),
        shard=int(found.get(3, 0)),  # type: ignore[arg-type]
        offset=int(found.get(4, 0)),  # type: ignore[arg-type]
        size=int(found.get(5, 0)),  # type: ignore[arg-type]
    )


def list_entries(index: bytes) -> dict[str, Entry]:
    """Every tensor the index names, by name."""
    if len(index) < FOOTER_BYTES:
        raise CheckpointError("The index file is too short.")
    footer = index[-FOOTER_BYTES:]
    if struct.unpack_from("<Q", footer, FOOTER_BYTES - 8)[0] != TABLE_MAGIC:
        raise CheckpointError("The index file is not a TensorFlow table.")
    _, _, at = _handle(footer)  # the metaindex block, which bundles leave empty
    index_offset, index_size, _ = _handle(footer, at)
    found: dict[str, Entry] = {}
    for _, handle in _entries(_block(index, index_offset, index_size)):
        offset, size, _ = _handle(handle)
        for key, value in _entries(_block(index, offset, size)):
            if not key:
                for number, _, flag in _fields(value):
                    if number == 2 and flag != 0:
                        raise CheckpointError("The checkpoint is big-endian.")
                    if number == 1 and flag not in (0, 1):
                        raise CheckpointError("The checkpoint is split over several shards.")
                continue
            entry = _entry(key.decode("utf-8"), value)
            found[entry.name] = entry
    return found


def read_tensors(index: bytes, data: bytes) -> dict[str, np.ndarray]:
    """The float32 tensors of a one-shard bundle, by name, as arrays that own their memory."""
    tensors: dict[str, np.ndarray] = {}
    for name, entry in list_entries(index).items():
        if entry.dtype != DT_FLOAT:
            continue
        count = int(np.prod(entry.shape, dtype=np.int64)) if entry.shape else 1
        if entry.shard != 0 or entry.size != 4 * count or entry.offset + entry.size > len(data):
            raise CheckpointError(f"{name} does not fit the data file.")
        raw = np.frombuffer(data, dtype="<f4", count=count, offset=entry.offset)
        tensors[name] = raw.reshape(entry.shape).astype(np.float32, copy=True)
    return tensors


def shapes(tensors: Mapping[str, np.ndarray]) -> dict[str, tuple[int, ...]]:
    return {name: tuple(array.shape) for name, array in tensors.items()}


__all__ = ["CheckpointError", "Entry", "list_entries", "read_tensors", "shapes"]
