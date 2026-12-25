"""Hy-Tek `.hy3` parse engine: assembles the same object graph as the SDIF reader.

Only fields confirmed by the reverse-engineered `.hy3` specification are parsed
(see ``docs/formats/hy3_format.md``). Unlike SDIF — which packs an athlete, their
entry, and their result into one `D0` — `.hy3` splits these across `D1` / `E1` /
`E2` records, so each entry (`E1`/`F1`) is buffered until its result (`E2`/`F2`).
An entry that no result follows — every entry in an entries / psych-sheet file —
is emitted as a ``ResultStatus.ENTERED`` swim.
"""

from __future__ import annotations

import datetime
from collections.abc import Callable
from typing import ClassVar, TypedDict

from tunas._parser.checksum import RECORD_WIDTH as HY3_RECORD_WIDTH
from tunas._parser.diagnostics import IssueKind, Severity
from tunas._parser.engine import _BaseEngine
from tunas._parser.fields import Record, decimal_value, time_value
from tunas._parser.state import Hy3Entry, Hy3RelayEntry, Hy3Split, Hy3State
from tunas.enums import (
    AttachStatus,
    Course,
    Hy3FileType,
    RelayLegOrder,
    ResultStatus,
    Session,
    Sex,
    SplitType,
    Stroke,
)
from tunas.event import Event
from tunas.geography import LSC
from tunas.models import (
    Club,
    IndividualSwim,
    Meet,
    MeetResult,
    Relay,
    RelaySwim,
    SourceFile,
    Swimmer,
)
from tunas.time import Time

# Hy-Tek stroke letter (E1/F1 col 22) -> Stroke. Diving (F/G/H) maps nowhere, so
# those events stay unresolvable and are skipped like any non-swim event.
_STROKE: dict[str, Stroke] = {
    "A": Stroke.FREESTYLE,
    "B": Stroke.BACKSTROKE,
    "C": Stroke.BREASTSTROKE,
    "D": Stroke.BUTTERFLY,
    "E": Stroke.INDIVIDUAL_MEDLEY,
}
_RELAY_STROKE: dict[str, Stroke] = {
    "A": Stroke.FREESTYLE_RELAY,
    "B": Stroke.BACKSTROKE_RELAY,
    "C": Stroke.BREASTSTROKE_RELAY,
    "D": Stroke.BUTTERFLY_RELAY,
    "E": Stroke.MEDLEY_RELAY,
}

# Hy-Tek event-sex letter (E1/F1 col 15) -> SDIF Sex.
_EVENT_SEX: dict[str, Sex] = {
    "W": Sex.FEMALE,  # Women
    "G": Sex.FEMALE,  # Girls
    "F": Sex.FEMALE,  # Female — Team Manager exports (A1 `02` / `09`)
    "M": Sex.MALE,  # Men
    "B": Sex.MALE,  # Boys
    "X": Sex.MIXED,
}

# E2/F2 round letter (col 3) -> Session. Team Manager "Exported Results" files (A1
# `09`) write `T` for a single timed swim, which is read as a (timed) final.
_ROUND: dict[str, Session] = {
    "P": Session.PRELIMS,
    "S": Session.SEMI_FINALS,
    "F": Session.FINALS,
    "T": Session.FINALS,
}
# Rounds in the order they are swum: an event's points belong to the last one.
_ROUND_ORDER = (Session.PRELIMS, Session.SEMI_FINALS, Session.SWIM_OFFS, Session.FINALS)
_QUALIFYING_ROUNDS = (Session.PRELIMS, Session.SEMI_FINALS)

# E2/F2 result-status flag (col 13) -> (status, time_is_valid). A blank flag is a
# normal finish. DNF and NS carry no time; a DQ retains its own.
_SCRATCHED_NEXT = "S"
_STATUS: dict[str, tuple[ResultStatus, bool]] = {
    "": (ResultStatus.OK, True),
    "Q": (ResultStatus.DQ, True),
    "D": (ResultStatus.DNF, False),
    "F": (ResultStatus.NS, False),  # declared false start
    "R": (ResultStatus.NS, False),  # a scratch if the entry says so (E1/F1 col 80)
    _SCRATCHED_NEXT: (ResultStatus.OK, True),  # a good swim, then scratched the next round
}

# F3 leg/slot character (slot offset 13) -> leg order; others are alternates.
_LEG_ORDER: dict[str, RelayLegOrder] = {
    "1": RelayLegOrder.LEG_1,
    "2": RelayLegOrder.LEG_2,
    "3": RelayLegOrder.LEG_3,
    "4": RelayLegOrder.LEG_4,
}

