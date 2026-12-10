from fastapi.testclient import TestClient
from typer.testing import CliRunner

from ala import __version__
from ala.analyzers.base import Analyzer
from ala.api.app import create_app
from ala.cli import app


def test_cli_version() -> None:
    result = CliRunner().invoke(app, ["--version"])
    assert result.exit_code == 0
    assert __version__ in result.output


def test_cli_without_args_shows_help() -> None:
    result = CliRunner().invoke(app, [])
    assert "serve" in result.output


def test_api_health() -> None:
    response = TestClient(create_app()).get("/api/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok", "version": __version__}


def test_analyzer_protocol_is_checkable() -> None:
    class Dummy:
        id = "dummy"
        sources = frozenset()
        tag_filter = None

        def feed(self, entry: object) -> None: ...

        def finalize(self, ctx: object) -> list[object]:
            return []

    assert isinstance(Dummy(), Analyzer)
