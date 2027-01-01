
from __future__ import annotations

import re
import shlex
from dataclasses import dataclass
from pathlib import Path


@dataclass
class RiskAssessment:

    is_destructive: bool
    reason: str = ""


DESTRUCTIVE_COMMANDS: set[str] = {
    "dd",
    "mkfs",
    "fdisk",
    "parted",
    "mount",
    "umount",
    "format",
    "diskpart",
    "shutdown",
    "reboot",
    "halt",
    "poweroff",
    "iptables",
    "ip",
    "ifconfig",
    "netstat",
    "pfctl",
    "route",
    "ufw",
    "firewall-cmd",
    "systemctl",
    "service",
    "chkconfig",
    "crontab",
    "at",
    "batch",
    "doas",
    "su",
    "sudo",
    "apk",
    "apt",
    "apt-cache",
    "apt-get",
    "dnf",
    "dpkg",
    "emerge",
    "home-manager",
    "makepkg",
    "opkg",
    "pacman",
    "paru",
    "pkg",
    "pkg_add",
    "pkg_delete",
    "portage",
    "rpm",
    "yay",
    "yum",
    "zypper",
    "alias",
}

_DANGEROUS_PATTERNS: list[tuple[re.Pattern[str], str]] = [
    (re.compile(r"\brm\s+(-[a-zA-Z]*r[a-zA-Z]*f|-[a-zA-Z]*f[a-zA-Z]*r)\b", re.IGNORECASE), "Recursive force delete"),
    (re.compile(r"\bdel\s+/[sfq]\b", re.IGNORECASE), "Windows force delete"),
    (re.compile(r"\bchmod\s+777\b", re.IGNORECASE), "World-writable permissions"),
    (re.compile(r"\bchmod\s+-R\s+777\b", re.IGNORECASE), "Recursive world-writable permissions"),
    (re.compile(r"\bchown\s+.*\s+/", re.IGNORECASE), "Changing ownership of root paths"),
    (re.compile(r"curl\b.*\|\s*(ba)?sh\b", re.IGNORECASE), "Piping remote content to shell"),
    (re.compile(r"wget\b.*\|\s*(ba)?sh\b", re.IGNORECASE), "Piping remote content to shell"),
    (re.compile(r"curl\b.*\|\s*sudo\s+(ba)?sh\b", re.IGNORECASE), "Sudo piping remote content to shell"),
    (re.compile(r"\bgit\s+push\s+.*--force\b", re.IGNORECASE), "Force push to remote"),
    (re.compile(r"\bgit\s+push\s+.*-f\b", re.IGNORECASE), "Force push to remote"),
    (re.compile(r"\bgit\s+reset\s+--hard\b", re.IGNORECASE), "Hard reset (loses changes)"),
    (re.compile(r"\bgit\s+clean\s+-fd\b", re.IGNORECASE), "Git clean untracked files"),
    (re.compile(r"\bgit\s+checkout\s+.*\s+--force\b", re.IGNORECASE), "Force checkout (discards changes)"),
]


def _extract_first_command(command: str) -> str:
    for sep in ("&&", "||", ";", "|"):
        if sep in command:
            command = command.split(sep)[0]
    command = command.strip()
    try:
        parts = shlex.split(command)
    except ValueError:
        parts = command.split()
    if not parts:
        return ""
    return Path(parts[0]).name


def _is_destructive_command(cmd: str) -> bool:
    return cmd in DESTRUCTIVE_COMMANDS


def assess_command(command: str) -> RiskAssessment:
    if not command or not command.strip():
        return RiskAssessment(is_destructive=False)

    cmd = _extract_first_command(command)

    if _is_destructive_command(cmd):
        return RiskAssessment(
            is_destructive=True,
            reason=f"Command '{cmd}' is destructive and blocked",
        )

    normalized = command.strip().lower()
    for pattern, reason in _DANGEROUS_PATTERNS:
        if pattern.search(normalized):
            return RiskAssessment(is_destructive=True, reason=reason)

    return RiskAssessment(is_destructive=False)