# Known record types carrying no confirmed field that maps to the model: the
# team mailing address (all inferred), the coach/contact name records written by
# Team Manager (C4/C5) and Meet Manager entries exports (C6/C7), and the rare
# undocumented team block.
_IGNORED = {"C2", "C4", "C5", "C6", "C7", "C8"}

# Records that may follow a buffered entry as part of the same swim: its result
# (E2/F2) or, for an entered relay with no result, its athletes (F3).
_ENTRY_RESULT = "E2"
_RELAY_ENTRY_FOLLOWERS = {"F2", "F3"}

# Backup/watch-time start columns on E2/F2 (each 7 wide).
_BACKUP_COLS = (38, 46, 54)

# F2 start column (each 5 wide) of a leg's takeoff time: the lead-off swimmer's
# reaction time, then the three exchanges.
_TAKEOFF_COLS: dict[RelayLegOrder, int] = {
    RelayLegOrder.LEG_1: 83,
    RelayLegOrder.LEG_2: 88,
    RelayLegOrder.LEG_3: 93,
    RelayLegOrder.LEG_4: 98,
}

# E1/F1 event age range (min cols 23-25, max 26-28). Open-ended groups use
# sentinels that map to None, matching how `.cl2` represents an open bound.
_AGE_OPEN_LOW = 0  # "& Under" — no lower bound
_AGE_OPEN_HIGH = 109  # "& Over" — no upper bound

# G1 split layout: up to eleven 11-char blocks starting at column 3.
_SPLITS_PER_RECORD = 11
_SPLIT_WIDTH = 11
_FIRST_SPLIT_COL = 3
# A split's distance is a counter in a unit the file doesn't state: usually 25 yards or
# meters (long course included), otherwise one of these.
_SPLIT_UNITS = (6.25, 12.5, 25.0, 50.0)
_USUAL_SPLIT_UNIT = 25.0


def _find_finish(event: Event, counters: list[int], splits: list[Hy3Split]) -> tuple[int, float]:
    """The index of a swim's finish among its splits, and the distance one counter is worth.

    The last split is the finish, at the race distance, which gives the unit. When a
    timing system ran on after the race, the finish time also appears earlier, so the
    first split that has it and gives a possible unit wins.
    """
    # In a 25-length pool, a system that counts 50s has odd counters. A 50 from even
    # ones means that the pads missed the last touches.
    no_fifties = event.course is not Course.LCM and all(c % 2 == 0 for c in counters)
    last = splits[-1]
    for i, split in enumerate(splits):
        is_finish = split is last or (isinstance(split.time, Time) and split.time == last.time)
        if not is_finish or not counters[i]:
            continue
        unit = event.distance / counters[i]
        if unit in _SPLIT_UNITS and not (unit == 50 and no_fifties):
            return i, unit
    return len(splits) - 1, _USUAL_SPLIT_UNIT


# F3 athlete layout: up to eight 13-char slots starting at column 3.
_SLOTS_PER_RECORD = 8
_SLOT_WIDTH = 13
_FIRST_SLOT_COL = 3


class _Seeds(TypedDict):
    """An entry's seed fields, as parsed from an `E1`/`F1` record."""

    seed_time: Time | None
    seed_course: Course | None
    converted_seed_time: Time | None
    converted_seed_course: Course | None


class _Outcome(TypedDict):
    """The result fields that `E2` and `F2` hold in the same columns."""

    session: Session
    status: ResultStatus
    time: Time | None
    heat: int | None
    lane: int | None
    rank: int | None
    dq_code: str | None
    backup_times: tuple[Time, ...]
    scratched_final: bool


