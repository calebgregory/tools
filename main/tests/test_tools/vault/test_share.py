import plistlib
from pathlib import Path

import argh
import pytest

from tools.vault.share import (
    _dest_in_work_vault,
    _render_agent_plist,
    _ResolvedShare,
    _share_state,
    _sync_share,
)


def test_sync_copies_the_source_under_the_header(tmp_path: Path) -> None:
    share = _ResolvedShare(source=tmp_path / "src.md", dest=tmp_path / "vault/sub/dest.md")
    share.source.write_text("body\n")

    outcome = _sync_share(share, "> header")

    assert outcome == "copied"
    assert share.dest.read_text() == "> header\n\nbody\n"


def test_sync_leaves_an_up_to_date_copy_alone(tmp_path: Path) -> None:
    share = _ResolvedShare(source=tmp_path / "src.md", dest=tmp_path / "dest.md")
    share.source.write_text("body\n")
    share.dest.write_text("> header\n\nbody\n")
    mtime_before = share.dest.stat().st_mtime_ns

    outcome = _sync_share(share, "> header")

    assert outcome == "unchanged"
    assert share.dest.stat().st_mtime_ns == mtime_before


def test_sync_overwrites_the_copy_in_place(tmp_path: Path) -> None:
    """Relay should see an edit to the same document, not a new file."""
    share = _ResolvedShare(source=tmp_path / "src.md", dest=tmp_path / "dest.md")
    share.source.write_text("new\n")
    share.dest.write_text("a coworker's edit\n")
    inode_before = share.dest.stat().st_ino

    outcome = _sync_share(share, "> header")

    assert outcome == "copied"
    assert share.dest.read_text() == "> header\n\nnew\n"
    assert share.dest.stat().st_ino == inode_before


def test_sync_keeps_the_copy_when_the_source_is_missing(tmp_path: Path) -> None:
    share = _ResolvedShare(source=tmp_path / "gone.md", dest=tmp_path / "dest.md")
    share.dest.write_text("last copy\n")

    outcome = _sync_share(share, "> header")

    assert outcome == "source_missing"
    assert share.dest.read_text() == "last copy\n"


@pytest.mark.parametrize(
    ("dest_text", "expected"),
    [
        ("> header\n\nbody\n", "up_to_date"),
        ("> header\n\nbody\nplus an edit\n", "differs"),
        (None, "not_copied"),
    ],
)
def test_share_state(tmp_path: Path, dest_text: str | None, expected: str) -> None:
    share = _ResolvedShare(source=tmp_path / "src.md", dest=tmp_path / "dest.md")
    share.source.write_text("body\n")
    if dest_text is not None:
        share.dest.write_text(dest_text)

    assert _share_state(share, "> header") == expected


@pytest.mark.parametrize(
    "dest", ["ml-collab/know-how/x.md", "{root}/ml-collab/know-how/x.md", "ml-collab/../ml-collab/know-how/x.md"]
)
def test_dest_in_work_vault_takes_relative_or_absolute(tmp_path: Path, dest: str) -> None:
    assert _dest_in_work_vault(dest.format(root=tmp_path), tmp_path) == Path("ml-collab/know-how/x.md")


def test_dest_in_work_vault_refuses_a_path_outside_the_vault(tmp_path: Path) -> None:
    with pytest.raises(argh.CommandError, match="outside the work vault"):
        _dest_in_work_vault("../elsewhere.md", tmp_path / "vault")


def test_agent_watches_every_path_and_runs_sync(tmp_path: Path) -> None:
    plist = plistlib.loads(_render_agent_plist(Path("/bin/share-to-relay"), [tmp_path / "a", tmp_path / "b"]))

    assert plist["ProgramArguments"] == ["/bin/share-to-relay", "sync"]
    assert plist["WatchPaths"] == [str(tmp_path / "a"), str(tmp_path / "b")]
    assert plist["RunAtLoad"] is True
