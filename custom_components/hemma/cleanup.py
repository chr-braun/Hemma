"""Prune old Hemma backups and stale softened photo copies."""

from __future__ import annotations

import os
import re
import time

BACKUPS = "hemma_backups"
KEEP_BACKUPS = 10
BACKUP_AGE = 30 * 24 * 60 * 60
SOFT_AGE = 24 * 60 * 60
# Same prefixes as assets.SOFT; kept here so this module needs only the standard library.
SOFT_PREFIXES = ("rooms-soft/", "rooms-glass/", "rooms-even/")
_BACKUP_NAME = re.compile(r"^(dashboard|rename)-(.+)-([0-9]{8})-([0-9]{6})\.json\Z")
_SOFT_NAME = re.compile(r"-[0-9]+-[0-9]+-[0-9a-fA-F]{8}\.jpg\Z")


def prune_backups(config_dir: str, now: float | None = None) -> int:
    """Delete backups beyond the ten newest per (kind, name) that are older than 30 days."""
    folder = os.path.join(config_dir, BACKUPS)
    try:
        entries = list(os.scandir(folder))
    except OSError:
        return 0
    at = time.time() if now is None else now
    groups: dict[tuple[str, str], list[tuple[float, str]]] = {}
    for entry in entries:
        match = _BACKUP_NAME.match(entry.name)
        if not match:
            continue
        try:
            if not entry.is_file(follow_symlinks=False):
                continue
        except OSError:
            continue
        try:
            stamp = time.mktime(time.strptime(f"{match.group(3)}-{match.group(4)}", "%Y%m%d-%H%M%S"))
        except (OSError, OverflowError, ValueError):
            continue
        groups.setdefault((match.group(1), match.group(2)), []).append((stamp, entry.path))
    removed = 0
    for items in groups.values():
        items.sort(key=lambda item: item[0], reverse=True)
        for stamp, path in items[KEEP_BACKUPS:]:
            if at - stamp <= BACKUP_AGE:
                continue
            try:
                os.remove(path)
            except OSError:
                continue
            removed += 1
    return removed


def prune_soft(cache_root: str, keep: set[str], now: float | None = None) -> int:
    """Delete old softened copies that are not in keep, per SOFT folder."""
    at = time.time() if now is None else now
    kept = {os.path.normpath(path) for path in keep}
    removed = 0
    for prefix in SOFT_PREFIXES:
        folder = os.path.join(cache_root, prefix.rstrip("/"))
        try:
            entries = list(os.scandir(folder))
        except OSError:
            continue
        for entry in entries:
            if not _SOFT_NAME.search(entry.name):
                continue
            try:
                if not entry.is_file(follow_symlinks=False):
                    continue
                full = os.path.normpath(entry.path)
                if full in kept:
                    continue
                if at - entry.stat(follow_symlinks=False).st_mtime <= SOFT_AGE:
                    continue
                os.remove(full)
            except OSError:
                continue
            removed += 1
    return removed
