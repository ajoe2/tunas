"""SDIF (`.cl2`) parse engine: dispatches record types and assembles the object graph."""

from __future__ import annotations

import datetime
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass, replace
from enum import StrEnum
from typing import ClassVar, TypedDict

from tunas._parser.diagnostics import IssueKind, Severity
from tunas._parser.engine import _BaseEngine, split_recorded
from tunas._parser.fields import (
    RECORD_WIDTH,
    Record,
    code_value,
    course_value,
    decimal_value,
    event_age_value,
    int_value,
    time_value,
)
from tunas._parser.names import parse_name
from tunas._parser.state import ParserState, PendingIndividual, PendingSplit
from tunas.enums import (
    Affiliation,
    AttachStatus,
    Course,
    Ethnicity,
    EventTimeClass,
    FileType,
    MeetType,
    MemberStatus,
    Organization,
    Region,
    RelayLegOrder,
    ResultStatus,
    Season,
    Session,
    Sex,
    SplitType,
    Stroke,
)
from tunas.event import Event
from tunas.geography import LSC, Country, State
from tunas.models import (
    _LEG_NUMBERS,
    CitizenshipOrCountry,
    Club,
    ClubEntryCounts,
    IndividualSwim,
    Meet,
    MeetHost,
    Relay,
    RelaySwim,
    SourceFile,
    Swimmer,
    SwimmerContact,
    SwimmerRegistration,
)
from tunas.time import Time

_CONTINUATION = {"D1", "D2", "D3", "G0"}
_CHAMPIONSHIP = {MeetType.NATIONAL_CHAMPIONSHIP, MeetType.JUNIORS}
_RELAY_LEG_SESSIONS: list[tuple[Session, int]] = [
    (Session.PRELIMS, 77),
    (Session.SWIM_OFFS, 78),
    (Session.FINALS, 79),
]
_AFFILIATION_COLUMNS: list[tuple[int, Affiliation]] = [
    (34, Affiliation.JUNIOR_HIGH),
    (35, Affiliation.SENIOR_HIGH),
    (36, Affiliation.YMCA_YWCA),
    (37, Affiliation.COLLEGE),
    (38, Affiliation.SUMMER_LEAGUE),
    (39, Affiliation.MASTERS),
    (40, Affiliation.DISABLED_SPORTS),
    (41, Affiliation.WATER_POLO),
]
# A D3 affiliation flag counts as set when its byte is one of these.
_AFFIRMATIVE = {"Y", "T", "1"}

# COURSE-byte columns tried in priority order, falling back to the meet's course.
_D0_COURSE_COLS = [124, 106, 115, 97]
_E0_COURSE_COLS = [81, 63, 72, 54]

# Some Hy-Tek versions write a relay's individual stroke code (`1` for a free relay).
_RELAY_STROKES: dict[Stroke | None, Stroke] = {
    Stroke.FREESTYLE: Stroke.FREESTYLE_RELAY,
    Stroke.BACKSTROKE: Stroke.BACKSTROKE_RELAY,
    Stroke.BREASTSTROKE: Stroke.BREASTSTROKE_RELAY,
    Stroke.BUTTERFLY: Stroke.BUTTERFLY_RELAY,
    Stroke.INDIVIDUAL_MEDLEY: Stroke.MEDLEY_RELAY,
}

# D0/E0 columns of the points' hundredths (Hy-Tek only; see `_points`).
_POINT_HUNDREDTHS_COL = 151

# G0 split layout: ten 8-char split-time slots starting at column 64.
_SPLITS_PER_RECORD = 10
_SPLIT_WIDTH = 8
_FIRST_SPLIT_COL = 64
# How far apart a Team Manager file's splits can be (see `_h_g0`): usually 50.
_TEAM_MANAGER_SPLIT_UNITS = (12.5, 25.0, 50.0)
_TEAM_MANAGER_LONG_COURSE_UNITS = (*_TEAM_MANAGER_SPLIT_UNITS, 100.0, 200.0)
_USUAL_TEAM_MANAGER_UNIT = 50.0


@dataclass(frozen=True)
class SessionColumns:
    """1-indexed start columns for one session's result fields on a D0/E0 record."""

    session: Session
    time: int
    course: int
    heat: int | None
    lane: int | None
    place: int | None
    points: int | None


# Per-session result columns for the three sessions on a D0 (individual) record.
_INDIVIDUAL_SESSIONS = (
    SessionColumns(
        Session.PRELIMS, time=98, course=106, heat=125, lane=127, place=133, points=None
    ),
    SessionColumns(
        Session.SWIM_OFFS, time=107, course=115, heat=None, lane=None, place=None, points=None
    ),
    SessionColumns(Session.FINALS, time=116, course=124, heat=129, lane=131, place=136, points=139),
)
# ...and on an E0 (relay) record.
_RELAY_SESSIONS = (
    SessionColumns(Session.PRELIMS, time=55, course=63, heat=82, lane=84, place=90, points=None),
    SessionColumns(
        Session.SWIM_OFFS, time=64, course=72, heat=None, lane=None, place=None, points=None
    ),
    SessionColumns(Session.FINALS, time=73, course=81, heat=86, lane=88, place=93, points=96),
)


@dataclass(frozen=True)
class _SessionResult:
    """Result fields parsed from one session column-group, before model assembly."""

    session: Session
    status: ResultStatus
    time: Time | None
    heat: int | None
    lane: int | None
    rank: int | None
    points: float | None


