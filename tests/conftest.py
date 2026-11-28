import pytest


@pytest.fixture(autouse=True)
def isolated_home(tmp_path, monkeypatch):
    monkeypatch.setenv("REALINK_HOME", str(tmp_path / "realink-home"))
    monkeypatch.delenv("REALINK_MEDIANS", raising=False)
    monkeypatch.delenv("REALINK_CJK_FONT", raising=False)
