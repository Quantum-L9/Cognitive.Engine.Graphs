import pytest
from engine.config.settings import settings

@pytest.fixture(autouse=True)
def _unparked_and_enabled(monkeypatch):
    """Explicit un-park + KGE on, as the repository's own mechanism tests do. Never set in production."""
    monkeypatch.setattr(settings, "parked_subsystems_enabled", True)
    monkeypatch.setattr(settings, "kge_enabled", True)
    monkeypatch.setattr(settings, "kge_confidence_threshold", 0.3)
