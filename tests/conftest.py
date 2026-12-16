import os
import sys
import tempfile

tmp = tempfile.mkdtemp()
os.environ["DATABASE_URL"] = f"sqlite:///{tmp}/test.db"
os.environ["ADMIN_SETUP_TOKEN"] = "test-setup-token"
sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))

import pytest
from fastapi.testclient import TestClient

from app import main


@pytest.fixture()
def client():
    main.limiter.reset()
    return TestClient(main.app, follow_redirects=False)


@pytest.fixture()
def make(client):
    def _make(url="https://example.com/page", **kw):
        r = client.post("/api/links", json={"url": url, **kw})
        assert r.status_code == 201, r.text
        return r.json()
    return _make