class _CommonResultFields(TypedDict):
    """The ``MeetResult`` fields shared by an individual swim and a relay."""

    meet: Meet
    club: Club | None
    organization: Organization | None
    event: Event
    event_min_age: int | None
    event_max_age: int | None
    event_sex: Sex
    event_number: str | None
    date: datetime.date | None
    seed_time: Time | None
    seed_course: Course | None
    event_min_time_class: EventTimeClass | None
    event_max_time_class: EventTimeClass | None


@dataclass(frozen=True)
class _Z0Check:
    """One Z0 declared-vs-parsed count check. ``letter`` is the record-type letter
    to tally, or ``None`` for the meet count."""

    column: str
    start: int
    length: int
    letter: str | None
    label: str


_Z0_CHECKS = (
    _Z0Check("44/3", 44, 3, "B", "B records"),
    _Z0Check("47/3", 47, 3, None, "meets"),
    _Z0Check("50/4", 50, 4, "C", "C records"),
    _Z0Check("58/6", 58, 6, "D", "D records"),
    _Z0Check("70/5", 70, 5, "E", "E records"),
    _Z0Check("75/6", 75, 6, "F", "F records"),
    _Z0Check("81/6", 81, 6, "G", "G records"),
)


class _Cl2Engine(_BaseEngine):
    """Stateful SDIF parser."""

    RECORD_WIDTH: ClassVar[int] = RECORD_WIDTH
    READER: ClassVar[str] = "read_cl2"

    def __init__(self, *, strict: bool) -> None:
        super().__init__(strict=strict)
        self.state: ParserState | None = None

    # -- per-file hooks ---------------------------------------------------- #

    def _reset_state(self) -> None:
        self.state = None

    def _finish_file(self) -> None:
        self._flush_splits()
        self._commit_pending()

    def _feed(self, raw: str, line_no: int) -> None:
        line = raw.rstrip("\r\n")
        if not line.strip():
            return
        rec = self._sized_record(line, line_no)
        if rec is None:
            return
        self.file_counts[rec.type] += 1

        if rec.type != "G0":
            self._flush_splits()
        if rec.type not in _CONTINUATION and self.state and self.state.pending_individual:
            self._commit_pending()

        handler = _HANDLERS.get(rec.type)
        if handler is None:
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

    # -- typed field helpers (cl2-specific) -------------------------------- #

    def _time_classes(
        self, rec: Record, start: int
    ) -> tuple[EventTimeClass | None, EventTimeClass | None]:
        # Blank, "U" (no lower) and "O" (no upper) all resolve to None.
        raw = rec.raw(start, 2)
        return _char_code(raw[0:1], EventTimeClass), _char_code(raw[1:2], EventTimeClass)

    def _place(
        self, rec: Record, start: int, field: str, column: str, championship: bool
    ) -> int | None:
        tag, val = int_value(rec.raw(start, 3))
        if tag == "blank":
            if championship:
                self._warn(
                    rec,
                    field,
                    column,
                    "**",
                    Severity.RECOVERED,
                    IssueKind.MISSING,
                    f"missing {field} at a championship meet",
                )
            return None
        return val if val is not None and val > 0 else None

    # -- swimmer registration ---------------------------------------------- #

    def _register_swimmer(self, swimmer: Swimmer, results: list[IndividualSwim]) -> Swimmer:
        st = self.state
        assert st is not None
        keys = [k for k in (swimmer.id_short, swimmer.id_long) if k]
        target: Swimmer | None = None
        for k in keys:
            target = st.swimmers_by_id.get(k)
            if target is not None:
                break
        if target is None:
            target = swimmer
            self._attach_swimmer(st.meet, target)
        else:
            self._merge_swimmer(target, swimmer)
        for k in keys:
            st.swimmers_by_id.setdefault(k, target)
        self._attach_swims(target, results)
        return target

    def _attach_swims(self, swimmer: Swimmer, results: list[IndividualSwim]) -> None:
        st = self.state
        assert st is not None
        for r in results:
            r.swimmer = swimmer
            swimmer.swims.append(r)
            self._attach_result(st.meet, r)
            self.report.individual_swims_parsed += 1

    @staticmethod
    def _merge_swimmer(existing: Swimmer, other: Swimmer) -> None:
        for attr in (
            "id_short",
            "id_long",
            "middle_initial",
            "preferred_first_name",
            "birthday",
            "citizenship",
            "contact",
            "registration",
        ):
            if getattr(existing, attr) is None and getattr(other, attr) is not None:
                setattr(existing, attr, getattr(other, attr))
        # Backfill the club's back-reference too, keeping club.swimmers consistent.
        if existing.club is None and other.club is not None:
            existing.club = other.club
            other.club.swimmers.append(existing)

    def _commit_pending(self) -> None:
        st = self.state
        if st is None or st.pending_individual is None:
            return
        p = st.pending_individual
        st.pending_individual = None
        if p.swimmer.id_short is None and p.swimmer.id_long is None:
            # No identity: keep the swim under a swimmer without an ID, shared by
            # consecutive D0s with the same name, sex, birthday and club.
            self._emit(
                self.source,
                p.line_no,
                "D0",
                "id_short",
                "40/12",
                "M2",
                Severity.RECOVERED,
                IssueKind.MISSING,
                "no USS# (id_short or id_long); swimmer kept without an ID",
                p.raw_line,
            )
            self._register_swimmer_without_id(p.swimmer, p.results)
            return
        self._register_swimmer(p.swimmer, p.results)

    def _register_swimmer_without_id(
        self, swimmer: Swimmer, results: list[IndividualSwim]
    ) -> Swimmer:
        st = self.state
        assert st is not None
        key = (
            swimmer.last_name.casefold(),
            swimmer.first_name.casefold(),
            (swimmer.middle_initial or "").casefold(),
            swimmer.sex,
            swimmer.birthday,
            id(swimmer.club) if swimmer.club is not None else None,
        )
        target = st.swimmers_without_id.get(key)
        if target is None:
            target = st.swimmers_without_id[key] = swimmer
            self._attach_swimmer(st.meet, target)
        self._attach_swims(target, results)
        return target

    def _resolve_relay_swimmer(
        self,
        id_short: str | None,
        id_long: str | None,
        *,
        first: str,
        last: str,
        middle: str | None,
        sex: Sex,
        birthday: datetime.date | None,
        citizenship: CitizenshipOrCountry | None,
        preferred: str | None,
    ) -> Swimmer | None:
        st = self.state
        assert st is not None
        keys = [k for k in (id_short, id_long) if k]
        if not keys:
            return None
        for k in keys:
            existing = st.swimmers_by_id.get(k)
            if existing is not None:
                return existing
        swimmer = Swimmer(
            meet=st.meet,
            first_name=first,
            last_name=last,
            sex=sex,
            id_short=id_short,
            id_long=id_long,
            middle_initial=middle,
            preferred_first_name=preferred,
            birthday=birthday,
            citizenship=citizenship,
            club=st.attached_club,
        )
        self._attach_swimmer(st.meet, swimmer)
        for k in keys:
            st.swimmers_by_id[k] = swimmer
        return swimmer

    # -- contact / registration enrichment --------------------------------- #

    @staticmethod
    def _update_contact(sw: Swimmer, **kw: object) -> None:
        present = {k: v for k, v in kw.items() if v is not None}
        if present:
            sw.contact = replace(sw.contact or SwimmerContact(), **present)  # type: ignore[arg-type]

    @staticmethod
    def _update_registration(sw: Swimmer, **kw: object) -> None:
        present = {k: v for k, v in kw.items() if v is not None}
        if present:
            sw.registration = replace(sw.registration or SwimmerRegistration(), **present)  # type: ignore[arg-type]

    # -- record handlers --------------------------------------------------- #

    def _h_a0(self, rec: Record) -> None:
        self.source_file = SourceFile(
            path=self.source,
            file_type=self._code(rec, 12, 2, FileType, "file_type", "12/2", "M1"),
            sdif_version=rec.text(4, 8),
            software_name=rec.text(44, 20),
            software_version=rec.text(64, 10),
            contact_name=rec.text(74, 20),
            contact_phone=rec.text(94, 12),
            created=self._date(rec, 106, 8, "created", "106/8", None),
            submitted_by_lsc=self._code(rec, 156, 2, LSC, "submitted_by_lsc", "156/2", None),
        )

    def _h_b1(self, rec: Record) -> None:
        self._commit_pending()
        org = self._code(rec, 3, 1, Organization, "organization", "3/1", "M2")
        name = self._require_text(rec, 12, 30, "name", "12/30")
        start = self._date(rec, 122, 8, "start_date", "122/8", "M1")
        if start is None:
            self._fatal(
                rec, "start_date", "122/8", "M1", IssueKind.MISSING, "missing meet start date"
            )
        meet = Meet(
            organization=org,
            name=name,
            start_date=start,
            end_date=self._date(rec, 130, 8, "end_date", "130/8", "M2"),
            city=self._m2_text(rec, 86, 20, "city", "86/20"),
            address_one=rec.text(42, 22),
            address_two=rec.text(64, 22),
            state=self._m2_code(rec, 106, 2, State, "state", "106/2"),
            postal_code=rec.text(108, 10),
            country=self._code(rec, 118, 3, Country, "country", "118/3", None),
            course=self._opt_course(rec, 150),
            altitude=self._opt_int(rec, 138, 4),
            meet_type=self._m2_code(rec, 121, 1, MeetType, "meet_type", "121/1"),
            source_file=self.source_file,
        )
        self.meets.append(meet)
        self.report.meets_parsed += 1
        self.meets_this_file += 1
        self.state = ParserState(meet=meet)

    def _m2_text(self, rec: Record, start: int, length: int, field: str, column: str) -> str | None:
        v = rec.text(start, length)
        if v is None:
            self._warn(
                rec, field, column, "M2", Severity.RECOVERED, IssueKind.MISSING, f"missing {field}"
            )
        return v

    def _m2_code[E: StrEnum](
        self, rec: Record, start: int, length: int, enum_cls: type[E], field: str, column: str
    ) -> E | None:
        self._m2_text(rec, start, length, field, column)  # warns if blank
        return self._code(rec, start, length, enum_cls, field, column, "M2")

    def _h_b2(self, rec: Record) -> None:
        if self.state is None:
            return
        self.state.meet.host = MeetHost(
            name=self._m2_text(rec, 12, 30, "host_name", "12/30"),
            address_one=rec.text(42, 22),
            address_two=rec.text(64, 22),
            city=rec.text(86, 20),
            state=self._code(rec, 106, 2, State, "state", "106/2", None),
            postal_code=rec.text(108, 10),
            country=self._code(rec, 118, 3, Country, "country", "118/3", None),
            phone=rec.text(121, 12),
        )

    def _team_code(self, rec: Record, code_start: int, ext_start: int) -> tuple[str, LSC | None]:
        base = rec.raw(code_start, 6)
        lsc_raw = base[0:2].strip()
        team = base[2:].strip()
        ext = rec.raw(ext_start, 1).strip()
        full = (lsc_raw + team + ext) or base.strip()
        try:
            lsc: LSC | None = LSC(lsc_raw) if lsc_raw else None
        except ValueError:
            lsc = None
        return full, lsc

    def _h_c1(self, rec: Record) -> None:
        st = self.state
        if st is None:
            return
        self._commit_pending()
        org = self._code(rec, 3, 1, Organization, "organization", "3/1", "M2")
        team_code, lsc = self._team_code(rec, 12, 150)
        name = self._require_text(rec, 18, 30, "full_team_name", "18/30")
        team_part = rec.raw(12, 6)[2:].strip().upper()
        if team_part == "UN" or "UNATTACHED" in name.upper():
            st.unattached = True
            st.current_club = None
            return
        st.unattached = False
        key = (team_code, lsc)
        existing = st.clubs_by_key.get(key)
        if existing is not None:
            st.current_club = existing
            return
        club = Club(
            meet=st.meet,
            organization=org,
            team_code=team_code,
            lsc=lsc,
            full_name=name,
            abbreviated_name=rec.text(48, 16),
            address_one=rec.text(64, 22),
            address_two=rec.text(86, 22),
            city=rec.text(108, 20),
            state=self._code(rec, 128, 2, State, "state", "128/2", None),
            postal_code=rec.text(130, 10),
            country=self._code(rec, 140, 3, Country, "country", "140/3", None),
            region=self._code(rec, 143, 1, Region, "region", "143/1", None),
        )
        st.clubs_by_key[key] = club
        st.meet.clubs.append(club)
        st.current_club = club

    def _h_c2(self, rec: Record) -> None:
        st = self.state
        if st is None or st.current_club is None:
            return
        club = st.current_club
        coach = self._m2_text(rec, 18, 30, "coach", "18/30")
        if coach is not None:
            club.coach = coach
        phone = rec.text(48, 12)
        if phone is not None:
            club.coach_phone = phone
        short = rec.text(89, 16)
        if short is not None:
            club.short_name = short
        club.entry_counts = ClubEntryCounts(
            num_individual_swims=self._opt_int(rec, 60, 6),
            num_athletes=self._opt_int(rec, 66, 6),
            num_relay_entries=self._opt_int(rec, 72, 5),
            num_relay_name_records=self._opt_int(rec, 77, 6),
            num_split_records=self._opt_int(rec, 83, 6),
        )

    def _h_d0(self, rec: Record) -> None:
        st = self.state
        if st is None:
            self._skip_orphan(rec, "D0 with no preceding B1 meet")
            return
        org = self._code(rec, 3, 1, Organization, "organization", "3/1", "M2")
        last, first, middle = parse_name(self._require_text(rec, 12, 28, "swimmer_name", "12/28"))
        id_short = rec.text(40, 12)
        citizenship = self._citizenship(rec, 53, 3)
        birthday = self._date(rec, 56, 8, "birthday", "56/8", "M2")
        sex = self._require_code(rec, 66, 1, Sex, "sex", "66/1")
        age_class = rec.text(64, 2)
        # A D0 with no time in any session is an unswum entry with no swim date.
        has_result = any(rec.raw(cols.time, 8).strip() for cols in _INDIVIDUAL_SESSIONS)
        date_of_swim = self._date(rec, 81, 8, "date", "81/8", "M2" if has_result else None)

        esex_tag, esex = code_value(rec.raw(67, 1), Sex)
        dist_tag, dist = int_value(rec.raw(68, 4))
        stroke_tag, stroke = code_value(rec.raw(72, 1), Stroke)
        eage_tag, emin, emax = event_age_value(rec.raw(77, 4))
        event_fields_present = [
            esex_tag != "blank",
            dist_tag != "blank",
            stroke_tag != "blank",
            eage_tag != "blank",
        ]

        attach_status = (
            AttachStatus.UNATTACHED
            if st.unattached
            else (
                self._code(rec, 52, 1, AttachStatus, "attach_status", "52/1", None)
                or AttachStatus.ATTACHED
            )
        )
        swimmer = Swimmer(
            meet=st.meet,
            first_name=first,
            last_name=last,
            sex=sex,
            id_short=id_short,
            middle_initial=middle,
            birthday=birthday,
            citizenship=citizenship,
            club=st.attached_club,
        )

        results: list[IndividualSwim] = []
        if any(event_fields_present):
            # A bad event skips the record rather than being fatal, so one odd record
            # (e.g. a diving event with stroke "H") doesn't abort the file. An entry
            # is swum in the meet's course; its seed course is only where the seed was.
            course = (
                self._event_course(rec, _D0_COURSE_COLS, st.meet.course)
                if has_result
                else self._entry_course(
                    dist, stroke, st.meet.course, self._event_course(rec, _D0_COURSE_COLS, None)
                )
            )
            event = self._resolve_event(
                rec,
                distance=dist,
                stroke=stroke,
                sex=esex,
                course=course,
                field="event",
                column="67/1",
                mandatory="M1#",
                noun="event",
                distance_display=repr(rec.raw(68, 4).strip()),
                stroke_display=repr(rec.raw(72, 1).strip()),
                extra_ok=all(event_fields_present) and eage_tag != "bad",
            )
            if event is None:
                st.current_individual_swims = []
                st.current_swimmer = None
                st.last_result_kind = None
                return
            assert esex is not None
            min_tc, max_tc = self._time_classes(rec, 143)
            champ = st.meet.meet_type in _CHAMPIONSHIP
            common: _CommonResultFields = {
                "meet": st.meet,
                "club": st.attached_club,
                "organization": org,
                "event": event,
                "event_min_age": emin,
                "event_max_age": emax,
                "event_sex": esex,
                "event_number": rec.text(73, 4),
                "date": date_of_swim,
                "seed_time": self._opt_time(rec, 89),
                "seed_course": self._opt_course(rec, 97),
                "event_min_time_class": min_tc,
                "event_max_time_class": max_tc,
            }
            for cols in _INDIVIDUAL_SESSIONS:
                sr = self._parse_session(rec, cols, champ, "time")
                if sr is None:
                    continue
                results.append(
                    IndividualSwim(
                        session=sr.session,
                        status=sr.status,
                        time=sr.time,
                        heat=sr.heat,
                        lane=sr.lane,
                        rank=sr.rank,
                        points=sr.points,
                        swimmer=swimmer,
                        swimmer_age_class=age_class,
                        attach_status=attach_status,
                        **common,
                    )
                )
            if not has_result:
                results.append(
                    IndividualSwim(
                        session=None,
                        status=ResultStatus.ENTERED,
                        time=None,
                        swimmer=swimmer,
                        swimmer_age_class=age_class,
                        attach_status=attach_status,
                        **common,
                    )
                )

        if id_short:
            target = self._register_swimmer(swimmer, results)
            st.current_swimmer = target
        else:
            st.pending_individual = PendingIndividual(swimmer, results, rec.line, rec.line_no)
            st.current_swimmer = swimmer
        st.current_individual_swims = results
        st.last_result_kind = "individual"

    def _parse_session(
        self, rec: Record, cols: SessionColumns, champ: bool, noun: str
    ) -> _SessionResult | None:
        """Parse one session's result fields, or ``None`` for a blank/bad time.

        ``noun`` ("time" / "relay time") only tunes the warning text.
        """
        tag, val = time_value(rec.raw(cols.time, 8))
        if tag == "blank":
            return None
        status = ResultStatus.OK
        time: Time | None = None
        if tag == "status":
            assert isinstance(val, ResultStatus)
            status = val
        elif tag == "bad":
            self._warn(
                rec,
                f"{cols.session.name.lower()}_time",
                f"{cols.time}/8",
                None,
                Severity.RECOVERED,
                IssueKind.MALFORMED,
                f"malformed {noun}",
            )
            return None
        else:
            assert isinstance(val, Time)
            time = val
            ctag = course_value(rec.raw(cols.course, 1))[0]
            if ctag == "dq":
                status = ResultStatus.DQ
            elif ctag == "blank":
                self._warn(
                    rec,
                    "course",
                    f"{cols.course}/1",
                    "*",
                    Severity.RECOVERED,
                    IssueKind.MISSING,
                    f"course required when {noun} present",
                )
            elif ctag == "unknown":
                self._warn(
                    rec,
                    "course",
                    f"{cols.course}/1",
                    "*",
                    Severity.RECOVERED,
                    IssueKind.UNKNOWN_CODE,
                    "unknown course code",
                )
        rank = (
            self._place(
                rec, cols.place, f"{cols.session.name.lower()}_place", f"{cols.place}/3", champ
            )
            if cols.place is not None
            else None
        )
        return _SessionResult(
            session=cols.session,
            status=status,
            time=time,
            heat=self._opt_int(rec, cols.heat, 2) if cols.heat else None,
            lane=self._opt_int(rec, cols.lane, 2) if cols.lane else None,
            rank=rank,
            points=self._points(rec, cols.points) if cols.points is not None else None,
        )

    def _points(self, rec: Record, col: int) -> float | None:
        """Parse a points field. Hy-Tek writes `4.5` as `  4.`, with the `50` further along."""
        raw = rec.raw(col, 4)
        points = decimal_value(raw)[1]
        hundredths = rec.raw(_POINT_HUNDREDTHS_COL, 2)
        if points is not None and raw.endswith(".") and hundredths.isdigit():
            points += int(hundredths) / 100
        return points

    def _event_course(
        self, rec: Record, positions: list[int], default: Course | None
    ) -> Course | None:
        for pos in positions:
            tag, course = course_value(rec.raw(pos, 1))
            if tag == "ok":
                return course
        return default

    def _h_d1(self, rec: Record) -> None:
        st = self.state
        if st is None or st.current_swimmer is None:
            self._skip_orphan(rec, "D1 with no current swimmer")
            return
        sw = st.current_swimmer
        self._update_contact(sw, phone_primary=rec.text(125, 12), phone_secondary=rec.text(137, 12))
        self._update_registration(
            sw,
            member_status=self._code(rec, 157, 1, MemberStatus, "member_status", "157/1", None),
            registration_date=self._date(rec, 149, 8, "registration_date", "149/8", None),
            old_member_number=rec.text(105, 20),
            admin_info=rec.text(75, 30),
        )

    def _h_d2(self, rec: Record) -> None:
        st = self.state
        if st is None or st.current_swimmer is None:
            self._skip_orphan(rec, "D2 with no current swimmer")
            return
        sw = st.current_swimmer
        self._update_contact(
            sw,
            address=rec.text(77, 30),
            city=rec.text(107, 20),
            state=self._code(rec, 127, 2, State, "state", "127/2", None),
            postal_code=rec.text(141, 10),
            country=self._code(rec, 151, 3, Country, "country", "151/3", None),
            region=self._code(rec, 154, 1, Region, "region", "154/1", None),
            alt_mailing_name=rec.text(47, 30),
        )
        self._update_registration(
            sw,
            season=self._code(rec, 156, 1, Season, "season", "156/1", None),
            fina_other_federation=rec.text(155, 1),
        )

    def _h_d3(self, rec: Record) -> None:
        st = self.state
        if st is None or st.current_swimmer is None:
            self._skip_orphan(rec, "D3 with no current swimmer")
            return
        sw = st.current_swimmer
        id_long = rec.text(3, 14)
        preferred = rec.text(17, 15)
        if id_long is not None and sw.id_long is None:
            sw.id_long = id_long
        if preferred is not None:
            sw.preferred_first_name = preferred

        eth = rec.raw(32, 2)
        affiliations = frozenset(
            aff
            for col, aff in _AFFILIATION_COLUMNS
            if rec.raw(col, 1).strip().upper() in _AFFIRMATIVE
        )
        self._update_registration(
            sw,
            ethnicity_primary=_char_code(eth[0:1], Ethnicity),
            ethnicity_secondary=_char_code(eth[1:2], Ethnicity),
            affiliations=affiliations if affiliations else None,
        )

        # Commit a deferred blank-id D0 this D3 identifies; else index the long id.
        pending = st.pending_individual
        if pending is not None and pending.swimmer is sw and sw.id_long is not None:
            st.pending_individual = None
            st.current_swimmer = self._register_swimmer(sw, pending.results)
        elif id_long is not None:
            st.swimmers_by_id.setdefault(id_long, sw)

    def _h_e0(self, rec: Record) -> None:
        st = self.state
        if st is None:
            self._skip_orphan(rec, "E0 with no preceding B1 meet")
            return
        self._commit_pending()
        org = self._code(rec, 3, 1, Organization, "organization", "3/1", "M2")
        relay_letter = self._require_text(rec, 12, 1, "relay_letter", "12/1")
        esex = code_value(rec.raw(21, 1), Sex)[1]
        dist = int_value(rec.raw(22, 4))[1]
        stroke = code_value(rec.raw(26, 1), Stroke)[1]
        stroke = _RELAY_STROKES.get(stroke, stroke)
        eage_tag, emin, emax = event_age_value(rec.raw(31, 4))
        # As for D0: an E0 with no time in any session is an entered relay.
        has_result = any(rec.raw(cols.time, 8).strip() for cols in _RELAY_SESSIONS)
        date_of_swim = self._date(rec, 38, 8, "date", "38/8", "M2" if has_result else None)
        course = (
            self._event_course(rec, _E0_COURSE_COLS, st.meet.course)
            if has_result
            else self._entry_course(
                dist, stroke, st.meet.course, self._event_course(rec, _E0_COURSE_COLS, None)
            )
        )
        event = self._resolve_event(
            rec,
            distance=dist,
            stroke=stroke,
            sex=esex,
            course=course,
            field="event",
            column="22/4",
            mandatory="M1",
            noun="relay event",
            distance_display=repr(rec.raw(22, 4).strip()),
            stroke_display=repr(rec.raw(26, 1).strip()),
            extra_ok=eage_tag != "bad",
        )
        if event is None:
            st.current_relays = {}
            st.current_relay_legs = {}
            st.relay_split_index = {}
            st.last_result_kind = None
            return
        assert esex is not None

        min_tc, max_tc = self._time_classes(rec, 100)
        total_age = self._opt_int(rec, 35, 3)
        champ = st.meet.meet_type in _CHAMPIONSHIP
        common: _CommonResultFields = {
            "meet": st.meet,
            "club": st.attached_club,
            "organization": org,
            "event": event,
            "event_min_age": emin,
            "event_max_age": emax,
            "event_sex": esex,
            "event_number": rec.text(27, 4),
            "date": date_of_swim,
            "seed_time": self._opt_time(rec, 46),
            "seed_course": self._opt_course(rec, 54),
            "event_min_time_class": min_tc,
            "event_max_time_class": max_tc,
        }
        st.current_relays = {}
        for cols in _RELAY_SESSIONS:
            sr = self._parse_session(rec, cols, champ, "relay time")
            if sr is None:
                continue
            relay = Relay(
                session=sr.session,
                status=sr.status,
                time=sr.time,
                relay_letter=relay_letter,
                total_age=total_age,
                heat=sr.heat,
                lane=sr.lane,
                rank=sr.rank,
                points=sr.points,
                **common,
            )
            self._attach_result(st.meet, relay)
            self.report.relays_parsed += 1
            st.current_relays[sr.session] = relay
        if not has_result:
            relay = Relay(
                session=None,
                status=ResultStatus.ENTERED,
                time=None,
                relay_letter=relay_letter,
                total_age=total_age,
                **common,
            )
            self._attach_result(st.meet, relay)
            self.report.relays_parsed += 1
            st.current_relays[None] = relay
        st.current_relay_legs = {}
        st.relay_split_index = {}
        st.last_result_kind = "relay"

    def _h_f0(self, rec: Record) -> None:
        st = self.state
        if st is None or not st.current_relays:
            self._skip_orphan(rec, "F0 relay name with no preceding E0 relay event")
            return
        last, first, middle = parse_name(self._require_text(rec, 23, 28, "swimmer_name", "23/28"))
        sex = self._require_code(rec, 76, 1, Sex, "sex", "76/1")
        id_short = rec.text(51, 12)
        id_long = rec.text(93, 14)
        citizenship = self._citizenship(rec, 63, 3)
        birthday = self._date(rec, 66, 8, "birthday", "66/8", "M2")
        age_class = rec.text(74, 2)
        preferred = rec.text(107, 15)

        swimmer = self._resolve_relay_swimmer(
            id_short,
            id_long,
            first=first,
            last=last,
            middle=middle,
            sex=sex,
            birthday=birthday,
            citizenship=citizenship,
            preferred=preferred,
        )
        if swimmer is None:
            self._warn(
                rec,
                "id_short",
                "51/12",
                "M2",
                Severity.RECOVERED,
                IssueKind.MISSING,
                "relay swimmer has no USS#; leg kept with swimmer=None",
            )

        leg_time = self._opt_time(rec, 80)
        leg_course = self._opt_course(rec, 88)
        tk = decimal_value(rec.raw(89, 4))[1]
        takeoff = round(tk * 100) if tk is not None else None

        created: dict[Session | None, RelaySwim] = {}
        orders: dict[Session, RelayLegOrder] = {}
        for session, order_pos in _RELAY_LEG_SESSIONS:
            order = self._code(rec, order_pos, 1, RelayLegOrder, "order", f"{order_pos}/1", None)
            if order is None or order is RelayLegOrder.NOT_SWUM:
                continue
            orders[session] = order
            relay = st.current_relays.get(session)
            if relay is None:
                continue
            created[session] = _add_leg(relay, swimmer, order, age_class, citizenship)
            # Seed the G0 split index from the leg number so this leg's G0 lands at the
            # right distance even if an earlier leg's split was blank.
            leg_number = _LEG_NUMBERS.get(order)
            if leg_number is not None:
                st.relay_split_index[session] = leg_number - 1

        entered = st.current_relays.get(None)
        if entered is not None:
            # An entered relay has no session: use whichever leg order is set (finals
            # first). Entries files usually set none, giving an unassigned roster slot
            # (an alternate with order NOT_SWUM).
            order = orders.get(Session.FINALS) or next(
                iter(orders.values()), RelayLegOrder.NOT_SWUM
            )
            created[None] = _add_leg(entered, swimmer, order, age_class, citizenship)

        # The F0 carries one leg time/course/takeoff — file it on the finals leg.
        if created:
            target = created.get(Session.FINALS) or next(iter(created.values()))
            target.time = leg_time
            target.course = leg_course
            target.takeoff_time = takeoff

        st.current_relay_legs = created
        st.current_swimmer = swimmer
        st.last_result_kind = "relay"

    def _h_g0(self, rec: Record) -> None:
        st = self.state
        if st is None:
            self._skip_orphan(rec, "G0 splits with no preceding swim")
            return
        seq = self._require_int(rec, 56, 1, "sequence_number", "56/1")
        if seq < 1:
            self._warn(
                rec,
                "sequence_number",
                "56/1",
                "M1",
                Severity.RECOVERED,
                IssueKind.MALFORMED,
                f"sequence number {seq} < 1; treated as 1",
            )
            seq = 1
        increment = self._require_int(rec, 59, 4, "split_distance", "59/4")
        split_type: SplitType | None = None
        if rec.raw(63, 1).strip():
            split_type = self._require_code(rec, 63, 1, SplitType, "split_type", "63/1")
        else:
            self._warn(
                rec,
                "split_type",
                "63/1",
                "M1",
                Severity.RECOVERED,
                IssueKind.MISSING,
                "missing split_type; distances worked out from the finish",
            )
        session = self._code(rec, 144, 1, Session, "session", "144/1", None)

        result = self._g0_result(session)
        if result is None:
            self._skip_orphan(rec, "G0 splits could not be attached to a swim")
            return
        if split_type is None:
            self._hold_splits(rec, seq, result)
            return
        is_relay = st.last_result_kind == "relay"
        base = (seq - 1) * _SPLITS_PER_RECORD
        # Relay G0s carry whole-relay cumulative splits, one record per leg, each
        # restarting at slot 0. Offset by the preceding legs' distance using the leg
        # index (seeded per F0, advanced per G0) rather than a count of recorded
        # splits, so blank splits or a final leg with no F0 don't shift later marks.
        leg_offset = 0
        if is_relay:
            relay = self._g0_relay(session)
            if relay is not None:
                idx = st.relay_split_index.get(relay.session, 0)
                st.relay_split_index[relay.session] = idx + 1
                leg_offset = idx * relay.event.leg_distance()
        for j in range(_SPLITS_PER_RECORD):
            start = _FIRST_SPLIT_COL + j * _SPLIT_WIDTH
            tag, val = time_value(rec.raw(start, _SPLIT_WIDTH))
            if tag == "blank":
                continue  # a later slot may still hold a real time
            distance = leg_offset + increment * (base + j + 1)
            self._append_split(rec, result.splits, distance, val, split_type, column=f"{start}/8")

    def _hold_splits(self, rec: Record, seq: int, result: IndividualSwim | Relay) -> None:
        """Buffer a Team Manager `G0` until the swim's last one (see `_flush_splits`).

        Team Manager leaves the split type blank and gives twice the pool's length as
        the split distance, however far apart the splits are. They are cumulative, with
        `0.00` for one that wasn't recorded, and a relay's run on through all its legs.
        """
        st = self.state
        assert st is not None
        if st.pending_splits_result is not result:
            self._flush_splits()
        st.pending_splits_result = result
        for j in range(_SPLITS_PER_RECORD):
            start = _FIRST_SPLIT_COL + j * _SPLIT_WIDTH
            tag, val = time_value(rec.raw(start, _SPLIT_WIDTH))
            if tag == "blank":
                continue
            counter = (seq - 1) * _SPLITS_PER_RECORD + j + 1
            recorded = split_recorded(val)
            st.pending_splits.append(
                PendingSplit(rec, counter, recorded, val if recorded else None, f"{start}/8")
            )

    def _flush_splits(self) -> None:
        """Add the splits held for a swim, now that their distances can be told."""
        st = self.state
        if st is None:
            return
        splits, result = st.pending_splits, st.pending_splits_result
        st.pending_splits, st.pending_splits_result = [], None
        if not splits or result is None:
            return
        units = (
            _TEAM_MANAGER_LONG_COURSE_UNITS
            if result.event.course is Course.LCM
            else _TEAM_MANAGER_SPLIT_UNITS
        )
        self._place_splits(result, splits, units, _USUAL_TEAM_MANAGER_UNIT)

    def _g0_relay(self, session: Session | None) -> Relay | None:
        """Resolve the relay a G0's splits belong to (by session, else finals/first)."""
        st = self.state
        assert st is not None
        if not st.current_relays:
            return None
        return (
            (st.current_relays.get(session) if session is not None else None)
            or st.current_relays.get(Session.FINALS)
            or next(iter(st.current_relays.values()))
        )

    def _g0_result(self, session: Session | None) -> IndividualSwim | Relay | None:
        """Resolve the swim a `G0`'s splits belong to."""
        st = self.state
        assert st is not None
        if st.last_result_kind == "relay":
            # Splits go on the relay row (as in `.hy3`), which also covers G0s that
            # follow the E0 with no F0 leg records.
            return self._g0_relay(session)
        if st.last_result_kind == "individual" and st.current_individual_swims:
            for r in st.current_individual_swims:
                if session is not None and r.session is session:
                    return r
            return st.current_individual_swims[0]
        return None

    def _h_z0(self, rec: Record) -> None:
        self._commit_pending()
        notes = rec.text(14, 30)
        if notes is not None and self.source_file is not None:
            self.source_file = replace(self.source_file, notes=notes)
            for meet in self.meets:
                if meet.source_file is not None and meet.source_file.path == self.source_file.path:
                    meet.source_file = self.source_file
        self._z0_counts(rec)
        self.state = None

    def _z0_counts(self, rec: Record) -> None:
        actual_by_letter: Counter[str] = Counter()
        for rt, n in self.file_counts.items():
            actual_by_letter[rt[0]] += n
        for chk in _Z0_CHECKS:
            actual = self.meets_this_file if chk.letter is None else actual_by_letter[chk.letter]
            declared = int_value(rec.raw(chk.start, chk.length))[1]
            if declared is not None and declared != actual:
                self._warn(
                    rec,
                    chk.label,
                    chk.column,
                    None,
                    Severity.RECOVERED,
                    IssueKind.COUNT_MISMATCH,
                    f"Z0 declares {declared} {chk.label} but parsed {actual}",
                )


