"""Tests for hemma.cleanup without Home Assistant."""

from __future__ import annotations

import importlib.util
import os
import time
from pathlib import Path

import pytest

_CLEANUP_PATH = Path(__file__).resolve().parents[1] / "custom_components" / "hemma" / "cleanup.py"
_SPEC = importlib.util.spec_from_file_location("hemma_cleanup", _CLEANUP_PATH)
cleanup = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(cleanup)

DAY = 24 * 60 * 60
NOW = time.mktime(time.strptime("20250131-120000", "%Y%m%d-%H%M%S"))


def _stamp(at: float) -> str:
    return time.strftime("%Y%m%d-%H%M%S", time.localtime(at))


def _backup(folder: Path, kind: str, name: str, at: float, content: str = "{}") -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"{kind}-{name}-{_stamp(at)}.json"
    path.write_text(content, encoding="utf-8")
    return path


def _soft(folder: Path, name: str, mtime: float | None = None) -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / name
    path.write_text("img", encoding="utf-8")
    if mtime is not None:
        os.utime(path, (mtime, mtime))
    return path


# --- prune_backups -------------------------------------------------------


def test_prune_backups_missing_folder(tmp_path):
    assert cleanup.prune_backups(str(tmp_path), now=NOW) == 0


def test_prune_backups_keeps_ten_newest_even_when_old(tmp_path):
    folder = tmp_path / "hemma_backups"
    files = [_backup(folder, "dashboard", "main", NOW - (40 + i) * DAY) for i in range(12)]
    assert cleanup.prune_backups(str(tmp_path), now=NOW) == 2
    remaining = sorted(p.name for p in folder.iterdir())
    assert remaining == sorted(p.name for p in files[:10])


def test_prune_backups_keeps_old_beyond_ten_when_not_older_than_30_days(tmp_path):
    folder = tmp_path / "hemma_backups"
    files = [_backup(folder, "dashboard", "main", NOW - (29 * DAY) - i * 60) for i in range(12)]
    assert cleanup.prune_backups(str(tmp_path), now=NOW) == 0
    assert len(list(folder.iterdir())) == 12
    assert all(p.exists() for p in files)


def test_prune_backups_30_day_boundary(tmp_path):
    folder = tmp_path / "hemma_backups"
    recent = [_backup(folder, "dashboard", "a", NOW - i * 60) for i in range(10)]
    exact = _backup(folder, "dashboard", "a", NOW - 30 * DAY)
    assert cleanup.prune_backups(str(tmp_path), now=NOW) == 0
    assert exact.exists()

    recent2 = [_backup(folder, "dashboard", "b", NOW - i * 60) for i in range(10)]
    older = _backup(folder, "dashboard", "b", NOW - 30 * DAY - 1)
    assert cleanup.prune_backups(str(tmp_path), now=NOW) == 1
    assert not older.exists()
    assert all(p.exists() for p in recent + recent2)


def test_prune_backups_groups_by_kind_and_name(tmp_path):
    folder = tmp_path / "hemma_backups"
    groups = [("dashboard", "foo"), ("rename", "foo"), ("dashboard", "bar")]
    old = []
    for kind, name in groups:
        old += [_backup(folder, kind, name, NOW - (40 + i) * DAY) for i in range(11)]
    assert cleanup.prune_backups(str(tmp_path), now=NOW) == 3
    assert len(list(folder.iterdir())) == 30
    # The newest ten of each group survive; the oldest one per group is gone.
    for kind, name in groups:
        files = sorted(p.name for p in folder.iterdir() if p.name.startswith(f"{kind}-{name}-"))
        assert len(files) == 10
        assert len(set(files) & {p.name for p in old}) == 10


