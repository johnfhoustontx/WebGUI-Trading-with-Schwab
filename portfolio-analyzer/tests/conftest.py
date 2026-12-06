# portfolio-analyzer/tests/conftest.py
import sys, pathlib
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))  # app folder
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[2]))  # repo root

import pytest  # noqa: E402


@pytest.fixture(autouse=True)
def _fresh_account_list():
    """The account list is remembered across PortfolioData instances (audit
    API-07); each test starts without one."""
    from src import data
    data.reset_accounts_cache()
    yield
    data.reset_accounts_cache()
