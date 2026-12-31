"""Без ID собственной презентации сценарий не должен открывать чужой документ."""

import pytest

from tests.ui.test_editor_font_embedding_tooltip import mixed_font_editor


def test_mixed_font_editor_requires_owned_document_id(monkeypatch):
    monkeypatch.delenv('QA_MIXED_FONT_PRESENTATION_ID', raising=False)
    with pytest.raises(pytest.skip.Exception, match='QA_MIXED_FONT_PRESENTATION_ID'):
        mixed_font_editor.__wrapped__(None, 'http://localhost')
