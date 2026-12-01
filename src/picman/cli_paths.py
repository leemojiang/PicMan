"""Shared source-directory options and confirmation prompts."""

from pathlib import Path
from typing import Annotated

import typer


SourceArgument = Annotated[
    Path | None,
    typer.Argument(exists=True, file_okay=False, help="源目录（默认当前目录）。"),
]
SourceOption = Annotated[
    Path | None,
    typer.Option(
        "--source-dir", exists=True, file_okay=False, help="源目录（默认当前目录）。"
    ),
]
YesOption = Annotated[bool, typer.Option("--yes", "-y", help="跳过路径确认。")]


def resolve_source(positional: str | Path | None, option: str | Path | None) -> Path:
    if positional is not None and option is not None:
        raise typer.BadParameter("请只提供一个源目录。", param_hint="--source-dir")
    return Path(option or positional or Path.cwd()).resolve()


def confirm_paths(
    source: Path, *, debug: bool, yes: bool = False, target: Path | None = None
) -> bool:
    typer.echo(f"Source: {source}")
    if target is not None:
        typer.echo(f"Target: {target}")
    if debug or yes or typer.confirm("Process?", default=False):
        return True
    typer.echo("Abort")
    return False
