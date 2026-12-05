import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from api import tenant_config
from api.main import app


@pytest.fixture(autouse=True)
def _reset_api_state():
    app.state.limiter.reset()
    tenant_config.load_tenant_config.cache_clear()
    yield
    app.state.limiter.reset()
    tenant_config.load_tenant_config.cache_clear()
