from __future__ import annotations

import copy
import hashlib
import json
from collections.abc import Iterable, Mapping
from dataclasses import dataclass

CONTEXT_SLOT_ORDER = (
    "system",
    "repo_map",
    "plan",
    "summary",
    "history",
    "user",
)


@dataclass(frozen=True)
class ContextSlot:
    name: str
    role: str
    messages: tuple[dict, ...]
    fingerprint: str
    revision: int

    @property
    def content(self) -> str:
        return "\n\n".join(str(message.get("content") or "") for message in self.messages)


@dataclass(frozen=True)
class ContextSlotDiff:
    added: tuple[str, ...] = ()
    changed: tuple[str, ...] = ()
    removed: tuple[str, ...] = ()
    unchanged: tuple[str, ...] = ()

    @property
    def has_changes(self) -> bool:
        return bool(self.added or self.changed or self.removed)


def _normalize_payload(payload: Mapping[str, object] | Iterable[Mapping[str, object]]) -> tuple[dict, ...]:
    payloads: tuple[Mapping[str, object], ...]
    if isinstance(payload, Mapping):
        payloads = (payload,)
    else:
        payloads = tuple(payload)
    return tuple(copy.deepcopy(dict(message)) for message in payloads)


def _fingerprint(role: str, payload: tuple[dict, ...]) -> str:
    canonical = json.dumps(
        {"role": role, "messages": payload},
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
        default=str,
    )
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def _ordered_names(names: Iterable[str]) -> tuple[str, ...]:
    present = set(names)
    ordered = [name for name in CONTEXT_SLOT_ORDER if name in present]
    ordered.extend(sorted(present.difference(CONTEXT_SLOT_ORDER)))
    return tuple(ordered)


class ContextSlotRegistry:
    """Session-scoped, ordered context slots with diffable revisions."""

    def __init__(self, max_scopes: int = 128) -> None:
        self._slots: dict[str, dict[str, ContextSlot]] = {}
        self._diffs: dict[str, ContextSlotDiff] = {}
        self._scope_order: list[str] = []
        self._max_scopes = max(1, int(max_scopes))

    def clear_scope(self, scope: str) -> None:
        self._slots.pop(scope, None)
        self._diffs.pop(scope, None)
        if scope in self._scope_order:
            self._scope_order.remove(scope)

    def _touch_scope(self, scope: str) -> None:
        if scope in self._scope_order:
            self._scope_order.remove(scope)
        self._scope_order.append(scope)
        while len(self._scope_order) > self._max_scopes:
            evicted = self._scope_order.pop(0)
            self._slots.pop(evicted, None)
            self._diffs.pop(evicted, None)

    def refresh_slots(
        self,
        scope: str,
        definitions: Iterable[tuple[str, str, Mapping[str, object] | Iterable[Mapping[str, object]]]],
    ) -> ContextSlotDiff:
        self._touch_scope(scope)
        current = self._slots.setdefault(scope, {})
        next_slots: dict[str, ContextSlot] = {}
        added: list[str] = []
        changed: list[str] = []
        unchanged: list[str] = []

        for name, role, payload in definitions:
            normalized = _normalize_payload(payload)
            fingerprint = _fingerprint(role, normalized)
            previous = current.get(name)
            if previous is None:
                revision = 1
                added.append(name)
            elif previous.role == role and previous.fingerprint == fingerprint:
                revision = previous.revision
                unchanged.append(name)
            else:
                revision = previous.revision + 1
                changed.append(name)
            next_slots[name] = ContextSlot(
                name=name,
                role=role,
                messages=normalized,
                fingerprint=fingerprint,
                revision=revision,
            )

        removed = [name for name in current if name not in next_slots]
        diff = ContextSlotDiff(
            added=_ordered_names(added),
            changed=_ordered_names(changed),
            removed=_ordered_names(removed),
            unchanged=_ordered_names(unchanged),
        )
        self._slots[scope] = next_slots
        self._diffs[scope] = diff
        return diff

    def get_slot(self, scope: str, name: str) -> ContextSlot | None:
        return self._slots.get(scope, {}).get(name)

    def get_slots(self, scope: str) -> tuple[ContextSlot, ...]:
        current = self._slots.get(scope, {})
        return tuple(current[name] for name in _ordered_names(current))

    def get_diff(self, scope: str) -> ContextSlotDiff:
        return self._diffs.get(scope, ContextSlotDiff())

    def compose_messages(self, scope: str) -> list[dict]:
        messages: list[dict] = []
        for slot in self.get_slots(scope):
            messages.extend(copy.deepcopy(list(slot.messages)))
        return messages
