"""Command-line interface: ``ala ...``."""

from __future__ import annotations

from typing import Annotated

import typer

from ala import __version__

app = typer.Typer(
    name="ala",
    help="Android Log Analyzer - analysis of logcat, dumpsys and bugreport files.",
    no_args_is_help=True,
    add_completion=False,
)


def _version_callback(value: bool) -> None:
    if value:
        typer.echo(f"ala {__version__}")
        raise typer.Exit()


@app.callback()
def main(
    version: Annotated[
        bool,
        typer.Option(
            "--version", "-V", callback=_version_callback, is_eager=True, help="Show version."
        ),
    ] = False,
) -> None:
    """Android Log Analyzer."""


@app.command()
def serve(
    host: Annotated[str, typer.Option(help="Interface to bind.")] = "127.0.0.1",
    port: Annotated[int, typer.Option(help="Port to listen on.")] = 8000,
    reload: Annotated[bool, typer.Option(help="Auto-reload on code changes (dev).")] = False,
) -> None:
    """Start the local web UI / API server."""
    import uvicorn

    uvicorn.run("ala.api.app:create_app", factory=True, host=host, port=port, reload=reload)
