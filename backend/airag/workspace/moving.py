"""Files of a workspace change places with files that lie ready, and nothing that somebody else has written gets lost on the way.

Comparing a file with what it should be, and then replacing it, is not enough: an editor, a command or another program knows nothing of the locks of
this application and can save in between. So the order is the other way round. First the files change places, in one step of the kernel; then what
was taken is looked at. If it is not what was expected, it belongs to somebody else and goes back.

A file that is not in the workspace at the moment lies in a *slot*: a name in a folder of the application, on the same file system.

What stays open: a program that has a file *open* goes on writing into the file it has opened, wherever that lies by now. What it writes after the
last look is not seen here. Nothing on a usual file system can prevent that.
"""

from __future__ import annotations

import contextlib
import hashlib
import os
import stat
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from . import safefs
from .safefs import PathError

NO_FILE = "no file"  # instead of a digest: a link, a folder, a device
ROUNDS = 20


@dataclass(frozen=True)
class Seen:
    """A file as it was at one look: which one, and what is in it."""

    dev: int
    ino: int
    content: str

    def same_file(self, other: Seen | None) -> bool:
        return other is not None and (self.dev, self.ino) == (other.dev, other.ino)


Fits = Callable[[Seen], bool]


def _seen(n: str | Path, dfd: int | None) -> Seen | None:
    try:
        st = os.stat(n, dir_fd=dfd, follow_symlinks=False)
        if not stat.S_ISREG(st.st_mode):
            return Seen(st.st_dev, st.st_ino, NO_FILE)
        fd = os.open(n, os.O_RDONLY | safefs.O_NOFOLLOW | safefs.O_CLOEXEC | os.O_NONBLOCK, dir_fd=dfd)
    except FileNotFoundError:
        return None
    with os.fdopen(fd, "rb") as fh:
        st = os.fstat(fd)
        return Seen(st.st_dev, st.st_ino, hashlib.file_digest(fh, "sha256").hexdigest() if stat.S_ISREG(st.st_mode) else NO_FILE)


def look(p: Path) -> Seen | None:
    """At a file outside of the workspace. ``None``: nothing has this name."""
    return _seen(p, None)


def look_at(root: str, rel: str) -> Seen | None:
    """At a file in the workspace."""
    d, n = safefs.split(rel)
    try:
        with safefs.open_dir(root, d) as dfd:
            return _seen(n, dfd)
    except FileNotFoundError:
        return None
    except PathError:  # a link or a file stands where a folder should be
        return Seen(0, 0, NO_FILE)


def exchange(root: str, rel: str, slot: Path, fits: Fits) -> bool:
    """The file in ``slot`` takes the place of ``rel``, whose file lies in ``slot`` then; but only if that one ``fits``. False: there was something else,
    or nothing. Then what somebody has saved there last has its place, and ``slot`` is as it was."""
    now, mine = look_at(root, rel), look(slot)
    if now is None or mine is None or not fits(now):
        return False
    try:
        safefs.put(root, rel, slot, swap=True)
    except (FileNotFoundError, FileExistsError, PathError):
        return False
    out = look(slot)
    if out is not None and fits(out):
        return True
    _newest_first(root, rel, slot, mine, out)
    return False


def _newest_first(root: str, rel: str, slot: Path, placed: Seen, out: Seen | None) -> None:
    """``slot`` holds somebody's file, and ours was ``placed`` instead of it. It goes back. If something else than ours comes out, somebody has
    saved again meanwhile: that is newer still, and gets the place."""
    mine = placed
    for _ in range(ROUNDS):
        try:
            safefs.put(root, rel, slot, swap=True)
        except (OSError, PathError):  # deleted by now, for example
            break
        came = look(slot)
        if came == placed:
            break
        placed, out = out or placed, came
    if look(slot) != mine:
        keep(slot)


def take(root: str, rel: str, slot: Path, fits: Fits) -> bool:
    """``rel`` goes, and lies in ``slot`` (which is free) then; but only if it ``fits``. Otherwise it is in its place as before."""
    now = look_at(root, rel)
    if now is None or not fits(now):
        return False
    try:
        safefs.take(root, rel, slot)
    except (FileNotFoundError, PathError):
        return False
    out = look(slot)
    if out is not None and fits(out):
        return True
    bring_or_keep(root, rel, slot)
    return False


def bring(root: str, rel: str, slot: Path) -> bool:
    """The file in ``slot`` gets its place, if nothing is there."""
    try:
        safefs.put(root, rel, slot)
    except (FileExistsError, PathError):
        return False
    return True


def bring_or_keep(root: str, rel: str, slot: Path) -> None:
    if not bring(root, rel, slot):
        keep(slot)


def keep(slot: Path) -> Path | None:
    """Somebody's file that cannot go back, because a newer one has its place. The application never removes it. ``slot`` is free then."""
    n = 1
    while os.path.lexists(to := slot.with_name(f"{slot.name.split('.')[0]}.kept-{n}")):
        n += 1
    try:
        os.rename(slot, to)
    except FileNotFoundError:
        return None
    return to


def close_gap(root: str, rel: str, slot: Path) -> None:
    """Where two files cannot change places in one step, and the server was ended in between: as if that had not begun, or had been completed."""
    ready = safefs.gap(slot)
    if (waiting := look(ready)) is None:
        return
    if os.path.lexists(slot):
        here = look_at(root, rel)
        if here is not None and (here.same_file(waiting) or here.content == waiting.content):
            os.unlink(ready)
            return
        bring_or_keep(root, rel, slot)
    with contextlib.suppress(FileNotFoundError):
        os.rename(ready, slot)
