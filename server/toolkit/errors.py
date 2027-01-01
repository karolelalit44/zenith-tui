
from __future__ import annotations

import errno
from typing import Final

NOT_FOUND: Final = "not_found"
PERMISSION: Final = "permission"
LOCKED: Final = "locked"
READ_ONLY: Final = "read_only"
IS_DIRECTORY: Final = "is_directory"
NOT_DIRECTORY: Final = "not_directory"
NO_SPACE: Final = "no_space"
ENCODING: Final = "encoding"
IS_BINARY: Final = "is_binary"
CONFLICT: Final = "conflict"
TIMEOUT: Final = "timeout"
IO_ERROR: Final = "io_error"

_ERRNO_CATEGORY: Final[dict[int, str]] = {
    errno.ENOENT: NOT_FOUND,
    errno.EACCES: PERMISSION,
    errno.EPERM: PERMISSION,
    errno.EROFS: READ_ONLY,
    errno.EISDIR: IS_DIRECTORY,
    errno.ENOTDIR: NOT_DIRECTORY,
    errno.ENOSPC: NO_SPACE,
    errno.EDQUOT: NO_SPACE,
    errno.ETXTBSY: LOCKED,
    errno.EBUSY: LOCKED,
}

_WINERROR_CATEGORY: Final[dict[int, str]] = {
    2: NOT_FOUND,
    3: NOT_FOUND,
    5: PERMISSION,
    19: READ_ONLY,
    21: IS_DIRECTORY,
    32: LOCKED,
    33: LOCKED,
    39: NOT_DIRECTORY,
    112: NO_SPACE,
}

_RECOVERY: Final[dict[str, str]] = {
    NOT_FOUND: (
        "The path does not exist. Re-check the spelling, or list the parent "
        "directory to see what is actually there."
    ),
    PERMISSION: (
        "Access was denied by the filesystem. This will not succeed on retry. "
        "The file may be owned by another user or protected by the OS; choose a "
        "different location, or report it to the user."
    ),
    LOCKED: (
        "Another process is holding the file open. Retrying immediately will "
        "fail the same way. Wait for the other process to release it, or write "
        "to a different file."
    ),
    READ_ONLY: (
        "The location is read-only. Retrying cannot help. Write elsewhere and "
        "report the constraint to the user."
    ),
    IS_DIRECTORY: (
        "The path is a directory, not a file. Use list_dir to inspect it, or "
        "pass a path inside it."
    ),
    NOT_DIRECTORY: (
        "A path component is a file, not a directory. The target cannot exist "
        "at this path; choose a different location."
    ),
    NO_SPACE: (
        "The volume is out of space. Retrying will not help until space is "
        "freed; report this to the user."
    ),
    ENCODING: (
        "The file is not valid UTF-8 text. It is refused rather than rewritten, "
        "so no bytes were lost. Re-encode it to UTF-8 first, or operate on it "
        "with a tool that preserves its encoding."
    ),
    CONFLICT: (
        "The file changed on disk since it was read. Re-read it to obtain the "
        "current content, then reapply the change."
    ),
    TIMEOUT: "The operation exceeded its time budget and was stopped.",
    IO_ERROR: (
        "The filesystem operation failed. Re-reading the file will show "
        "whether it landed; retry only if the state is unclear."
    ),
}

_DESCRIPTION: Final[dict[str, str]] = {
    NOT_FOUND: "path does not exist",
    PERMISSION: "permission denied by the filesystem",
    LOCKED: "file is locked by another process",
    READ_ONLY: "location is read-only",
    IS_DIRECTORY: "path is a directory, not a file",
    NOT_DIRECTORY: "path component is not a directory",
    NO_SPACE: "no space left on the volume",
    ENCODING: "file is not valid UTF-8 text",
    IS_BINARY: "file is binary, not text",
    CONFLICT: "file changed on disk since it was read",
    TIMEOUT: "operation timed out",
    IO_ERROR: "filesystem operation failed",
}


def classify(exc: BaseException) -> str:
    if isinstance(exc, UnicodeDecodeError | UnicodeEncodeError):
        return ENCODING
    if isinstance(exc, TimeoutError):
        return TIMEOUT
    if isinstance(exc, OSError):
        win_error = getattr(exc, "winerror", None)
        if isinstance(win_error, int) and win_error in _WINERROR_CATEGORY:
            return _WINERROR_CATEGORY[win_error]
        if exc.errno in _ERRNO_CATEGORY:
            return _ERRNO_CATEGORY[exc.errno]
        if isinstance(exc, IsADirectoryError):
            return IS_DIRECTORY
        if isinstance(exc, NotADirectoryError):
            return NOT_DIRECTORY
        if isinstance(exc, FileNotFoundError):
            return NOT_FOUND
        if isinstance(exc, PermissionError):
            return PERMISSION
        return IO_ERROR
    return IO_ERROR


def describe(exc: BaseException, *, action: str, path: str | None = None) -> str:
    category = classify(exc)
    target = f" '{path}'" if path else ""
    return (
        f"Failed to {action}{target}: {_DESCRIPTION.get(category, category)}. "
        f"{_RECOVERY.get(category, _RECOVERY[IO_ERROR])}"
    )


def conflict_error(path: str) -> str:
    return f"Failed to write '{path}': {_DESCRIPTION[CONFLICT]}. {_RECOVERY[CONFLICT]}"

