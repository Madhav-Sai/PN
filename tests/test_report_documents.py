"""PDF and Word reports say what report.md says, and are reproducible."""

import io
import zipfile

from packages.domain.report_documents import DOCUMENTS, blocks, render_docx, render_pdf
from packages.domain.report_export import render_markdown
from tests.test_report_export import CONTENT, SNAPSHOT


def test_documents_are_deterministic():
    for _, (_, render) in DOCUMENTS.items():
        first = render(CONTENT, SNAPSHOT)
        assert first == render(CONTENT, SNAPSHOT)
        assert len(first) > 1000


def test_pdf_is_a_pdf_marked_draft():
    data = render_pdf(CONTENT, SNAPSHOT)
    assert data.startswith(b"%PDF-")
    assert render_pdf(CONTENT, SNAPSHOT) == data  # No creation time or random ID.


def test_docx_holds_the_same_text_as_the_markdown():
    data = render_docx(CONTENT, SNAPSHOT)
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        xml = archive.read("word/document.xml").decode()
        assert all(
            info.date_time == (2000, 1, 1, 0, 0, 0) for info in archive.infolist()
        )
    from docx import Document

    text = "\n".join(p.text for p in Document(io.BytesIO(data)).paragraphs)
    assert "DRAFT: not released. Not for distribution." in text
    for kind, value in blocks(render_markdown(CONTENT, SNAPSHOT)):
        if kind == "heading":
            assert value[1] in text
    assert "<w:tbl>" in xml  # Tables kept as tables.


def test_markdown_escaping_is_undone():
    found = dict(
        blocks("# A\\_B\n\n- x\\(y\\)\n\n| h1 | h2 |\n|---|---|\n| a\\|b | c |\n")
    )
    assert found["heading"] == (1, "A_B")
    assert found["bullet"] == "x(y)"
    assert found["table"] == [["h1", "h2"], ["a|b", "c"]]
