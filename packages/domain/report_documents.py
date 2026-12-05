"""PDF and Word reports from the reviewed Markdown report.

Both documents are built from `render_markdown`, line by line, so they say exactly
what report.md says. Release QA already checks that text (secrets, placeholders,
references), so these formats carry nothing it has not seen. Only the subset that
`render_markdown` writes is understood: headings, bullet lists, pipe tables and
paragraphs. Output is deterministic: no current time is written into either file.
"""

import io
import re
import zipfile
from collections.abc import Iterator
from datetime import UTC, datetime
from typing import Any

from packages.domain.report_export import render_markdown

ESCAPED = re.compile(r"\\([\\`*_{}\[\]()#+\-.!|>~<])")
FIXED = datetime(2000, 1, 1, tzinfo=UTC)


def _plain(text: str) -> str:
    """Undo report.md's Markdown escaping and inline code marks."""
    return ESCAPED.sub(r"\1", text).replace("`", "").replace("**", "")


def _cells(line: str) -> list[str]:
    """Split a table row on unescaped pipes only ("a\\|b" stays one cell)."""
    inner = line.strip()[1:-1] if line.strip().endswith("|") else line.strip()[1:]
    return [_plain(cell.strip()) for cell in re.split(r"(?<!\\)\|", inner)]


def blocks(markdown: str) -> Iterator[tuple[str, Any]]:
    """("heading", (level, text)), ("bullet", text), ("table", rows) or ("text", text)."""
    lines = markdown.splitlines()
    index = 0
    while index < len(lines):
        line = lines[index]
        if not line.strip():
            index += 1
            continue
        if line.startswith("#"):
            level = len(line) - len(line.lstrip("#"))
            yield "heading", (level, _plain(line[level:].strip()))
        elif line.startswith("- "):
            yield "bullet", _plain(line[2:])
        elif line.startswith("|"):
            rows = []
            while index < len(lines) and lines[index].startswith("|"):
                if not re.fullmatch(r"\|[\s:|-]+\|", lines[index].strip()):
                    rows.append(_cells(lines[index]))
                index += 1
            yield "table", rows
            continue
        else:
            yield "text", _plain(line)
        index += 1


def render_docx(
    content: dict[str, Any],
    snapshot: dict[str, Any],
    release: dict[str, Any] | None = None,
) -> bytes:
    from docx import Document

    document = Document()
    properties = document.core_properties
    properties.title = str(content["engagement"]["name"])
    properties.author = "PN Sentinel"
    properties.created = properties.modified = FIXED.replace(tzinfo=None)
    properties.last_modified_by = "PN Sentinel"
    properties.revision = 1
    for kind, value in blocks(render_markdown(content, snapshot, release)):
        if kind == "heading":
            level, text = value
            document.add_heading(text, level=min(level, 4))
        elif kind == "bullet":
            document.add_paragraph(value, style="List Bullet")
        elif kind == "table":
            table = document.add_table(rows=len(value), cols=len(value[0]))
            table.style = "Table Grid"
            for r, row in enumerate(value):
                for c, cell in enumerate(row):
                    table.cell(r, c).text = cell
                    if r == 0:
                        for run in table.cell(r, c).paragraphs[0].runs:
                            run.bold = True
        else:
            document.add_paragraph(value)
    raw = io.BytesIO()
    document.save(raw)
    return _fixed_zip(raw.getvalue())


def _fixed_zip(data: bytes) -> bytes:
    """Rewrite the .docx archive with fixed entry times, so equal input gives equal
    bytes (python-docx stamps each entry with the current time)."""
    source = zipfile.ZipFile(io.BytesIO(data))
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as target:
        for item in source.infolist():
            info = zipfile.ZipInfo(item.filename, date_time=(2000, 1, 1, 0, 0, 0))
            info.compress_type = zipfile.ZIP_DEFLATED
            info.external_attr = item.external_attr
            target.writestr(info, source.read(item.filename))
    return out.getvalue()


def render_pdf(
    content: dict[str, Any],
    snapshot: dict[str, Any],
    release: dict[str, Any] | None = None,
) -> bytes:
    from xml.sax.saxutils import escape

    from reportlab import rl_config
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import getSampleStyleSheet
    from reportlab.lib.units import mm
    from reportlab.platypus import (
        ListFlowable,
        ListItem,
        Paragraph,
        SimpleDocTemplate,
        Spacer,
        Table,
        TableStyle,
    )

    rl_config.invariant = 1  # No creation time or random ID in the file.
    styles = getSampleStyleSheet()
    body = styles["BodyText"]
    small = styles["BodyText"].clone("small", fontSize=7.5, leading=9)
    story: list[Any] = []
    for kind, value in blocks(render_markdown(content, snapshot, release)):
        if kind == "heading":
            level, text = value
            story.append(Paragraph(escape(text), styles[f"Heading{min(level, 4)}"]))
        elif kind == "bullet":
            story.append(
                ListFlowable(
                    [ListItem(Paragraph(escape(value), body))],
                    bulletType="bullet",
                    leftIndent=10,
                )
            )
        elif kind == "table":
            rows = [[Paragraph(escape(cell), small) for cell in row] for row in value]
            table = Table(rows, repeatRows=1, hAlign="LEFT")
            table.setStyle(
                TableStyle(
                    [
                        ("GRID", (0, 0), (-1, -1), 0.4, colors.grey),
                        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#eeeeee")),
                        ("VALIGN", (0, 0), (-1, -1), "TOP"),
                    ]
                )
            )
            story.append(table)
            story.append(Spacer(1, 3 * mm))
        else:
            story.append(Paragraph(escape(value), body))
    raw = io.BytesIO()
    title = str(content["engagement"]["name"])
    SimpleDocTemplate(
        raw,
        pagesize=A4,
        title=title,
        author="PN Sentinel",
        creator="PN Sentinel",
        leftMargin=18 * mm,
        rightMargin=18 * mm,
        topMargin=18 * mm,
        bottomMargin=18 * mm,
    ).build(story)
    return raw.getvalue()


DOCUMENTS = {
    "report.pdf": ("application/pdf", render_pdf),
    "report.docx": (
        "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        render_docx,
    ),
}
