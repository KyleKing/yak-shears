"""Which notes a guest may see: those whose `shared_with` frontmatter lists their email."""

from collections.abc import Mapping
from typing import Any

from anyio import Path

from yak_shears.frontmatter import parse_frontmatter

from .services import YakPathError, resolve_yak_path


def shared_with(frontmatter: Mapping[str, Any]) -> frozenset[str]:
    """Emails named by `shared_with`, which may be a single address or a list."""
    raw = frontmatter.get("shared_with")
    entries = raw if isinstance(raw, list) else [raw]
    return frozenset(str(entry).strip().casefold() for entry in entries if entry)


def is_shared_with(frontmatter: Mapping[str, Any], email: str) -> bool:
    return email.strip().casefold() in shared_with(frontmatter)


def content_shared_with(content: str) -> frozenset[str]:
    return shared_with(parse_frontmatter(content)[0])


async def note_is_shared_with(yak_dir: Path, relative_path: str, email: str) -> bool:
    """Whether the note exists inside the vault and lists the email."""
    try:
        yak_path = await resolve_yak_path(yak_dir, relative_path)
        if yak_path.suffix != ".dj" or not await yak_path.is_file():
            return False
        content = await yak_path.read_text()
    except (YakPathError, OSError, UnicodeDecodeError):
        return False
    return is_shared_with(parse_frontmatter(content)[0], email)


async def shared_paths(paths: list[Path], email: str) -> list[Path]:
    """The subset of note paths that list the email."""
    visible = []
    for path in paths:
        try:
            content = await path.read_text()
        except (OSError, UnicodeDecodeError):
            continue
        if is_shared_with(parse_frontmatter(content)[0], email):
            visible.append(path)
    return visible
