"""Check both release declarations on the Python 3.12 release runner."""
from pathlib import Path

import pytest

from proofmark_studio import __version__


def test_release_version_matches_package() -> None:
    tomllib = pytest.importorskip("tomllib", reason="The release check requires Python 3.11+")
    project = Path(__file__).resolve().parents[1] / "pyproject.toml"
    with project.open("rb") as file:
        assert tomllib.load(file)["project"]["version"] == __version__
