"""CLI commands for portable, agent-editable photo filters."""

from typing import Annotated

import typer

from .cli_paths import SourceArgument, SourceOption, resolve_source
from .filter_data import FILTER_DIR, filter_paths, new_filter, read_filter


filter_app = typer.Typer(
    no_args_is_help=True, help="创建、查看和检查可交给 agent 处理的照片 filter。"
)


def init_filter(
    name: Annotated[
        str,
        typer.Option(
            "--name", "-n", help="Filter 名称；只允许字母、数字、点、横线和下划线。"
        ),
    ],
    source: SourceArgument = None,
    description: Annotated[
        str,
        typer.Option("--description", help="一句话说明此 filter 的目标。"),
    ] = "",
    prompt: Annotated[
        str,
        typer.Option(
            "--prompt",
            help="交给 agent 的任务说明；留空后可编辑生成的 .prompt.md。",
        ),
    ] = "",
    recursive: Annotated[
        bool, typer.Option(help="把子目录照片也加入待处理列表。")
    ] = False,
    source_dir: SourceOption = None,
):
    """创建一个待 agent 处理的 filter JSON 和简短 prompt。"""
    try:
        source = resolve_source(source, source_dir)
        document = new_filter(
            source,
            name,
            description=description,
            prompt=prompt,
            method="agent",
            recursive=recursive,
        )
        result_file, prompt_file = filter_paths(source, name)
        typer.echo(
            f"已创建 {result_file}（{len(document['photos'])} 个照片文件，状态 pending）"
        )
        typer.echo(f"任务说明: {prompt_file}")
        typer.echo("让 agent 阅读这两份文件，按 prompt 填写 photos[*].result。")
    except (OSError, ValueError) as exc:
        typer.echo(str(exc), err=True)
        raise typer.Exit(1) from None


def list_filters(
    source: SourceArgument = None,
    source_dir: SourceOption = None,
):
    """列出当前目录中已有的 filter。"""
    try:
        source = resolve_source(source, source_dir)
        directory = source / FILTER_DIR
        files = sorted(directory.glob("*.json")) if directory.exists() else []
        if not files:
            typer.echo(
                f"Source: {source}\n没有 filter。先运行 pm filter init --name <名称>。"
            )
            return
        typer.echo(f"Source: {source}")
        for path in files:
            document = read_filter(path)
            records = document["photos"].values()
            complete = sum(row.get("status") == "complete" for row in records)
            errors = sum(row.get("status") == "error" for row in records)
            pending = sum(row.get("status") == "pending" for row in records)
            metadata = document["filter"]
            typer.echo(
                f"{metadata.get('name')}: {len(document['photos'])} files, "
                f"complete {complete}, pending {pending}, error {errors}  [{path.name}]"
            )
    except (OSError, RuntimeError, ValueError) as exc:
        typer.echo(str(exc), err=True)
        raise typer.Exit(1) from None


def filter_status(
    name: Annotated[
        str,
        typer.Option("--name", "-n", help="要查看的 filter 名称。"),
    ],
    source: SourceArgument = None,
    source_dir: SourceOption = None,
):
    """显示一个 filter 的路径、状态和待处理数量。"""
    try:
        source = resolve_source(source, source_dir)
        result_file, prompt_file = filter_paths(source, name)
        if not result_file.exists():
            raise ValueError(f"找不到 filter: {result_file}")
        document = read_filter(result_file)
        records = document["photos"].values()
        typer.echo(f"Source: {source}")
        typer.echo(f"Results: {result_file}")
        typer.echo(f"Prompt: {prompt_file}")
        typer.echo(f"Method: {document['filter'].get('method', 'custom')}")
        for status in ("pending", "complete", "error"):
            typer.echo(
                f"{status}: {sum(row.get('status') == status for row in records)}"
            )
        defaults = document["filter"].get("apply_defaults") or {}
        if defaults:
            typer.echo(f"Suggested Bridge defaults: {defaults}")
    except (OSError, RuntimeError, ValueError) as exc:
        typer.echo(str(exc), err=True)
        raise typer.Exit(1) from None


filter_app.command("init", help="创建待 agent 处理的 filter JSON 和 prompt。")(
    init_filter
)
filter_app.command("list", help="列出当前目录中的 filter。")(list_filters)
filter_app.command("status", help="查看一个 filter 的处理状态。")(filter_status)
