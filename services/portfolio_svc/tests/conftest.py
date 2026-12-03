# services/portfolio_svc/tests/conftest.py
import pytest


@pytest.fixture(autouse=True)
def prior_closes_file(tmp_path, monkeypatch):
    """Every test's remembered option closes are its own temp file: a day P/L
    rebuild during the session writes them, and no test may write into
    portfolio-analyzer/data/."""
    from services.portfolio_svc import prior_closes
    path = tmp_path / "prior_closes.json"
    monkeypatch.setattr(prior_closes, "memory_path", lambda: path)
    return path
