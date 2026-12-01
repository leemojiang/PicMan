"""Read and write the portable stack lists consumed by the Bridge importer."""

from pathlib import Path
from tempfile import NamedTemporaryFile
from urllib.parse import quote, unquote


MANIFEST_NAME = ".picman-stacks.txt"
_HEADER = "PICMAN_STACKS_V1"


def read_stacks(directory: Path) -> list[tuple[Path, ...]]:
    path = directory / MANIFEST_NAME
    if path.is_symlink():
        raise ValueError(f"无法使用指向其他文件的堆栈清单 {path}。")
    if not path.exists():
        return []

    header, *lines = path.read_text(encoding="utf-8").splitlines() or [""]
    if header != _HEADER:
        raise ValueError(f"{path} 的堆栈清单格式无法识别。")

    stacks = []
    seen = set()
    for line in filter(None, lines):
        names = tuple(unquote(name, errors="strict") for name in line.split("\t"))
        if len(names) < 2 or any(
            not name
            or name in (".", "..")
            or Path(name).name != name
            or any(char in name for char in ("/", "\\", "\0", "\t", "\n", "\r"))
            for name in names
        ):
            raise ValueError(f"{path} 中有无效的堆栈成员。")
        members = tuple(directory / name for name in names)
        if len(set(members)) != len(members) or seen.intersection(members):
            raise ValueError(f"{path} 中有重复的堆栈成员。")
        stacks.append(members)
        seen.update(members)
    return stacks


def write_stacks(directory: Path, stacks: list[tuple[Path, ...]]) -> bool:
    path = directory / MANIFEST_NAME
    if path.is_symlink():
        raise ValueError(f"无法写入指向其他文件的堆栈清单 {path}。")
    if path.exists():
        with path.open(encoding="utf-8") as original:
            if original.readline().rstrip("\r\n") != _HEADER:
                raise ValueError(f"{path} 已存在，请先处理其中的内容。")
    elif not stacks:
        return False

    temporary = None
    try:
        with NamedTemporaryFile(
            mode="w", encoding="utf-8", dir=directory, delete=False
        ) as stream:
            temporary = Path(stream.name)
            stream.write(_HEADER + "\n")
            for members in stacks:
                stream.write(
                    "\t".join(quote(asset.name, safe="") for asset in members) + "\n"
                )
        temporary.replace(path)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)
    return True
