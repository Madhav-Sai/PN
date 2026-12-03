from types import SimpleNamespace
from uuid import uuid4

import pytest

from packages.database import redactions


@pytest.mark.parametrize("length", [32, 4100])
def test_preview_masks_whole_runs_before_applying_display_limit(monkeypatch, length):
    placeholder = "X" * length
    text = "row\n" + placeholder + "\n" + "text " * 12
    artifact_id = uuid4()
    derivative_id = uuid4()
    report = {
        "ambiguous": True,
        "hits": [{"action": "flagged", "kind": "high_entropy_string"}],
    }
    monkeypatch.setattr(redactions, "PREVIEW_CHARACTERS", 25)
    monkeypatch.setattr(redactions, "get_artifact", lambda *_: None)
    monkeypatch.setattr(
        redactions,
        "_existing",
        lambda *_: SimpleNamespace(derived_artifact_id=derivative_id, details=report),
    )
    monkeypatch.setattr(redactions, "read_artifact", lambda *_: (None, text.encode()))

    preview = redactions.restricted_preview(None, None, artifact_id)
    assert preview is not None
    assert preview.truncated and preview.ambiguous
    assert preview.content.startswith("row\n[FLAGGED:review]")
    assert "X" not in preview.content
    assert len(preview.content) == 25