def test_prune_backups_invalid_timestamp_never_deleted(tmp_path):
    folder = tmp_path / "hemma_backups"
    valid = [_backup(folder, "dashboard", "main", NOW - (40 + i) * DAY) for i in range(11)]
    invalid_names = [
        "dashboard-main-20241301-000000.json",
        "dashboard-main-20240230-000000.json",
        "dashboard-main-00000000-000000.json",
        "dashboard-main-20240101-250000.json",
    ]
    invalid = [folder / n for n in invalid_names]
    for p in invalid:
        p.write_text("{}", encoding="utf-8")
        os.utime(p, (NOW - 400 * DAY, NOW - 400 * DAY))
    assert cleanup.prune_backups(str(tmp_path), now=NOW) == 1
    assert not valid[-1].exists()
    assert all(p.exists() for p in invalid)
    assert all(p.exists() for p in valid[:-1])


def test_prune_backups_never_touches_other_entries(tmp_path):
    folder = tmp_path / "hemma_backups"
    folder.mkdir()
    keep = []

    # Matching file that is old and beyond ten, plus ten recent ones so it would go.
    for i in range(10):
        keep.append(_backup(folder, "dashboard", "main", NOW - i * 60))

    # Subfolders of every kind, including names that look like backup files.
    for dirname in (
        "20240101-000000-before-layout",
        "20240101-000000-deleted-dashboard",
        "20240101-000000-backup",
        "dashboard-main-20200101-000000.json",
    ):
        sub = folder / dirname
        sub.mkdir()
        inner = sub / "dashboard-main-20200101-000000.json"
        inner.write_text("{}", encoding="utf-8")
        keep += [sub, inner]

    # Other files: theme backups, wrong suffix, wrong prefix, non-matching names.
    for name in (
        "hemma-theme-20200101-000000.yaml",
        "dashboard-main-20200101-000000.json.bak",
        "backup-main-20200101-000000.json",
        "dashboard-20200101-000000.json",
        "dashboard-main-20200101-000000.txt",
        "dashboard--20200101-000000.json",
        "notes.txt",
    ):
        p = folder / name
        p.write_text("keep", encoding="utf-8")
        keep.append(p)

    # Symlink that matches the pattern and is old.
    target = tmp_path / "outside.json"
    target.write_text("{}", encoding="utf-8")
    link = folder / "dashboard-main-20200102-000000.json"
    link.symlink_to(target)
    keep += [link, target]

    # One real stale backup beyond ten that should be deleted.
    stale = _backup(folder, "dashboard", "main", NOW - 40 * DAY)
    assert cleanup.prune_backups(str(tmp_path), now=NOW) == 1
    assert not stale.exists()
    assert all(p.exists() or p.is_symlink() for p in keep)
    assert link.is_symlink()


def test_prune_backups_skips_oserror(tmp_path, monkeypatch):
    folder = tmp_path / "hemma_backups"
    target = _backup(folder, "dashboard", "main", NOW - 40 * DAY)
    for i in range(10):
        _backup(folder, "dashboard", "main", NOW - i * 60)

    def fake_remove(path: str) -> None:
        raise OSError("locked")

    monkeypatch.setattr(cleanup.os, "remove", fake_remove)
    assert cleanup.prune_backups(str(tmp_path), now=NOW) == 0
    assert target.exists()


# --- prune_soft ----------------------------------------------------------


def test_prune_soft_missing_folders(tmp_path):
    assert cleanup.prune_soft(str(tmp_path), set(), now=NOW) == 0


def test_prune_soft_deletes_matching_old_files_in_all_soft_folders(tmp_path):
    stale = []
    for prefix in ("rooms-soft", "rooms-glass", "rooms-even"):
        stale.append(_soft(tmp_path / prefix, "photo-1-2-abcdef12.jpg", NOW - 2 * DAY))
    assert cleanup.prune_soft(str(tmp_path), set(), now=NOW) == 3
    assert all(not p.exists() for p in stale)


