import json
import shutil
from pathlib import Path

import pytest

from packages.domain.knowledge import ManifestError, chunk_markdown, load_manifest

FIXTURE = Path(__file__).resolve().parents[1] / "fixtures/knowledge/v1"


def test_manifest_documents_verify_and_chunk_with_heading_anchors():
    documents = {
        d.entry.source_name: d for d in load_manifest(FIXTURE / "manifest.json")
    }
    tls = documents["pn-ref-tls-review"]
    assert [c.anchor for c in tls.chunks] == [
        "tls-configuration-review",
        "tls-configuration-review.protocol-versions",
        "tls-configuration-review.cipher-suites",
        "tls-configuration-review.evidence-required",
    ]
    assert all(len(c.sha256) == 64 for c in tls.chunks)
    assert tls.entry.source_url is None and tls.entry.license


def test_anchors_are_stable_when_other_sections_change():
    original = "# Guide\n\n## Alpha\nA\n\n## Beta\nB\n"
    edited = "# Guide\n\n## New first\nN\n\n## Alpha\nA changed\n\n## Beta\nB\n"
    before = {c.anchor for c in chunk_markdown(original)}
    after = {c.anchor for c in chunk_markdown(edited)}
    assert before <= after
    assert after - before == {"guide.new-first"}


def test_duplicates_html_and_long_sections():
    chunks = chunk_markdown(
        "# A\n<script>alert(1)</script>x\n## B\n1\n## B\n2\n## C\n" + "z" * 13000
    )
    anchors = [c.anchor for c in chunks]
    assert anchors[:3] == ["a", "a.b", "a.b-2"]
    assert "a.c" in anchors and "a.c.part2" in anchors and "a.c.part3" in anchors
    assert all("<script>" not in c.text for c in chunks)
    assert chunk_markdown(chunk_markdown.__doc__ or "") == chunk_markdown(
        chunk_markdown.__doc__ or ""
    )


def copy_fixture(tmp_path):
    target = tmp_path / "v1"
    shutil.copytree(FIXTURE, target)
    return target


def test_tampered_or_url_only_or_escaping_entries_are_refused(tmp_path):
    root = copy_fixture(tmp_path)
    (root / "documents/tls-review.md").write_text("# Changed\n")
    with pytest.raises(ManifestError, match="checksum"):
        load_manifest(root / "manifest.json")

    root = copy_fixture(tmp_path / "b")
    manifest = json.loads((root / "manifest.json").read_text())
    manifest["documents"][0]["path"] = "documents/../../outside.md"
    (root / "manifest.json").write_text(json.dumps(manifest))
    (tmp_path / "b" / "outside.md").write_text("x")
    with pytest.raises(ManifestError, match="escapes"):
        load_manifest(root / "manifest.json")

    root = copy_fixture(tmp_path / "c")
    manifest = json.loads((root / "manifest.json").read_text())
    del manifest["documents"][0]["path"]
    manifest["documents"][0]["source_url"] = "https://attacker.example.test/payload.md"
    (root / "manifest.json").write_text(json.dumps(manifest))
    with pytest.raises(ManifestError):
        load_manifest(root / "manifest.json")
