import sys, os
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "../../.."))

import pytest

@pytest.fixture
def tmp_db(tmp_path):
    return str(tmp_path / "test.db")

@pytest.fixture
def tmp_output(tmp_path):
    out = tmp_path / "recordings"
    out.mkdir()
    return str(out)
