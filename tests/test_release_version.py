"""Check the package, public health response and Studio labels on the Python 3.12 release runner."""
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from proofmark_studio import __version__
from proofmark_studio.hub_app import app


def test_public_version_matches_package() -> None:
    with TestClient(app) as client:
        assert client.get("/api/health").json()["hub_version"] == __version__


@pytest.mark.parametrize("name", ["app.jsx", "components.jsx"])
def test_studio_label_matches_package(name: str) -> None:
    source = Path(__file__).resolve().parents[1] / "proofmark_studio/static/hub/src" / name
    assert f"Studio · v{__version__}<" in source.read_text(encoding="utf-8")


def test_release_version_matches_package() -> None:
    tomllib = pytest.importorskip("tomllib", reason="The release check requires Python 3.11+")
    project = Path(__file__).resolve().parents[1] / "pyproject.toml"
    with project.open("rb") as file:
        assert tomllib.load(file)["project"]["version"] == __version__
