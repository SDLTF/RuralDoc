"""Unit/integration tests never send records to real model APIs."""

import urllib.request
import pytest


@pytest.fixture(autouse=True)
def no_external_model_calls(monkeypatch):
    def blocked(*args, **kwargs):
        raise RuntimeError(
            "External network disabled in tests; install an explicit stub."
        )

    monkeypatch.setattr(urllib.request, "urlopen", blocked)
