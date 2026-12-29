"""Private CLI workspace. Reject links, shared permissions and foreign ownership."""
from contextlib import contextmanager
import os
from pathlib import Path
import stat


@contextmanager
def workspace(path):
    flags = os.O_DIRECTORY | os.O_NOFOLLOW | os.O_RDONLY
    fd = os.open("/", flags)
    try:
        for part in path.absolute().parts[1:]:
            if part == "..":
                raise ValueError("parent traversal")
            try:
                child = os.open(part, flags, dir_fd=fd)
            except FileNotFoundError:
                os.mkdir(part, 0o700, dir_fd=fd)
                child = os.open(part, flags, dir_fd=fd)
            os.close(fd)
            fd = child
        info = os.fstat(fd)
        if info.st_uid != os.geteuid() or info.st_mode & 0o077:
            raise ValueError("private directory required")
        # Pin the opened directory even if an ancestor is renamed.
        root = Path("/proc/self/fd")/str(fd)
        for name in os.listdir(fd):
            entry = os.stat(name, dir_fd=fd, follow_symlinks=False)
            if not stat.S_ISREG(entry.st_mode) and not stat.S_ISDIR(entry.st_mode):
                raise ValueError("unsafe directory entry")
            if name.startswith(("observations.sqlite","synthetic-v4.sqlite","signed-v5.sqlite","mixed-v1.sqlite","mixed-v2.sqlite","sources.sqlite")):
                if (not stat.S_ISREG(entry.st_mode) or entry.st_nlink != 1
                        or entry.st_uid != os.geteuid() or entry.st_mode & 0o077):
                    raise ValueError("unsafe database")
        yield root
    finally:
        os.close(fd)
