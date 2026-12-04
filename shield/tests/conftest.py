# Engineered by uncoalesced
import pytest


@pytest.fixture(autouse=True)
def isolated_env(tmp_path, monkeypatch):
    """Fresh memory DB per test; no real keys so nothing touches the network."""
    monkeypatch.setenv("SHIELD_DB", str(tmp_path / "shield.db"))
    for k in ("GEMINI_API_KEY", "GOOGLE_API_KEY", "OPENAI_API_KEY", "NVIDIA_API_KEY", "SHIELD_PROVIDER"):
        monkeypatch.delenv(k, raising=False)