class _Hy3Engine(_BaseEngine):
    """Stateful Hy-Tek parser."""

    RECORD_WIDTH: ClassVar[int] = HY3_RECORD_WIDTH
    READER: ClassVar[str] = "read_hy3"

    def __init__(self, *, strict: bool) -> None:
        super().__init__(strict=strict)
        self.state: Hy3State | None = None

    # -- per-file hooks ---------------------------------------------------- #

    def _reset_state(self) -> None:
        self.state = None

    def _feed(self, raw: str, line_no: int) -> None:
        line = raw.rstrip("\r\n")
        if not line.strip():
            return
        rec = self._sized_record(line, line_no)
        if rec is None:
            return
        self.file_counts[rec.type] += 1

        # A swim's splits are placed together, once its last `G1` has been read.
        if rec.type != "G1":
            self._flush_splits()
        # A buffered entry whose result doesn't come next is unswum: emit it before
        # this record changes the athlete/team context.
        if rec.type != _ENTRY_RESULT:
            self._flush_entry()
        if rec.type not in _RELAY_ENTRY_FOLLOWERS:
            self._flush_relay_entry()

        # The checksum (cols 129-130) is not validated; see `checksum.py`.
        handler = _HANDLERS.get(rec.type)
        if handler is None:
            if rec.type not in _IGNORED:
                self._warn(
                    rec,
                    None,
                    None,
                    None,
                    Severity.SKIPPED,
                    IssueKind.UNKNOWN_RECORD,
                    f"unmodeled record type {rec.type!r}",
                )
            return
        handler(self, rec)

    def _finish_file(self) -> None:
        self._flush_splits()
        self._flush_entry()
        self._flush_relay_entry()

    # -- hy3-specific field helpers ---------------------------------------- #

    def _hy3_time(self, rec: Record, start: int, length: int) -> Time | None:
        """A `.hy3` decimal-seconds time, treating the `0.00` "no time" sentinel as None."""
        t = self._opt_time(rec, start, length)
        return t if t is not None and t.centiseconds > 0 else None

    def _time_of_day(
        self, rec: Record, start: int, length: int, field: str, column: str
    ) -> datetime.time | None:
        """Parse a `H:MM AM/PM` clock time (A1 creation time), or None."""
        raw = rec.text(start, length)
        if raw is None:
            return None
        for fmt in ("%I:%M %p", "%H:%M"):
            try:
                return datetime.datetime.strptime(raw, fmt).time()
            except ValueError:
                continue
        self._warn(
            rec,
            field,
            column,
            None,
            Severity.RECOVERED,
            IssueKind.MALFORMED,
            f"malformed time {raw!r}",
        )
        return None

    def _event_sex(self, rec: Record, col: int) -> Sex | None:
        raw = rec.raw(col, 1).strip().upper()
        if not raw:
            return None
        sex = _EVENT_SEX.get(raw)
        if sex is None:
            self._warn(
                rec,
                "event_sex",
                f"{col}/1",
                None,
                Severity.RECOVERED,
                IssueKind.UNKNOWN_CODE,
                f"unknown event sex {raw!r}",
            )
        return sex

    @staticmethod
    def _stroke(rec: Record, col: int, table: dict[str, Stroke]) -> Stroke | None:
        return table.get(rec.raw(col, 1).strip().upper())

    def _seeds(self, rec: Record) -> _Seeds:
        """The E1/F1 as-entered (cols 53-60) and converted (cols 44-51) seeds.

        A "no time" (`0.00`) seed still carries a course letter in `.hy3`; drop it,
        as SDIF does, so an NT seed reads ``(None, None)`` from either reader.
        """
        seed = self._hy3_time(rec, 53, 7)
        converted = self._hy3_time(rec, 44, 7)
        return {
            "seed_time": seed,
            "seed_course": self._opt_course(rec, 60) if seed is not None else None,
            "converted_seed_time": converted,
            "converted_seed_course": self._opt_course(rec, 51) if converted is not None else None,
        }

    def _session(self, rec: Record, entry: Hy3Entry | Hy3RelayEntry) -> Session:
        """Map the E2/F2 round letter (col 3) to a session, defaulting to finals.

        A swim-off is its own event, so its round is `F`; the entry's event type
        (E1/F1 col 96) tells it apart.
        """
        raw = rec.raw(3, 1).strip().upper()
        session = _ROUND.get(raw)
        if session is None:
            if raw:
                self._warn(
                    rec,
                    "round",
                    "3/1",
                    "M2",
                    Severity.RECOVERED,
                    IssueKind.UNKNOWN_CODE,
                    f"unknown round code {raw!r}",
                )
            return Session.FINALS
        if session is Session.FINALS and entry.record.raw(96, 1).upper() == "S":
            return Session.SWIM_OFFS
        return session

    def _rank(self, rec: Record, start: int, length: int) -> int | None:
        val = self._opt_int(rec, start, length)
        return val if val is not None and val > 0 else None

    def _event_age(self, rec: Record, start: int, open_sentinel: int) -> int | None:
        """Parse a 3-col event age bound; the open-ended sentinel maps to None."""
        val = self._opt_int(rec, start, 3)
        return None if val is None or val == open_sentinel else val

    def _backup_times(self, rec: Record) -> tuple[Time, ...]:
        return tuple(t for c in _BACKUP_COLS if (t := self._hy3_time(rec, c, 7)) is not None)

    def _outcome(self, rec: Record, entry: Hy3Entry | Hy3RelayEntry) -> _Outcome:
        """Parse the result fields shared by `E2` and `F2`."""
        flag = rec.raw(13, 1).strip().upper()
        if flag not in _STATUS:
            self._warn(
                rec,
                "status",
                "13/1",
                None,
                Severity.RECOVERED,
                IssueKind.UNKNOWN_CODE,
                f"unknown result status {flag!r}",
            )
            flag = ""
        status, time_is_valid = _STATUS[flag]
        session = self._session(rec, entry)
        time = self._hy3_time(rec, 4, 8)
        if time is None and (flag == _SCRATCHED_NEXT or entry.record.raw(80, 1).upper() == "Y"):
            status = ResultStatus.SCR
        elif status is ResultStatus.OK and rec.raw(16, 1).upper() == "X":
            status = ResultStatus.EXHIBITION
        return {
            "session": session,
            "status": status,
            "time": time if time_is_valid else None,
            "heat": self._opt_int(rec, 22, 2),
            "lane": self._opt_int(rec, 25, 2),
            "rank": self._rank(rec, 31, 3),
            "dq_code": rec.text(14, 2) if status is ResultStatus.DQ else None,
            "backup_times": self._backup_times(rec),
            "scratched_final": (
                flag == _SCRATCHED_NEXT and time is not None and session in _QUALIFYING_ROUNDS
            ),
        }

    def _event(self, entry: Hy3Entry | Hy3RelayEntry, result: Record | None = None) -> Event | None:
        """Resolve an entry's event, in its result's course if there is one.

        A few results have no course and an unswum entry has no result, so the meet's
        course is next, then the seeds'. Seed course letters (cols 51, 60) are read even
        for a no-time seed: dropped from the model, they still say which pool is used.
        """
        st = self.state
        assert st is not None
        rec = entry.record
        course = self._opt_course(result, 12) if result is not None else None
        if course is None:
            course = self._entry_course(
                entry.distance,
                entry.stroke,
                st.meet.course,
                self._opt_course(rec, 51),
                self._opt_course(rec, 60),
            )
        is_relay = isinstance(entry, Hy3RelayEntry)
        entry_column = "19/3" if is_relay else "16/6"
        return self._resolve_event(
            result if result is not None else rec,
            distance=entry.distance,
            stroke=entry.stroke,
            sex=entry.event_sex,
            course=course,
            field="event",
            column="12/1" if result is not None else entry_column,
            mandatory="M1" if is_relay else "M1#",
            noun="relay event" if is_relay else "event",
            distance_display=str(entry.distance),
            stroke_display=str(entry.stroke),
        )

    @staticmethod
    def _is_lane_assignment(rec: Record) -> bool:
        """True for an `E2`/`F2` in a seeded entries file: it has a heat and lane but no result."""
        return not rec.raw(4, 10).strip()  # time, course and status

    def _score(self, entry: Hy3Entry | Hy3RelayEntry, result: MeetResult) -> None:
        """Give an entry's points to its last round only: every round's record repeats them."""
        st = self.state
        assert st is not None
        rec = entry.record
        # Judge's-decision points (cols 69-76) replace the computed ones; -1 means none.
        points = decimal_value(rec.raw(69, 8))[1] or decimal_value(rec.raw(61, 8))[1]
        if points is None or points <= 0:
            return
        # Cols 1-8 name the athlete, or the relay's team and letter. Two events can share
        # a number, and prelims can be in yards with finals in meters.
        key = (result.club, rec.raw(1, 8), entry.event_number, entry.distance, entry.stroke)
        holder = st.scored.get(key)
        if holder is not None:
            if _ROUND_ORDER.index(holder.session) > _ROUND_ORDER.index(result.session):
                return
            holder.points = None
        result.points = points
        st.scored[key] = result

    # -- record handlers --------------------------------------------------- #

    def _h_a1(self, rec: Record) -> None:
        self.source_file = SourceFile(
            path=self.source,
            hy3_file_type=self._code(rec, 3, 2, Hy3FileType, "hy3_file_type", "3/2", None),
            software_name=rec.text(45, 14),
            created=self._date(rec, 59, 8, "created", "59/8", None),
            created_time=self._time_of_day(rec, 68, 8, "created_time", "68/8"),
            licensee=rec.text(76, 53),
        )

    def _h_b1(self, rec: Record) -> None:
        name = self._require_text(rec, 3, 45, "name", "3/45")
        start = self._date(rec, 93, 8, "start_date", "93/8", "M1")
        if start is None:
            self._fatal(
                rec, "start_date", "93/8", "M1", IssueKind.MISSING, "missing meet start date"
            )
        meet = Meet(
            organization=None,  # `.hy3` carries no org code
            name=name,
            start_date=start,
            end_date=self._date(rec, 101, 8, "end_date", "101/8", "M2"),
            venue=rec.text(48, 45),
            age_up_date=self._date(rec, 109, 8, "age_up_date", "109/8", None),
            altitude=self._opt_int(rec, 117, 4),
            source_file=self.source_file,
        )
        self.meets.append(meet)
        self.report.meets_parsed += 1
        self.meets_this_file += 1
        self.state = Hy3State(meet=meet)

    def _h_b2(self, rec: Record) -> None:
        st = self.state
        if st is None:
            return
        course = self._opt_course(rec, 99)
        if course is not None:
            st.meet.course = course
        sanction = rec.text(109, 17)
        if sanction is not None:
            st.meet.sanction_number = sanction

    def _h_c1(self, rec: Record) -> None:
        st = self.state
        if st is None:
            return
        abbrev = self._require_text(rec, 3, 5, "team_code", "3/5")
        name = self._require_text(rec, 8, 30, "full_team_name", "8/30")
        lsc = self._code(rec, 54, 2, LSC, "lsc", "54/2", None)
        if abbrev.upper() == "UN" or "UNATTACHED" in name.upper():
            st.unattached = True
            st.current_club = None
            return
        st.unattached = False
        # Prefix the LSC code so the team code matches `read_cl2` (e.g. "PCSCSC",
        # not "SCSC"); `.cl2` stores the LSC-prefixed code in its C1 record, even
        # for a code `LSC` doesn't know. Falls back to the bare code when the LSC
        # is absent, as `read_cl2` does.
        lsc_code = rec.text(54, 2)
        team_code = f"{lsc_code}{abbrev}" if lsc_code else abbrev
        key = (team_code, lsc)
        existing = st.clubs_by_key.get(key)
        if existing is not None:
            st.current_club = existing
            return
        club = Club(
            meet=st.meet,
            organization=None,  # `.hy3` carries no org code
            team_code=team_code,
            lsc=lsc,
            full_name=name,
        )
        st.clubs_by_key[key] = club
        st.meet.clubs.append(club)
        st.current_club = club

    def _h_c3(self, rec: Record) -> None:
        st = self.state
        if st is None or st.current_club is None:
            return
        email = rec.text(93, 36)
        if email is not None:
            st.current_club.email = email

    def _h_d1(self, rec: Record) -> None:
        st = self.state
        if st is None:
            self._skip_orphan(rec, "D1 athlete with no preceding B1 meet")
            return
        number = rec.text(4, 5)
        if number is None:
            self._warn(
                rec,
                "athlete_number",
                "4/5",
                "M1",
                Severity.SKIPPED,
                IssueKind.MISSING,
                "D1 athlete with no athlete number",
            )
            self._clear_athlete()
            return
        sex = self._require_code(rec, 3, 1, Sex, "sex", "3/1")
        last = rec.text(9, 20)
        first = rec.text(29, 20)
        if last is None or first is None:
            # Skip (not fatal) and reset context so the athlete's records orphan-skip.
            self._warn(
                rec,
                "first_name" if first is None else "last_name",
                "29/20" if first is None else "9/20",
                "M1",
                Severity.SKIPPED,
                IssueKind.MISSING,
                "D1 athlete with no name; record skipped",
            )
            self._clear_athlete()
            return

        # The D1 member ID is the 14-char SWIMS ID (`id_long`); `read_cl2`'s `id_short`
        # is its 12-char prefix.
        member_id = rec.text(70, 14)
        swimmer = Swimmer(
            meet=st.meet,
            first_name=first,
            last_name=last,
            sex=sex,
            id_short=member_id[:12] if member_id else None,
            id_long=member_id,
            middle_initial=rec.text(69, 1),
            preferred_first_name=rec.text(49, 20),
            birthday=self._date(rec, 89, 8, "birthday", "89/8", "M2"),
            citizenship=self._citizenship(rec, 113, 3),
            club=st.attached_club,
        )
        self._attach_swimmer(st.meet, swimmer)
        st.swimmers_by_number[number] = swimmer
        st.current_swimmer = swimmer
        # cl2 has one "age or class" code; `.hy3` splits Age (98-99) and Grade (100-101).
        # Prefer a non-zero age, else the grade, to match cl2.
        age = rec.text(98, 2)
        st.current_age_class = age if (age and age.lstrip("0")) else rec.text(100, 2)
        st.current_individual_swim = None
        st.current_relay = None
        st.last_result_kind = None

    def _clear_athlete(self) -> None:
        st = self.state
        assert st is not None
        st.current_swimmer = None
        st.current_age_class = None
        st.current_individual_swim = None
        st.current_relay = None
        st.last_result_kind = None

    def _h_e1(self, rec: Record) -> None:
        st = self.state
        if st is None:
            return
        number = rec.text(4, 5)
        st.pending_entry = Hy3Entry(
            swimmer=st.swimmers_by_number.get(number) if number else None,
            event_sex=self._event_sex(rec, 15),
            distance=self._opt_int(rec, 16, 6),
            stroke=self._stroke(rec, 22, _STROKE),
            event_min_age=self._event_age(rec, 23, _AGE_OPEN_LOW),
            event_max_age=self._event_age(rec, 26, _AGE_OPEN_HIGH),
            event_number=rec.text(39, 4),
            **self._seeds(rec),
            record=rec,
        )

    def _h_e2(self, rec: Record) -> None:
        st = self.state
        if st is None:
            return
        entry = st.pending_entry
        st.pending_entry = None
        if entry is None:
            self._skip_orphan(rec, "E2 result with no preceding E1 entry")
            return
        if entry.swimmer is None:
            self._skip_orphan(rec, "E2 result with no resolvable athlete")
            return

        if self._is_lane_assignment(rec):
            self._emit_entry(entry, heat=self._opt_int(rec, 22, 2), lane=self._opt_int(rec, 25, 2))
            return

        event = self._event(entry, rec)
        if event is None:
            st.current_individual_swim = None
            st.current_relay = None
            st.last_result_kind = None
            return
        assert entry.event_sex is not None  # guaranteed by the event guard above

        swim = IndividualSwim(
            meet=st.meet,
            club=st.attached_club,
            organization=None,  # `.hy3` carries no org code
            event=event,
            event_min_age=entry.event_min_age,
            event_max_age=entry.event_max_age,
            event_sex=entry.event_sex,
            event_number=entry.event_number,
            **self._outcome(rec, entry),
            date=self._date(rec, 88, 8, "date", "88/8", "M2"),
            seed_time=entry.seed_time,
            seed_course=entry.seed_course,
            converted_seed_time=entry.converted_seed_time,
            converted_seed_course=entry.converted_seed_course,
            swimmer=entry.swimmer,
            swimmer_age_class=st.current_age_class,
            # `.hy3` has no per-entry attach flag; unattached is team-level (the
            # `C1 UN Unattached` team sets `st.unattached`), matching `read_cl2`.
            attach_status=AttachStatus.UNATTACHED if st.unattached else AttachStatus.ATTACHED,
        )
        self._score(entry, swim)
        entry.swimmer.swims.append(swim)
        self._attach_result(st.meet, swim)
        self.report.individual_swims_parsed += 1
        st.current_individual_swim = swim
        st.current_relay = None
        st.last_result_kind = "individual"

    def _h_f1(self, rec: Record) -> None:
        st = self.state
        if st is None:
            return
        st.pending_relay_entry = Hy3RelayEntry(
            relay_letter=self._require_text(rec, 8, 1, "relay_letter", "8/1"),
            event_sex=self._event_sex(rec, 15),
            distance=self._opt_int(rec, 19, 3),
            stroke=self._stroke(rec, 22, _RELAY_STROKE),
            event_min_age=self._event_age(rec, 23, _AGE_OPEN_LOW),
            event_max_age=self._event_age(rec, 26, _AGE_OPEN_HIGH),
            event_number=rec.text(39, 4),
            **self._seeds(rec),
            record=rec,
        )

    def _h_f2(self, rec: Record) -> None:
        st = self.state
        if st is None:
            return
        entry = st.pending_relay_entry
        st.pending_relay_entry = None
        if entry is None:
            self._skip_orphan(rec, "F2 relay result with no preceding F1 entry")
            return

        if self._is_lane_assignment(rec):
            self._emit_relay_entry(
                entry, heat=self._opt_int(rec, 22, 2), lane=self._opt_int(rec, 25, 2)
            )
            return

        event = self._event(entry, rec)
        if event is None:
            st.current_relay = None
            st.current_individual_swim = None
            st.last_result_kind = None
            return
        assert entry.event_sex is not None  # guaranteed by the event guard above

        relay = Relay(
            meet=st.meet,
            club=st.attached_club,
            organization=None,  # `.hy3` carries no org code
            event=event,
            event_min_age=entry.event_min_age,
            event_max_age=entry.event_max_age,
            event_sex=entry.event_sex,
            event_number=entry.event_number,
            **self._outcome(rec, entry),
            date=self._date(rec, 103, 8, "date", "103/8", "M2"),
            seed_time=entry.seed_time,
            seed_course=entry.seed_course,
            converted_seed_time=entry.converted_seed_time,
            converted_seed_course=entry.converted_seed_course,
            relay_letter=entry.relay_letter,
        )
        self._score(entry, relay)
        self._attach_result(st.meet, relay)
        self.report.relays_parsed += 1
        st.current_relay = relay
        st.relay_takeoffs = {
            order: round(takeoff * 100)
            for order, col in _TAKEOFF_COLS.items()
            if (takeoff := decimal_value(rec.raw(col, 5))[1])  # `0.00` and `NRT` mean none
        }
        st.current_individual_swim = None
        st.last_result_kind = "relay"

    def _h_f3(self, rec: Record) -> None:
        st = self.state
        if st is not None and st.pending_relay_entry is not None:
            # Athletes straight after an F1 belong to an entered (unswum) relay.
            self._flush_relay_entry()
        if st is None or st.current_relay is None:
            self._skip_orphan(rec, "F3 relay athletes with no preceding F2 relay")
            return
        relay = st.current_relay
        for slot in range(_SLOTS_PER_RECORD):
            chunk = rec.raw(_FIRST_SLOT_COL + slot * _SLOT_WIDTH, _SLOT_WIDTH)
            if not chunk.strip():
                continue
            number = chunk[1:6].strip()
            swimmer = st.swimmers_by_number.get(number) if number else None
            order = _LEG_ORDER.get(chunk[12:13].strip(), RelayLegOrder.ALTERNATE)
            leg = RelaySwim(
                swimmer=swimmer,
                relay=relay,
                order=order,
                status=relay.status,
                takeoff_time=st.relay_takeoffs.get(order),
            )
            if order is RelayLegOrder.ALTERNATE:
                relay.alternates.append(leg)
            else:
                relay.legs.append(leg)
                if swimmer is not None:
                    swimmer.swims.append(leg)

    # -- unswum entries (entries / psych-sheet files) ----------------------- #

    def _flush_entry(self) -> None:
        """Emit a buffered `E1` that no `E2` followed as an ENTERED swim."""
        st = self.state
        if st is None or st.pending_entry is None:
            return
        entry = st.pending_entry
        st.pending_entry = None
        self._emit_entry(entry)

    def _emit_entry(
        self, entry: Hy3Entry, *, heat: int | None = None, lane: int | None = None
    ) -> None:
        """Add an unswum entry as an ENTERED swim, with its heat and lane if seeded."""
        st = self.state
        assert st is not None
        st.current_individual_swim = None
        st.last_result_kind = None
        if entry.swimmer is None:
            self._skip_orphan(entry.record, "E1 entry with no resolvable athlete")
            return
        event = self._event(entry)
        if event is None:
            return
        assert entry.event_sex is not None  # guaranteed by the event guard above
        swim = IndividualSwim(
            meet=st.meet,
            club=st.attached_club,
            organization=None,  # `.hy3` carries no org code
            event=event,
            event_min_age=entry.event_min_age,
            event_max_age=entry.event_max_age,
            event_sex=entry.event_sex,
            event_number=entry.event_number,
            session=None,
            status=ResultStatus.ENTERED,
            time=None,
            date=None,
            heat=heat,
            lane=lane,
            seed_time=entry.seed_time,
            seed_course=entry.seed_course,
            converted_seed_time=entry.converted_seed_time,
            converted_seed_course=entry.converted_seed_course,
            swimmer=entry.swimmer,
            swimmer_age_class=st.current_age_class,
            attach_status=AttachStatus.UNATTACHED if st.unattached else AttachStatus.ATTACHED,
        )
        entry.swimmer.swims.append(swim)
        self._attach_result(st.meet, swim)
        self.report.individual_swims_parsed += 1

    def _flush_relay_entry(self) -> None:
        """Emit a buffered `F1` that no `F2` followed as an ENTERED relay."""
        st = self.state
        if st is None or st.pending_relay_entry is None:
            return
        entry = st.pending_relay_entry
        st.pending_relay_entry = None
        self._emit_relay_entry(entry)

    def _emit_relay_entry(
        self, entry: Hy3RelayEntry, *, heat: int | None = None, lane: int | None = None
    ) -> None:
        """Add an unswum entry as an ENTERED relay, with its heat and lane if seeded.

        It becomes the current relay so following `F3` athletes attach to it.
        """
        st = self.state
        assert st is not None
        st.current_relay = None
        st.relay_takeoffs = {}
        st.current_individual_swim = None
        st.last_result_kind = None
        event = self._event(entry)
        if event is None:
            return
        assert entry.event_sex is not None  # guaranteed by the event guard above
        relay = Relay(
            meet=st.meet,
            club=st.attached_club,
            organization=None,  # `.hy3` carries no org code
            event=event,
            event_min_age=entry.event_min_age,
            event_max_age=entry.event_max_age,
            event_sex=entry.event_sex,
            event_number=entry.event_number,
            session=None,
            status=ResultStatus.ENTERED,
            time=None,
            date=None,
            heat=heat,
            lane=lane,
            seed_time=entry.seed_time,
            seed_course=entry.seed_course,
            converted_seed_time=entry.converted_seed_time,
            converted_seed_course=entry.converted_seed_course,
            relay_letter=entry.relay_letter,
        )
        self._attach_result(st.meet, relay)
        self.report.relays_parsed += 1
        st.current_relay = relay

    def _h_g1(self, rec: Record) -> None:
        """Buffer a line of splits until the swim's last one (see `_flush_splits`)."""
        st = self.state
        if st is None:
            return
        if self._current_result() is None:
            self._skip_orphan(rec, "G1 splits could not be attached to a swim")
            return
        for slot in range(_SPLITS_PER_RECORD):
            block = rec.raw(_FIRST_SPLIT_COL + slot * _SPLIT_WIDTH, _SPLIT_WIDTH)
            if not block.strip():
                continue
            counter = block[1:3].strip()
            if not counter.isdigit():
                self._warn(
                    rec,
                    "split_distance",
                    None,
                    None,
                    Severity.RECOVERED,
                    IssueKind.MALFORMED,
                    f"malformed split distance counter {counter!r}",
                )
                continue
            tag, val = time_value(block[3:_SPLIT_WIDTH])
            # A blank or `0.00` split was not recorded, but its counter still counts.
            recorded = not (tag == "blank" or (isinstance(val, Time) and val.centiseconds == 0))
            split = Hy3Split(rec, int(counter), recorded, val if recorded else None)
            st.pending_splits.append(split)

    def _flush_splits(self) -> None:
        """Add the current swim's buffered splits, now that their distances can be told."""
        st = self.state
        if st is None or not st.pending_splits:
            return
        splits = st.pending_splits
        st.pending_splits = []
        result = self._current_result()
        assert result is not None  # `_h_g1` only buffers splits of a result
        counters: list[int] = []
        for split in splits:
            # Counters have two digits: after 99 they start over.
            previous = counters[-1] if counters else 0
            counter = previous // 100 * 100 + split.counter
            counters.append(counter if counter >= previous else counter + 100)

        race = result.event.distance
        finish, unit = _find_finish(result.event, counters, splits)
        for i, split in enumerate(splits[: finish + 1]):
            distance = race if i == finish else round(counters[i] * unit)
            if not split.recorded or (i < finish and distance >= race):
                continue
            if result.splits and result.splits[-1].distance == distance:
                continue  # some files write every split twice
            self._append_split(
                split.record, result.splits, distance, split.time, SplitType.CUMULATIVE
            )

    def _current_result(self) -> IndividualSwim | Relay | None:
        st = self.state
        assert st is not None
        if st.last_result_kind == "individual" and st.current_individual_swim is not None:
            return st.current_individual_swim
        if st.last_result_kind == "relay" and st.current_relay is not None:
            return st.current_relay
        return None

    def _h_dq_reason(self, rec: Record) -> None:
        """H1/H2: append DQ description text to the current result."""
        if self.state is None:
            return
        result = self._current_result()
        text = rec.text(5, 124)
        if result is None or text is None:
            return
        result.dq_reason = f"{result.dq_reason} {text}".strip() if result.dq_reason else text


_HANDLERS: dict[str, Callable[[_Hy3Engine, Record], None]] = {
    "A1": _Hy3Engine._h_a1,
    "B1": _Hy3Engine._h_b1,
    "B2": _Hy3Engine._h_b2,
    "C1": _Hy3Engine._h_c1,
    "C3": _Hy3Engine._h_c3,
    "D1": _Hy3Engine._h_d1,
    "E1": _Hy3Engine._h_e1,
    "E2": _Hy3Engine._h_e2,
    "F1": _Hy3Engine._h_f1,
    "F2": _Hy3Engine._h_f2,
    "F3": _Hy3Engine._h_f3,
    "G1": _Hy3Engine._h_g1,
    "H1": _Hy3Engine._h_dq_reason,
    "H2": _Hy3Engine._h_dq_reason,
}
