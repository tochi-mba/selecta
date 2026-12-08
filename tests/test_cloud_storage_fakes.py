"""`FakeS3`: an in-memory R2 for storage tests (test plan 18.4), and the tests that hold it to R2's
rules, so tests built on it can't pass against a fake that is kinder than R2.

It implements the `ObjectClient` protocol and R2's multipart rules: parts of 5 MiB to 5 GiB
except the last, at most 10,000 parts, every part but the last the same size (checked at
completion), `ListParts` in pages, strong consistency (a completed write is readable at once),
and the 5 GiB `CopyObject` limit. Objects can hold real bytes or just a size, so tests can make
multi-gigabyte uploads without allocating them. Failures are injected per operation with
`fail_next`, and every call is recorded in `calls`.

Other test files import `FakeS3`, `Quota` and `Limits` from here.
"""

from __future__ import annotations

import pytest
from support.cloud_storage_fakes import (
    MAX_PART,
    MAX_PARTS,
    MIN_PART,
    FakeS3,
    r2_rule_violation,
    r2_would_accept,
)

from selecta.storage.objects import (
    MAX_COPY_BYTES,
    MiB,
    ObjectTooLarge,
    Part,
    R2Error,
    R2NotFound,
)

# -- the fake follows R2's rules --------------------------------------------------------------


def _start(fake: FakeS3) -> str:
    return fake.create_multipart_upload("sel-staging", "s/x/object")


def _complete(fake: FakeS3, upload_id: str, parts: list[Part]) -> str:
    return fake.complete_multipart_upload("sel-staging", "s/x/object", upload_id, parts)


def test_the_fake_completes_equal_parts_and_a_smaller_last_one():
    fake = FakeS3()
    upload = _start(fake)
    parts = fake.upload_sizes(upload, [8 * MiB, 8 * MiB, 1])
    _complete(fake, upload, parts)
    # Strongly consistent: readable at once, and the multipart upload is gone.
    assert fake.head_object("sel-staging", "s/x/object").size == 16 * MiB + 1
    assert upload not in fake.uploads


@pytest.mark.parametrize(
    ("sizes", "code"),
    [
        ([8 * MiB, 7 * MiB, 1], "InvalidPart"),
        ([4 * MiB, 4 * MiB], "EntityTooSmall"),
        ([8 * MiB, 9 * MiB], "InvalidPart"),
    ],
    ids=["unequal-middle", "under-5-mib", "last-larger"],
)
def test_the_fake_refuses_what_r2_refuses(sizes, code):
    fake = FakeS3()
    upload = _start(fake)
    parts = fake.upload_sizes(upload, sizes)
    with pytest.raises(R2Error) as caught:
        _complete(fake, upload, parts)
    assert caught.value.code == code


def test_the_fake_refuses_parts_out_of_order_or_unknown():
    fake = FakeS3()
    upload = _start(fake)
    parts = fake.upload_sizes(upload, [8 * MiB, 8 * MiB])
    with pytest.raises(R2Error, match="order"):
        _complete(fake, upload, list(reversed(parts)))
    with pytest.raises(R2Error) as caught:
        _complete(fake, upload, [Part(1, "wrong-etag", 8 * MiB)])
    assert caught.value.code == "InvalidPart"
    with pytest.raises(R2Error, match="no parts"):
        _complete(fake, upload, [])


def test_the_fake_allows_at_most_10000_parts_of_at_most_5_gib():
    fake = FakeS3()
    upload = _start(fake)
    with pytest.raises(R2Error):
        fake.upload_part(upload, MAX_PARTS + 1, 1)
    with pytest.raises(R2Error):
        fake.upload_part(upload, 1, MAX_PART + 1)
    too_many = [Part(n, f"e{n}", MIN_PART) for n in range(1, MAX_PARTS + 2)]
    with pytest.raises(R2Error, match="too many"):
        r2_rule_violation(too_many, {p.number: p for p in too_many})
    assert not r2_would_accept([Part(1, "e", MAX_PART + 1)])
    assert r2_would_accept([Part(1, "e", MAX_PART)])


def test_the_fake_lists_parts_in_pages():
    fake = FakeS3(list_page_size=3)
    upload = _start(fake)
    fake.upload_sizes(upload, [MIN_PART] * 7)
    assert [p.number for p in fake.list_parts("sel-staging", "s/x/object", upload)] == list(
        range(1, 8)
    )
    assert fake.pages_read == 3


def test_the_fake_forgets_aborted_uploads():
    fake = FakeS3()
    upload = _start(fake)
    fake.abort_multipart_upload("sel-staging", "s/x/object", upload)
    with pytest.raises(R2NotFound):
        fake.list_parts("sel-staging", "s/x/object", upload)
    with pytest.raises(R2NotFound):
        fake.upload_part(upload, 1, 1)


def test_the_fake_copies_at_most_5_gib():
    fake = FakeS3()
    fake.put_size("sel-staging", "s/a/object", MAX_COPY_BYTES + 1)
    with pytest.raises(ObjectTooLarge):
        fake.copy_object("sel-staging", "s/a/object", "sel-originals", "w/w/a/a")
    fake.put_size("sel-staging", "s/b/object", MAX_COPY_BYTES, sha256="x")
    fake.copy_object("sel-staging", "s/b/object", "sel-originals", "w/w/a/b")
    assert fake.head_object("sel-originals", "w/w/a/b").metadata == {"sha256": "x"}


def test_the_fake_injects_failures_once_each():
    fake = FakeS3()
    fake.fail_next("head_object", R2Error("down", status=503), times=2)
    for _ in range(2):
        with pytest.raises(R2Error):
            fake.head_object("b", "k")
    with pytest.raises(R2NotFound):
        fake.head_object("b", "k")
    assert fake.count("head_object") == 3


def test_the_fake_keeps_bytes_for_small_uploads(tmp_path):
    fake = FakeS3()
    upload = _start(fake)
    fake.upload_part(upload, 1, data=b"hello ")
    fake.upload_part(upload, 2, data=b"r2")
    parts = fake.list_parts("sel-staging", "s/x/object", upload)
    # Not valid on R2 (the first part is under 5 MiB), so check the bytes path directly.
    fake.uploads[upload].parts = {p.number: p for p in parts}
    with pytest.raises(R2Error):
        _complete(fake, upload, parts)
    upload = _start(fake)
    fake.upload_part(upload, 1, data=b"hello r2")
    _complete(fake, upload, fake.list_parts("sel-staging", "s/x/object", upload))
    fake.get_object("sel-staging", "s/x/object", tmp_path / "out")
    assert (tmp_path / "out").read_bytes() == b"hello r2"
