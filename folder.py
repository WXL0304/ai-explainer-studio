"""The output folder: one program at a time writes to it, and its files change together or not at all (standard library only)."""
import contextlib
import os
import shutil
import signal
import sys
import tempfile
import threading
from pathlib import Path

MARK = "made-by-ai-explainer-studio"  # in every working folder, so that a cleanup never takes a folder of yours


@contextlib.contextmanager
def alone(out):
    """Only one program at a time may write to a folder. The system ends the lock with the program, however that ends."""
    busy = f"another render is writing to {out}. Wait for it, or choose another folder"
    made, mine = not out.exists(), False
    if not made and not out.is_dir():
        raise OSError(f"{out} is not a folder")
    try:
        out.mkdir(parents=True, exist_ok=True)
    except FileExistsError as e:
        raise OSError(busy) from e  # it came and went again just now
    windows = os.name == "nt"  # it cannot lock a folder, so there a small file in it is locked
    path = out / ".render.lock" if windows else out
    try:
        handle = os.open(path, os.O_CREAT | os.O_RDWR if windows else os.O_RDONLY)
    except FileNotFoundError as e:
        raise OSError(busy) from e  # the other one just removed the folder it had made
    try:
        try:
            if windows:
                import msvcrt
                msvcrt.locking(handle, msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
            if not os.path.samestat(os.fstat(handle), os.stat(path)):  # locked, but no longer the folder with this name
                raise OSError("replaced")
        except OSError as e:
            raise OSError(busy) from e
        mine = True
        yield
        made = False
    finally:
        if made and mine:  # only the one that holds the lock may remove the folder, and only before it lets go
            with contextlib.suppress(OSError):
                out.rmdir()  # only if it is still empty
        os.close(handle)


def replaceable(names, out):
    """A finished file may take the place of a file, never of a folder or a link."""
    for name in names:
        path = out / name
        if path.is_symlink() or path.exists() and not path.is_file():
            raise ValueError(f"{path} is not a file. Move it away first")


class Unfinished(OSError):
    """Files could not be put back. The message says where they are."""


@contextlib.contextmanager
def undisturbed():
    """Ctrl+C and polite requests to stop are ignored here. It takes a moment, and stopping halfway could lose files."""
    here = threading.current_thread() is threading.main_thread()  # only there can Python change this
    before = {}
    try:
        for name in ("SIGINT", "SIGTERM", "SIGHUP") if here else ():
            if hasattr(signal, name):
                before[name] = signal.getsignal(getattr(signal, name))
                signal.signal(getattr(signal, name), signal.SIG_IGN)
        yield
    finally:
        for name, handler in before.items():
            signal.signal(getattr(signal, name), signal.SIG_DFL if handler is None else handler)


def ignore_stops():
    """Until the program ends: all files are made, so stopping now would only say "Stopped" although they are in place."""
    for name in ("SIGINT", "SIGTERM", "SIGHUP"):
        if hasattr(signal, name):
            signal.signal(getattr(signal, name), signal.SIG_IGN)


@undisturbed()
def publish(made, out, work):
    """Move finished files to the output folder. If one cannot be moved, the files that were there come back."""
    replaceable([file.name for file in made], out)
    old = work / "old"
    old.mkdir()
    done = []
    try:
        for file in made:
            target = out / file.name
            done.append(file)  # before the first move, so that the way back knows every file that may have moved
            if target.exists():
                os.replace(target, old / file.name)
            os.replace(file, target)
    except BaseException as first:
        lost = []
        for file in done:
            name = file.name
            try:
                if (old / name).exists():
                    os.replace(old / name, out / name)
                elif not file.exists():  # it was moved to a place where no file was before
                    (out / name).unlink(missing_ok=True)
            except OSError:
                lost.append(name)
        if lost:
            raise Unfinished(f"{first}. {', '.join(lost)} could not be put back; the earlier files are in {old}") from first
        raise


@contextlib.contextmanager
def workplace(out):
    """A hidden folder on the same disk, so that finished files are moved and not copied. It goes away afterwards, unless it may hold the only copy of a file."""
    keep = False
    with undisturbed():  # a folder without the mark would never be tidied up
        work = Path(tempfile.mkdtemp(prefix=".render-", dir=out))
        (work / MARK).touch()
    try:
        yield work
    except BaseException as e:
        keep = isinstance(e, Unfinished) or any(work.glob("old/*"))
        raise
    finally:
        if not keep:
            with undisturbed():
                shutil.rmtree(work, ignore_errors=True)


def tidy(out):
    """Remove what a killed program left behind, or say where the earlier files are. Only for the program that holds the lock."""
    for left in out.glob(".render-*"):
        if (left / MARK).is_file() and not left.is_symlink():
            if (left / "old").exists():
                print(f"An earlier run was cut off while it replaced files. The files from before it are in {left / 'old'}", file=sys.stderr)
            else:
                shutil.rmtree(left, ignore_errors=True)


def comment(video):
    """The comment field of an MP4 file, or None. An MP4 is a tree of boxes, each with its length and a name of four letters.
    Only the way to the comment is read, not the video itself."""
    with open(video, "rb") as f:
        at, end = 0, os.fstat(f.fileno()).st_size
        for wanted, skip in ((b"moov", 0), (b"udta", 0), (b"meta", 4), (b"ilst", 0), (b"\xa9cmt", 0), (b"data", 8)):  # skip: a version and flags
            while True:
                f.seek(at)
                head = f.read(16)
                size, start = int.from_bytes(head[:4], "big"), at + 8
                if size == 1:  # a long box has its length after its name
                    size, start = int.from_bytes(head[8:], "big"), at + 16
                after = at + size if size else end  # 0: until the end
                if not start <= after <= end:
                    return None
                if head[4:8] == wanted:
                    break
                at = after
            at, end = start + skip, after
        f.seek(at)
        return f.read(min(max(end - at, 0), 1000)).decode("utf-8", "replace")
