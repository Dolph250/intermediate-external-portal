"""Every test starts with empty server caches (dataset reads, preview rows, map pages)."""
import os
import sys

import pytest
from patching import patch_everywhere  # noqa: E402

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


os.environ.setdefault("PUBLIC_DETAIL_CACHE_SECONDS", "0")
os.environ.setdefault("PUBLIC_SAMPLE_CACHE_SECONDS", "0")


@pytest.fixture(autouse=True)
def _empty_caches(monkeypatch):
    """Tests change a dataset between two calls, so the short dataset/preview caches are off;
    test_map_pages.py checks the map page cache."""
    monkeypatch.setenv("PUBLIC_DETAIL_CACHE_SECONDS", "0")
    mod = sys.modules.get("public_api")
    if mod is not None:
        patch_everywhere(monkeypatch, mod, "DETAIL_CACHE_SECONDS", 0)
        patch_everywhere(monkeypatch, mod, "SAMPLE_CACHE_SECONDS", 0)
        for name in ("_om_recent", "_sample_cache", "_page_cache"):
            getattr(mod, name, {}).clear()
    yield
