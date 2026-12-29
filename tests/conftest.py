"""Every test gets its own data dir, so no test can leave a file (for example a Claude cooldown marker) in data/."""
import pytest


@pytest.fixture(autouse=True)
def _isolated_data_dir(tmp_path_factory, monkeypatch):
    monkeypatch.setenv("TFS_DATA_DIR", str(tmp_path_factory.mktemp("tfs-data")))


@pytest.fixture(autouse=True)
def _state_not_pulled(monkeypatch):
    """No test counts as a run that works on the bucket's state because an earlier one pulled."""
    from tfs import state
    monkeypatch.setattr(state, "_pulled", False)
