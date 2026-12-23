"""
subfile.py
─────────────────────────────────────────────────────────────────
A subfile's own record buffer: the part of a real IBM i subfile the
RPG program's WRITE/CHAIN/READC/UPDATE opcodes see, kept separate from
rendering (render_format, interpreter.py) and from DDS parsing (dds.py).

Relative record numbers are 1-based, assigned in WRITE order, and
never reused -- the same as a real subfile, which has no DELETE and
does not renumber existing records just because an earlier one is
never touched again.
─────────────────────────────────────────────────────────────────
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Optional


@dataclass
class Subfile:
    """One subfile's buffer. mark_changed() is how the host reports what
    the operator typed after an EXFMT; it updates the buffer immediately
    (a real subfile's own buffer is updated by the display before the
    program ever runs READC) and queues the changed RRNs, in order, for
    READC to hand back one at a time.
    """

    records: dict[int, dict[str, object]] = field(default_factory=dict)
    next_rrn: int = 1
    last_rrn: Optional[int] = None  # the RRN CHAIN, READC or WRITE last touched, for a key-less UPDATE
    found: bool = False  # %FOUND: the last CHAIN's own result
    eof: bool = False  # %EOF: the last READC's own result
    _changed: list[int] = field(default_factory=list)  # RRNs still owed to READC, in order

    def clear(self) -> None:
        self.records.clear()
        self.next_rrn = 1
        self.last_rrn = None
        self.found = False
        self.eof = False
        self._changed.clear()

    def write(self, record: dict[str, object]) -> int:
        rrn = self.next_rrn
        self.records[rrn] = dict(record)
        self.next_rrn += 1
        self.last_rrn = rrn
        return rrn

    def chain(self, rrn: int) -> Optional[dict[str, object]]:
        rec = self.records.get(rrn)
        self.found = rec is not None
        if rec is not None:
            self.last_rrn = rrn
        return rec

    def update(self, record: dict[str, object]) -> bool:
        """UPDATEs the record CHAIN or READC last positioned on (real
        subfile UPDATE names no key of its own)."""
        if self.last_rrn is None or self.last_rrn not in self.records:
            return False
        self.records[self.last_rrn] = dict(record)
        return True

    def mark_changed(self, rows: dict[int, dict[str, str]]) -> None:
        for rrn in sorted(rows):
            held = self.records.get(rrn)
            if held is None:
                continue
            typed = rows[rrn]
            if any(str(held.get(k, "")) != str(v) for k, v in typed.items()):
                held.update(typed)
                if rrn not in self._changed:
                    self._changed.append(rrn)

    def readc(self) -> Optional[tuple[int, dict[str, object]]]:
        if not self._changed:
            self.eof = True
            return None
        rrn = self._changed.pop(0)
        self.last_rrn = rrn
        self.eof = False
        return rrn, self.records[rrn]

    def rows_in_order(self) -> list[tuple[int, dict[str, object]]]:
        return sorted(self.records.items())
