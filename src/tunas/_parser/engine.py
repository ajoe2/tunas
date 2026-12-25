"""Shared parse-engine base for the SDIF (`.cl2`) and Hy-Tek (`.hy3`) readers.

`_BaseEngine` owns the line loop, record padding, diagnostics and typed field
helpers; each format subclass supplies its state, record width and dispatch.
"""

from __future__ import annotations

import datetime
import math
from collections import Counter
from collections.abc import Iterable
from enum import StrEnum
from typing import ClassVar, NoReturn

from tunas._parser.diagnostics import IssueKind, ParseReport, ParseWarning, Severity
from tunas._parser.fields import (
    Record,
    code_value,
    course_value,
    date_value,
    int_value,
    time_value,
)
from tunas._parser.state import PendingSplit
from tunas.enums import Citizenship, Course, ResultStatus, Sex, SplitType, Stroke
from tunas.event import Event
from tunas.exceptions import ParseError
from tunas.geography import Country
from tunas.models import (
    CitizenshipOrCountry,
    IndividualSwim,
    Meet,
    MeetResult,
    Relay,
    SourceFile,
    Split,
    Swimmer,
)
from tunas.time import Time

# A byte-order mark as it reaches the first line: decoded (U+FEFF), or a UTF-8
# BOM read with the default single-byte CP-1252 decoding, which makes it "ï»¿".
_BOMS = ("﻿", "ï»¿")


# Splits that aren't times: `0.00` if none was recorded, and `99999.00` for one too big
# for a `.hy3` field, which a timing system's fault left behind.
_NOT_A_SPLIT = (Time(0), Time(9_999_900))


def split_recorded(val: Time | ResultStatus | None) -> bool:
    """False for a split slot that holds a placeholder instead of a time."""
    return val not in _NOT_A_SPLIT


def _unit_by_pace(
    race: int, time: Time, splits: list[PendingSplit], units: tuple[float, ...]
) -> float | None:
    """The unit that puts a swim's last split nearest to where its pace says it was."""
    for split in reversed(splits):
        if isinstance(split.time, Time) and split.counter and split.time < time:
            counter = split.counter
            distance = race * split.time.centiseconds / time.centiseconds
            return min(units, key=lambda unit: abs(math.log(counter * unit / distance)))
    return None