def test_prune_soft_pattern_boundaries(tmp_path):
    folder = tmp_path / "rooms-soft"
    names = [
        "photo-123-456-abcdef12.jpg",
        "photo-1-2-abcdef12.jpg",
        "photo-7-8-ABCDEF12.jpg",
    ]
    matching = [_soft(folder, n, NOW - 2 * DAY) for n in names]
    keep = [
        _soft(folder, "photo-123-456-abcdef1.jpg", NOW - 2 * DAY),
        _soft(folder, "photo-123-456-abcdef123.jpg", NOW - 2 * DAY),
        _soft(folder, "photo-abc-456-abcdef12.jpg", NOW - 2 * DAY),
        _soft(folder, "photo-123-def-abcdef12.jpg", NOW - 2 * DAY),
        _soft(folder, "photo-123-456-abcdef12.png", NOW - 2 * DAY),
        _soft(folder, "photo-123-456-abcdef12.jpg.tmp", NOW - 2 * DAY),
        _soft(folder, "plain.jpg", NOW - 2 * DAY),
    ]
    assert cleanup.prune_soft(str(tmp_path), set(), now=NOW) == 3
    assert all(not p.exists() for p in matching)
    assert all(p.exists() for p in keep)


def test_prune_soft_one_day_boundary(tmp_path):
    folder = tmp_path / "rooms-soft"
    exact = _soft(folder, "photo-1-2-abcdef12.jpg", NOW - DAY)
    older = _soft(folder, "photo-3-4-abcdef12.jpg", NOW - DAY - 1)
    fresh = _soft(folder, "photo-5-6-abcdef12.jpg", NOW - 60)
    assert cleanup.prune_soft(str(tmp_path), set(), now=NOW) == 1
    assert exact.exists()
    assert not older.exists()
    assert fresh.exists()


def test_prune_soft_keeps_paths_in_keep(tmp_path):
    folder = tmp_path / "rooms-soft"
    kept = _soft(folder, "photo-1-2-abcdef12.jpg", NOW - 5 * DAY)
    other = _soft(folder, "photo-3-4-abcdef12.jpg", NOW - 5 * DAY)
    raw = str(folder) + "//./" + kept.name
    assert cleanup.prune_soft(str(tmp_path), {raw}, now=NOW) == 1
    assert kept.exists()
    assert not other.exists()
    assert cleanup.prune_soft(str(tmp_path), {str(kept)}, now=NOW) == 0
    assert kept.exists()


def test_prune_soft_never_touches_other_entries(tmp_path):
    folder = tmp_path / "rooms-soft"
    # Matching files that must survive.
    recent = _soft(folder, "photo-1-2-abcdef12.jpg", NOW - 60)
    sub = folder / "nested"
    sub.mkdir()
    nested = _soft(sub, "photo-3-4-abcdef12.jpg", NOW - 5 * DAY)
    other_dir = tmp_path / "rooms-other"
    other = _soft(other_dir, "photo-5-6-abcdef12.jpg", NOW - 5 * DAY)
    # A directory whose name matches the pattern.
    dir_match = folder / "photo-7-8-abcdef12.jpg"
    dir_match.mkdir()

    # A symlink matching the pattern (old) pointing at an old file.
    target_dir = tmp_path / "elsewhere"
    target_dir.mkdir()
    target = _soft(target_dir, "target-9-0-abcdef12.jpg", NOW - 5 * DAY)
    link = folder / "photo-9-0-abcdef12.jpg"
    link.symlink_to(target)

    # One real stale file that should be removed.
    stale = _soft(folder, "photo-2-3-abcdef12.jpg", NOW - 5 * DAY)

    assert cleanup.prune_soft(str(tmp_path), set(), now=NOW) == 1
    assert not stale.exists()
    assert recent.exists()
    assert nested.exists()
    assert other.exists()
    assert dir_match.is_dir()
    assert link.is_symlink()
    assert target.exists()


def test_prune_soft_skips_oserror(tmp_path, monkeypatch):
    folder = tmp_path / "rooms-soft"
    target = _soft(folder, "photo-1-2-abcdef12.jpg", NOW - 5 * DAY)

    def fake_remove(path: str) -> None:
        raise OSError("locked")

    monkeypatch.setattr(cleanup.os, "remove", fake_remove)
    assert cleanup.prune_soft(str(tmp_path), set(), now=NOW) == 0
    assert target.exists()
