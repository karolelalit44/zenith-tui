
from __future__ import annotations

_CRLF = "\r\n"


def split_physical_lines(text: str) -> list[str]:
    return text.splitlines(keepends=True)


def line_body(line: str) -> str:
    if line.endswith(_CRLF):
        return line[:-2]
    if line.endswith(("\n", "\r")):
        return line[:-1]
    return line


def line_terminator(line: str) -> str:
    if line.endswith(_CRLF):
        return _CRLF
    if line.endswith("\n"):
        return "\n"
    if line.endswith("\r"):
        return "\r"
    return ""


def dominant_terminator(lines: list[str]) -> str:
    crlf = sum(1 for line in lines if line.endswith(_CRLF))
    return _CRLF if crlf > len(lines) - crlf else "\n"


def local_terminator(text: str, index: int) -> str:
    line_start = text.rfind("\n", 0, index) + 1
    line_end = text.find("\n", index)
    if line_end != -1:
        return _CRLF if line_end > line_start and text[line_end - 1] == "\r" else "\n"
    if line_start >= 2 and text[line_start - 1] == "\n" and text[line_start - 2] == "\r":
        return _CRLF
    if line_start >= 1 and text[line_start - 1] == "\n":
        return "\n"
    return dominant_terminator(split_physical_lines(text))


def terminated(new_text: str, term: str, *, tail_newline: bool) -> list[str]:
    if new_text == "":
        return []
    lines = split_physical_lines(new_text)
    close_last = tail_newline or line_terminator(lines[-1]) != ""
    out: list[str] = []
    for i, line in enumerate(lines):
        body = line_body(line)
        out.append(body + term if i < len(lines) - 1 or close_last else body)
    return out


def crlf_normalized_with_offsets(text: str) -> tuple[str, list[int]]:
    chars: list[str] = []
    offsets: list[int] = []
    i = 0
    n = len(text)
    while i < n:
        ch = text[i]
        if ch == "\r" and i + 1 < n and text[i + 1] == "\n":
            chars.append("\n")
            offsets.append(i)
            i += 2
            continue
        chars.append(ch)
        offsets.append(i)
        i += 1
    return "".join(chars), offsets


def map_offset(text: str, offsets: list[int], normalized_index: int) -> int:
    if normalized_index >= len(offsets):
        return len(text)
    return offsets[normalized_index]