def _char_code[E: StrEnum](ch: str, enum_cls: type[E]) -> E | None:
    """Resolve a one-character code case-insensitively; None if blank or unknown."""
    try:
        return enum_cls(ch.strip().upper())
    except ValueError:
        return None


def _add_leg(
    relay: Relay,
    swimmer: Swimmer | None,
    order: RelayLegOrder,
    age_class: str | None,
    citizenship: CitizenshipOrCountry | None,
) -> RelaySwim:
    """Create a leg on ``relay``; NOT_SWUM/ALTERNATE orders go to its alternates."""
    leg = RelaySwim(
        swimmer=swimmer,
        relay=relay,
        order=order,
        status=relay.status,
        swimmer_age_class=age_class,
        citizenship=citizenship,
    )
    if order in (RelayLegOrder.NOT_SWUM, RelayLegOrder.ALTERNATE):
        relay.alternates.append(leg)
    else:
        relay.legs.append(leg)
        if swimmer is not None:
            swimmer.swims.append(leg)
    return leg


_HANDLERS: dict[str, Callable[[_Cl2Engine, Record], None]] = {
    "A0": _Cl2Engine._h_a0,
    "B1": _Cl2Engine._h_b1,
    "B2": _Cl2Engine._h_b2,
    "C1": _Cl2Engine._h_c1,
    "C2": _Cl2Engine._h_c2,
    "D0": _Cl2Engine._h_d0,
    "D1": _Cl2Engine._h_d1,
    "D2": _Cl2Engine._h_d2,
    "D3": _Cl2Engine._h_d3,
    "E0": _Cl2Engine._h_e0,
    "F0": _Cl2Engine._h_f0,
    "G0": _Cl2Engine._h_g0,
    "Z0": _Cl2Engine._h_z0,
}