class _BaseEngine:
    """Stateful fixed-width parser; ``parse_source`` resets all per-file state."""

    #: Total record width (data + any trailing checksum).
    RECORD_WIDTH: ClassVar[int]
    #: Public reader name, used in the bytes-source error message.
    READER: ClassVar[str]

    def __init__(self, *, strict: bool) -> None:
        self.strict = strict
        self.report = ParseReport()
        self.meets: list[Meet] = []
        self.source = "<stream>"
        self.source_file: SourceFile | None = None
        self.file_counts: Counter[str] = Counter()
        self.meets_this_file = 0

    # -- public driver ----------------------------------------------------- #

    def parse_source(self, lines: Iterable[object], source: str) -> None:
        """Parse one file/stream's lines into a fresh ``meets``/``report`` pair."""
        self.source = source
        self.meets = []
        self.report = ParseReport()
        self.report.files_read += 1
        self.source_file = None
        self.file_counts = Counter()
        self.meets_this_file = 0
        self._reset_state()

        first = True
        for line_no, raw in enumerate(lines, start=1):
            if not isinstance(raw, str):
                raise TypeError(f"{self.READER} requires a text source yielding str, not bytes")
            if first:
                for bom in _BOMS:
                    raw = raw.removeprefix(bom)
                first = False
            self._feed(raw, line_no)
        self._finish_file()

    # -- per-format hooks (overridden by subclasses) ----------------------- #

    def _reset_state(self) -> None:
        """Clear per-file/per-meet state at the start of each file."""

    def _feed(self, raw: str, line_no: int) -> None:
        """Handle one raw line. Subclasses build the record and dispatch it."""
        raise NotImplementedError  # pragma: no cover - always overridden

    def _finish_file(self) -> None:
        """Flush any pending state at end of file."""

    def _sized_record(self, line: str, line_no: int) -> Record | None:
        """Right-pad a line to ``RECORD_WIDTH``, or skip it if too long."""
        width = self.RECORD_WIDTH
        if len(line) > width:
            self._emit(
                self.source,
                line_no,
                line[0:2] or None,
                None,
                None,
                None,
                Severity.SKIPPED,
                IssueKind.BAD_LENGTH,
                f"line is {len(line)} chars (> {width})",
                line,
            )
            return None
        return Record(line.ljust(width), line_no, self.source)

    # -- diagnostics ------------------------------------------------------- #

    def _emit(
        self,
        source: str,
        line_no: int,
        record_type: str | None,
        field: str | None,
        column: str | None,
        mandatory: str | None,
        severity: Severity,
        kind: IssueKind,
        reason: str,
        raw_line: str,
    ) -> None:
        """Record one diagnostic, or raise :class:`ParseError` if FATAL or ``strict``."""
        warning = ParseWarning(
            source=source,
            line_no=line_no,
            record_type=record_type,
            field=field,
            column=column,
            mandatory=mandatory,
            severity=severity,
            kind=kind,
            reason=reason,
            raw_line=raw_line[:200],
        )
        if severity is Severity.FATAL or self.strict:
            raise ParseError(warning)
        self.report.warnings.append(warning)
        if severity is Severity.SKIPPED:
            self.report.records_skipped += 1
        elif severity is Severity.RECOVERED and kind is not IssueKind.COUNT_MISMATCH:
            self.report.fields_recovered += 1

    def _warn(
        self,
        rec: Record,
        field: str | None,
        column: str | None,
        mandatory: str | None,
        severity: Severity,
        kind: IssueKind,
        reason: str,
    ) -> None:
        self._emit(
            rec.source,
            rec.line_no,
            rec.type,
            field,
            column,
            mandatory,
            severity,
            kind,
            reason,
            rec.line,
        )

    def _skip_orphan(self, rec: Record, reason: str) -> None:
        """Skip a record that arrived without its required parent context."""
        self._warn(rec, None, None, None, Severity.SKIPPED, IssueKind.ORPHANED, reason)

    def _fatal(
        self, rec: Record, field: str, column: str, mandatory: str, kind: IssueKind, reason: str
    ) -> NoReturn:
        self._warn(rec, field, column, mandatory, Severity.FATAL, kind, reason)
        raise AssertionError("unreachable")  # pragma: no cover - FATAL always raises

    # -- typed field helpers ----------------------------------------------- #

    def _require_text(self, rec: Record, start: int, length: int, field: str, column: str) -> str:
        v = rec.text(start, length)
        if v is None:
            self._fatal(rec, field, column, "M1", IssueKind.MISSING, f"missing {field}")
        return v

    def _require_code[E: StrEnum](
        self, rec: Record, start: int, length: int, enum_cls: type[E], field: str, column: str
    ) -> E:
        tag, val = code_value(rec.raw(start, length), enum_cls)
        if tag == "blank":
            self._fatal(rec, field, column, "M1", IssueKind.MISSING, f"missing {field}")
        if tag == "unknown":
            self._fatal(
                rec,
                field,
                column,
                "M1",
                IssueKind.UNKNOWN_CODE,
                f"unknown {field} code {rec.raw(start, length).strip()!r}",
            )
        assert val is not None
        return val

    def _code[E: StrEnum](
        self,
        rec: Record,
        start: int,
        length: int,
        enum_cls: type[E],
        field: str,
        column: str,
        mandatory: str | None,
    ) -> E | None:
        tag, val = code_value(rec.raw(start, length), enum_cls)
        if tag == "unknown":
            self._warn(
                rec,
                field,
                column,
                mandatory,
                Severity.RECOVERED,
                IssueKind.UNKNOWN_CODE,
                f"unknown {field} code {rec.raw(start, length).strip()!r}",
            )
        return val

    def _date(
        self, rec: Record, start: int, length: int, field: str, column: str, mandatory: str | None
    ) -> datetime.date | None:
        tag, val = date_value(rec.raw(start, length))
        if tag == "bad":
            self._warn(
                rec,
                field,
                column,
                mandatory,
                Severity.RECOVERED,
                IssueKind.MALFORMED,
                f"malformed {field} date {rec.raw(start, length).strip()!r}",
            )
        elif tag == "blank" and mandatory == "M2":
            self._warn(
                rec,
                field,
                column,
                mandatory,
                Severity.RECOVERED,
                IssueKind.MISSING,
                f"missing {field}",
            )
        return val

    def _opt_int(self, rec: Record, start: int, length: int) -> int | None:
        return int_value(rec.raw(start, length))[1]

    def _require_int(self, rec: Record, start: int, length: int, field: str, column: str) -> int:
        val = int_value(rec.raw(start, length))[1]
        if val is None:
            self._fatal(rec, field, column, "M1", IssueKind.MALFORMED, f"missing/malformed {field}")
        return val

    def _opt_time(self, rec: Record, start: int, length: int = 8) -> Time | None:
        val = time_value(rec.raw(start, length))[1]
        return val if isinstance(val, Time) else None

    def _opt_course(self, rec: Record, start: int) -> Course | None:
        return course_value(rec.raw(start, 1))[1]

    def _citizenship(self, rec: Record, start: int, length: int) -> CitizenshipOrCountry | None:
        v = rec.raw(start, length).strip()
        if not v:
            return None
        try:
            return Citizenship(v)
        except ValueError:
            pass
        try:
            return Country(v)
        except ValueError:
            self._warn(
                rec,
                "citizenship",
                f"{start}/{length}",
                None,
                Severity.RECOVERED,
                IssueKind.UNKNOWN_CODE,
                f"unknown citizenship {v!r}",
            )
            return None

    # -- shared assembly helpers ------------------------------------------- #

    def _attach_swimmer(self, meet: Meet, swimmer: Swimmer) -> None:
        """Link a new swimmer into its meet (and club, if attached) and count it."""
        meet.swimmers.append(swimmer)
        if swimmer.club is not None:
            swimmer.club.swimmers.append(swimmer)
        self.report.swimmers_parsed += 1

    @staticmethod
    def _attach_result(meet: Meet, result: MeetResult) -> None:
        """Link a result into its meet (and club, if attached); the caller counts it."""
        meet.results.append(result)
        if result.club is not None:
            result.club.results.append(result)

    @staticmethod
    def _entry_course(
        distance: int | None, stroke: Stroke | None, *candidates: Course | None
    ) -> Course | None:
        """Pick the course an unswum entry is in: the first candidate the event exists in.

        Candidates are in priority order (meet course, then seed courses). The event
        check matters because some exports mislabel the meet course (1997-98 CL II
        entries files mark yards meets ``L``). Falls back to the first known candidate
        so the caller's unresolvable-event warning names it.
        """
        known = [c for c in candidates if c is not None]
        if distance is not None and stroke is not None:
            for course in known:
                if Event.find(distance, stroke, course) is not None:
                    return course
        return known[0] if known else None

    def _resolve_event(
        self,
        rec: Record,
        *,
        distance: int | None,
        stroke: Stroke | None,
        sex: Sex | None,
        course: Course | None,
        field: str,
        column: str,
        mandatory: str,
        noun: str,
        distance_display: str,
        stroke_display: str,
        extra_ok: bool = True,
    ) -> Event | None:
        """Resolve the event, or warn (SKIPPED) and return None.

        A missing component or a falsy ``extra_ok`` (a format-specific guard such as a
        bad age range) makes the event unresolvable.
        """
        event = (
            Event.find(distance, stroke, course)
            if extra_ok
            and distance is not None
            and stroke is not None
            and sex is not None
            and course is not None
            else None
        )
        if event is None:
            self._warn(
                rec,
                field,
                column,
                mandatory,
                Severity.SKIPPED,
                IssueKind.UNKNOWN_CODE,
                f"unresolvable {noun} (distance={distance_display} "
                f"stroke={stroke_display} course={course})",
            )
        return event

    def _place_splits(
        self,
        result: IndividualSwim | Relay,
        splits: list[PendingSplit],
        units: tuple[float, ...],
        usual_unit: float,
    ) -> None:
        """Add a swim's splits, working out the distance that one counter is worth.

        The last split is the finish, at the race distance, so the unit is the race
        distance over its counter. That has to be one of ``units``; if it isn't, touches
        were missed and the unit is ``usual_unit``. When a timing system ran on after the
        race, the finish time also appears earlier, so the first split that has it and
        gives a possible unit wins.

        Team Manager files can stop before the finish. The unit is then the one that fits
        the swimmer's pace best.
        """
        race = result.event.distance
        last = splits[-1]
        finish: int | None = len(splits) - 1
        unit = usual_unit
        malformed = last.recorded and not isinstance(last.time, Time)
        if result.time is not None and last.time != result.time and not malformed:
            finish = None
            unit = _unit_by_pace(race, result.time, splits, units) or usual_unit
        else:
            for i, split in enumerate(splits):
                same_time = isinstance(split.time, Time) and split.time == last.time
                if not (split is last or same_time) or not split.counter:
                    continue
                if race / split.counter in units:
                    finish, unit = i, race / split.counter
                    break
        # Anything after the finish belongs to the next race.
        for i, split in enumerate(splits if finish is None else splits[: finish + 1]):
            distance = race if i == finish else round(split.counter * unit)
            if not split.recorded or (i != finish and distance >= race):
                continue
            if result.splits and result.splits[-1].distance == distance:
                continue  # some files write every split twice
            self._append_split(
                split.record,
                result.splits,
                distance,
                split.time,
                SplitType.CUMULATIVE,
                column=split.column,
            )

    def _append_split(
        self,
        rec: Record,
        target: list[Split],
        distance: int,
        val: Time | ResultStatus | None,
        split_type: SplitType,
        *,
        column: str | None = None,
    ) -> None:
        """Append and count one split; a bad time or outcome code becomes ``time=None``.

        Some exporters write ``DQ`` in the split after a disqualification. The caller
        filters out blank slots.
        """
        if isinstance(val, Time):
            target.append(Split(distance=distance, time=val, split_type=split_type))
        else:
            reason = (
                f"split time is an outcome code {val.value!r}, not a time"
                if isinstance(val, ResultStatus)
                else "malformed split time"
            )
            self._warn(
                rec,
                "split_time",
                column,
                None,
                Severity.RECOVERED,
                IssueKind.MALFORMED,
                reason,
            )
            target.append(Split(distance=distance, time=None, split_type=split_type))
        self.report.splits_parsed += 1
