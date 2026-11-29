"""Local Lucy's tool text, pinned, and proof that the core left local Lucy as it was.

The hashes below were computed when the core was written. A later change that moves local Lucy
onto the core must leave them alone: the same description and the same schema, to the character.
A change that means to alter what the model is shown updates them on purpose.
"""

from __future__ import annotations

import hashlib
import json

import pytest
from weftai.adapter.bind import bind_tool

from selecta.lucy import policy, tools
from selecta.lucy.core import text_hash

GOLDEN = {
    "anthropic": (10_264, 33_445,
                  "edce64d51afded8c2a8819fe9883f751330c8067c5a6a8bbdac03f6ee07db46d"),
    "loose": (10_264, 2_013,
              "2ccef3ddc920c8dfbcb2e036bd564e017200ac585d4daabac751d9a888807a02"),
}
"""Per dialect: description length, length of json.dumps(schema), and the text hash."""


@pytest.mark.parametrize("dialect", sorted(GOLDEN))
def test_local_lucys_bound_tool_is_what_it_was(dialect):
    bound = bind_tool(
        tools.runtime(),
        {"name": "selecta", "allowWrites": True, "dialect": dialect, "strict": False},
        {"ctx": None, "sessionId": "golden"},
    )
    description, schema = bound["description"], bound["schema"]
    assert (len(description), len(json.dumps(schema)), text_hash(description, schema)) \
        == GOLDEN[dialect]
    assert len(tools.runtime().registry.operations) == 50


def test_the_hash_is_of_the_description_a_newline_and_the_canonical_schema():
    schema = {"b": [1, {"z": None, "a": "é"}], "a": True}
    canonical = '{"a":true,"b":[1,{"a":"é","z":null}]}'
    assert text_hash("words", schema) == hashlib.sha256(
        f"words\n{canonical}".encode()).hexdigest()
    assert text_hash("words", schema) == text_hash("words", {"a": True, "b": schema["b"]})
    assert text_hash("words", schema) != text_hash("word", schema)


def test_audit_without_a_tier_map_still_reads_local_lucys_and_with_one_reads_only_that():
    operations = list(tools.runtime().registry.operations)
    assert policy.audit(operations) == []
    own = {operation.name: policy.tier_of(operation.name) for operation in operations}
    assert policy.audit(operations, own) == []
    assert policy.audit(operations[:2], {}) == [
        f"{operation.name} has no permission tier." for operation in operations[:2]]
    wrong = {**own, "tracks.search": "propose", "memory.remember": "read"}
    assert policy.audit(operations, wrong) == [
        "tracks.search changes state but declares itself a read.",
        "memory.remember is read-tier but declares writes.",
    ]
