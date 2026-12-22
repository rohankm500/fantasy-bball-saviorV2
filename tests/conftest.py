import pytest
import streamlit as st

from fantasy import espn

from .fake_espn import FakeEspn


@pytest.fixture
def fake(monkeypatch):
    f = FakeEspn()
    monkeypatch.setattr(espn.requests, "get", f.get)
    st.cache_resource.clear()
    yield f
    st.cache_resource.clear()
