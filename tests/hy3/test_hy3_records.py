"""Record-level coverage for ``read_hy3``: every handler, enum mapping, and edge case."""

from __future__ import annotations

import datetime

import pytest
from conftest import (
    A1,
    B1_HY3,
    B2_HY3,
    C1_HY3,
    d1,
    e1,
    e2,
    f1,
    f2,
    f3,
    f3_slot,
    g1,
    g1_block,
    h1,
    hy3_rec,
    parse_hy3_lines,
)

from tunas import (
    AttachStatus,
    Course,
    Hy3FileType,
    IssueKind,
    ParseError,
    ResultStatus,
    Session,
    Severity,
    Sex,
    SplitType,
    Stroke,
)
from tunas.event import Event

_HEAD = [A1, B1_HY3, B2_HY3, C1_HY3]
_A1_TEAM_MANAGER = hy3_rec(
    (1, "A1"),
    (3, "09"),
    (5, "Exported Results"),
    (30, "Hy-Tek, Ltd"),
    (45, "Win-TM 7.0Ec"),
    (59, "05012021"),
)


def _one_swim(**e2_kw: str) -> list[str]:
    return [*_HEAD, d1(), e1(), e2(**e2_kw)]


# -- File / meet / source-file records (A1, B1, B2) ----------------------------


def test_a1_source_file() -> None:
    archive = parse_hy3_lines(_one_swim())
    sf = archive.meets[0].source_file
    assert sf is not None
    assert sf.hy3_file_type is Hy3FileType.MEET_RESULTS
    assert sf.software_name == "MM5 7.0Gb"
    assert sf.created == datetime.date(2021, 5, 1)
    assert sf.created_time == datetime.time(6, 52)
    assert sf.licensee == "Pacific Swimming"
    assert sf.file_type is None and sf.submitted_by_lsc is None


@pytest.mark.parametrize(
    "code,expected",
    [
        ("01", Hy3FileType.MERGED_ENTRIES),
        ("02", Hy3FileType.MEET_ENTRIES),
        ("04", Hy3FileType.MERGED_RESULTS),
        ("09", Hy3FileType.EXPORTED_RESULTS),
        ("17", Hy3FileType.CLUB_TIMES_EXPORT),
    ],
)
def test_a1_file_type_variants(code: str, expected: Hy3FileType) -> None:
    line = hy3_rec((1, "A1"), (3, code), (45, "MM5 7.0Gb"))
    archive = parse_hy3_lines([line, B1_HY3, C1_HY3, d1(), e1(), e2()])
    assert archive.meets[0].source_file is not None
    assert archive.meets[0].source_file.hy3_file_type is expected
    assert not archive.report.warnings_for(field="hy3_file_type")


def test_a1_malformed_time_recovers() -> None:
    bad = hy3_rec((1, "A1"), (3, "07"), (45, "MM5"), (68, "99:99 ZZ"))
    archive = parse_hy3_lines([bad, B1_HY3, C1_HY3, d1(), e1(), e2()])
    assert archive.meets[0].source_file is not None
    assert archive.meets[0].source_file.created_time is None
    assert archive.report.warnings_for(field="created_time", kind=IssueKind.MALFORMED)


def test_b1_meet_metadata() -> None:
    archive = parse_hy3_lines(_one_swim())
    m = archive.meets[0]
    assert m.name == "Winter Distance Classic"
    assert m.venue == "Rinconada Pool"
    assert m.start_date == datetime.date(2021, 5, 1)
    assert m.end_date == datetime.date(2021, 5, 2)
    assert m.age_up_date == datetime.date(2021, 5, 1)
    assert m.altitude == 12


def test_organization_is_none() -> None:
    # `.hy3` carries no ORG code, so it is never defaulted to USS.
    archive = parse_hy3_lines(_one_swim())
    meet = archive.meets[0]
    assert meet.organization is None
    assert all(club.organization is None for club in meet.clubs)
    assert meet.clubs
    assert all(result.organization is None for result in meet.results)
    assert meet.results


@pytest.mark.parametrize(
    "b1", [hy3_rec((1, "B1"), (3, "No Date Meet")), hy3_rec((1, "B1"), (93, "05012021"))]
)
def test_b1_missing_start_date_or_name_is_fatal(b1: str) -> None:
    with pytest.raises(ParseError):
        parse_hy3_lines([A1, b1, C1_HY3, d1(), e1(), e2()])


def test_b2_course_and_sanction() -> None:
    archive = parse_hy3_lines(_one_swim())
    assert archive.meets[0].course is Course.SCY
    assert archive.meets[0].sanction_number == "21-042"


def test_b2_long_sanction() -> None:
    # A sanction can run to col 125.
    b2 = hy3_rec((1, "B2"), (99, "Y"), (109, "PC-26-104 / 26-1B"))
    archive = parse_hy3_lines([A1, B1_HY3, b2, C1_HY3, d1(), e1(), e2()])
    assert archive.meets[0].sanction_number == "PC-26-104 / 26-1B"


def test_b2_lcm_course() -> None:
    b2 = hy3_rec((1, "B2"), (99, "L"))
    archive = parse_hy3_lines(
        [A1, B1_HY3, b2, C1_HY3, d1(), e1(stroke="A", dist="100"), e2(course="L")]
    )
    assert archive.meets[0].course is Course.LCM
    assert archive.meets[0].individual_swims[0].event is Event.FREE_100_LCM


# -- Team records (C1, C3) and the ignored C2 ----------------------------------


def test_c1_club() -> None:
    archive = parse_hy3_lines(_one_swim())
    club = archive.meets[0].clubs[0]
    # LSC-prefixed to match read_cl2.
    assert club.team_code == "PCPASA"
    assert club.full_name == "Palo Alto Stanford Aquatics"
    assert club.lsc is not None and club.lsc.name == "PACIFIC"
    assert len(club.swimmers) == 1 and len(club.results) == 1


def test_c1_team_code_without_lsc() -> None:
    c1 = hy3_rec((1, "C1"), (3, "ABC"), (8, "Some Team"))
    archive = parse_hy3_lines([A1, B1_HY3, B2_HY3, c1, d1(), e1(), e2()])
    club = archive.meets[0].clubs[0]
    assert club.team_code == "ABC"
    assert club.lsc is None


def test_c1_team_code_keeps_an_lsc_it_does_not_know() -> None:
    # read_cl2 keeps whatever LSC its C1 code carries, so an unknown one still prefixes.
    c1 = hy3_rec((1, "C1"), (3, "MAC"), (8, "Some Team"), (54, "US"))
    archive = parse_hy3_lines([A1, B1_HY3, B2_HY3, c1, d1(), e1(), e2()])
    club = archive.meets[0].clubs[0]
    assert club.team_code == "USMAC"
    assert club.lsc is None


def test_c3_email() -> None:
    # 36 columns, to the end of the data.
    email = "head.coach@a-long-club-name.example"
    c3 = hy3_rec((1, "C3"), (93, email))
    archive = parse_hy3_lines([A1, B1_HY3, B2_HY3, C1_HY3, c3, d1(), e1(), e2()])
    assert archive.meets[0].clubs[0].email == email


@pytest.mark.parametrize(
    "line",
    [
        hy3_rec((1, "C2"), (3, "123 Pool St"), (63, "Palo Alto")),
        hy3_rec((1, "C8")),
        # Coach/contact names from Team Manager (C4/C5) and Meet Manager entries (C6/C7).
        *(hy3_rec((1, code), (3, "Pat Coach")) for code in ("C4", "C5", "C6", "C7")),
    ],
)
def test_known_team_records_ignored_without_warning(line: str) -> None:
    archive = parse_hy3_lines([A1, B1_HY3, B2_HY3, C1_HY3, line, d1(), e1(), e2()])
    assert len(archive.meets[0].clubs) == 1
    assert len(archive.meets[0].individual_swims) == 1
    assert not archive.report.warnings_for(record_type=line[:2])


def test_c1_repeated_team_reused() -> None:
    lines = [
        A1,
        B1_HY3,
        B2_HY3,
        C1_HY3,
        d1(number="1"),
        e1(number="1"),
        e2(),
        C1_HY3,
        d1(number="2"),
        e1(number="2"),
        e2(),
    ]
    archive = parse_hy3_lines(lines)
    assert len(archive.meets[0].clubs) == 1
    assert len(archive.meets[0].clubs[0].swimmers) == 2


def test_unattached_team_creates_no_club() -> None:
    un = hy3_rec((1, "C1"), (3, "UN"), (8, "Unattached"), (54, "PC"))
    archive = parse_hy3_lines([A1, B1_HY3, B2_HY3, un, d1(), e1(), e2()])
    m = archive.meets[0]
    assert m.clubs == []
    assert m.swimmers[0].club is None
    assert m.individual_swims[0].club is None
    assert m.individual_swims[0].attach_status is AttachStatus.UNATTACHED


# -- Athlete (D1) --------------------------------------------------------------


def test_d1_swimmer_fields() -> None:
    line = d1(
        sex="M",
        number="7",
        last="Lim",
        first="Adrian",
        preferred="AJ",
        middle="Q",
        member="ADR*LIM*082299",
        birth="08221999",
        age="17",
        citizen="USA",
    )
    archive = parse_hy3_lines([A1, B1_HY3, B2_HY3, C1_HY3, line, e1(number="7"), e2()])
    sw = archive.meets[0].swimmers[0]
    assert sw.sex is Sex.MALE
    assert (sw.last_name, sw.first_name) == ("Lim", "Adrian")
    assert sw.preferred_first_name == "AJ"
    assert sw.middle_initial == "Q"
    # The 14-char member ID is id_long; id_short is its 12-char prefix, as in read_cl2.
    assert sw.id_long == "ADR*LIM*082299"
    assert sw.id_short == "ADR*LIM*0822"
    assert sw.birthday == datetime.date(1999, 8, 22)
    assert sw.citizenship is not None and sw.citizenship.name == "UNITED_STATES"
    assert sw.individual_swims[0].swimmer_age_class == "17"


@pytest.mark.parametrize("age,expected", [("0", "JR"), ("17", "17")])
def test_d1_age_class_age_wins_over_grade(age: str, expected: str) -> None:
    # Scholastic meets record a grade with a zero age; matches read_cl2's "age or class".
    line = d1(age=age, grade="JR")
    archive = parse_hy3_lines([A1, B1_HY3, B2_HY3, C1_HY3, line, e1(), e2()])
    assert archive.meets[0].swimmers[0].individual_swims[0].swimmer_age_class == expected


def test_d1_attached_swim_default_attach_status() -> None:
    archive = parse_hy3_lines([A1, B1_HY3, B2_HY3, C1_HY3, d1(), e1(), e2()])
    assert archive.meets[0].individual_swims[0].attach_status is AttachStatus.ATTACHED


def test_d1_wodob_blank_birthday() -> None:
    line = d1(birth="", age="11")
    archive = parse_hy3_lines([A1, B1_HY3, B2_HY3, C1_HY3, line, e1(), e2()])
    sw = archive.meets[0].swimmers[0]
    assert sw.birthday is None
    assert sw.individual_swims[0].swimmer_age_class == "11"
    assert archive.report.warnings_for(record_type="D1", field="birthday")


def test_d1_no_number_skipped() -> None:
    line = d1(number="")
    archive = parse_hy3_lines([A1, B1_HY3, B2_HY3, C1_HY3, line, e1(number=""), e2()])
    assert archive.meets[0].swimmers == []
    assert archive.report.warnings_for(
        record_type="D1", field="athlete_number", severity=Severity.SKIPPED
    )


def test_d1_blank_first_name_skipped() -> None:
    # Data quality, not structural: skipped leniently, raises only under strict.
    lines = [A1, B1_HY3, B2_HY3, C1_HY3, d1(first=""), e1(), e2()]
    archive = parse_hy3_lines(lines)
    assert archive.meets[0].swimmers == []
    assert archive.meets[0].individual_swims == []
    assert archive.report.warnings_for(
        record_type="D1", field="first_name", severity=Severity.SKIPPED
    )
    with pytest.raises(ParseError):
        parse_hy3_lines(lines, strict=True)


def test_d1_orphan_without_meet() -> None:
    archive = parse_hy3_lines([A1, d1()])
    assert archive.report.warnings_for(record_type="D1", kind=IssueKind.ORPHANED)


# -- Individual entry + result (E1, E2) ----------------------------------------


def test_e1_e2_individual_swim() -> None:
    lines = [
        *_HEAD,
        d1(),
        e1(
            dist="100",
            stroke="A",
            seed="62.50",
            seed_course="Y",
            conv_seed="61.00",
            conv_course="Y",
        ),
        e2(rnd="F", time="61.64", course="Y", heat="4", lane="7", place="3"),
    ]
    archive = parse_hy3_lines(lines)
    swim = archive.meets[0].individual_swims[0]
    assert swim.event is Event.FREE_100_SCY
    assert swim.event_sex is Sex.FEMALE  # event-sex 'G' (Girls) -> FEMALE
    assert swim.session.name == "FINALS"
    assert swim.status is ResultStatus.OK
    assert str(swim.time) == "1:01.64"
    assert swim.heat == 4 and swim.lane == 7 and swim.rank == 3
    assert str(swim.seed_time) == "1:02.50" and swim.seed_course is Course.SCY
    assert str(swim.converted_seed_time) == "1:01.00"
    assert swim.date == datetime.date(2021, 5, 1)


@pytest.mark.parametrize(
    "letter,stroke",
    [
        ("A", Stroke.FREESTYLE),
        ("B", Stroke.BACKSTROKE),
        ("C", Stroke.BREASTSTROKE),
        ("D", Stroke.BUTTERFLY),
        ("E", Stroke.INDIVIDUAL_MEDLEY),
    ],
)
def test_e1_stroke_letters(letter: str, stroke: Stroke) -> None:
    archive = parse_hy3_lines([*_HEAD, d1(), e1(dist="100", stroke=letter), e2(course="Y")])
    assert archive.meets[0].individual_swims[0].event.stroke is stroke


@pytest.mark.parametrize(
    "code,sex",
    [
        ("W", Sex.FEMALE),
        ("G", Sex.FEMALE),
        ("F", Sex.FEMALE),  # Team Manager exports
        ("M", Sex.MALE),
        ("B", Sex.MALE),
        ("X", Sex.MIXED),
    ],
)
def test_e1_event_sex_mapping(code: str, sex: Sex) -> None:
    archive = parse_hy3_lines([*_HEAD, d1(), e1(event_sex=code), e2()])
    assert archive.meets[0].individual_swims[0].event_sex is sex
    assert not archive.report.warnings_for(field="event_sex")


def test_e1_nt_seed_has_no_course() -> None:
    # A `0.00` seed still carries a course letter; it reads as no seed, like read_cl2's NT.
    lines = [*_HEAD, d1(), e1(seed="0.00", seed_course="Y", conv_seed="0.00"), e2()]
    swim = parse_hy3_lines(lines).meets[0].individual_swims[0]
    assert swim.seed_time is None and swim.seed_course is None
    assert swim.converted_seed_time is None and swim.converted_seed_course is None


def test_e1_unknown_event_sex_skips_swim() -> None:
    archive = parse_hy3_lines([*_HEAD, d1(), e1(event_sex="Z"), e2()])
    assert archive.meets[0].individual_swims == []
    assert archive.report.warnings_for(field="event_sex", kind=IssueKind.UNKNOWN_CODE)


def test_e1_blank_event_sex_skips_swim_silently() -> None:
    archive = parse_hy3_lines([*_HEAD, d1(), e1(event_sex=" "), e2()])
    assert archive.meets[0].individual_swims == []
    assert not archive.report.warnings_for(field="event_sex")
    assert archive.report.warnings_for(field="event", severity=Severity.SKIPPED)


def test_e1_diving_stroke_unresolvable_skipped() -> None:
    archive = parse_hy3_lines([*_HEAD, d1(), e1(dist="6", stroke="F"), e2()])
    assert archive.meets[0].individual_swims == []
    assert archive.report.warnings_for(field="event", severity=Severity.SKIPPED)


def test_blank_result_course_falls_back_to_the_meet_then_the_seed() -> None:
    lines = [
        *_HEAD,
        d1(),
        e1(dist="100", seed_course="L", conv_course="L"),
        e2(course="", time="0.00", status="R"),
        e1(dist="1500", seed_course="L", conv_course="L"),  # not swum in the meet's yards
        e2(course="", time="0.00", status="R"),
        f1(dist="200", stroke="E"),
        f2(course="", time="0.00", status="Q"),
    ]
    archive = parse_hy3_lines(lines)
    assert [r.event for r in archive.meets[0].results] == [
        Event.FREE_100_SCY,
        Event.FREE_1500_LCM,
        Event.MEDLEY_200_RELAY_SCY,
    ]
    assert archive.report.warnings == []


def test_unresolvable_event_warning_reports_entry_stroke_not_heat() -> None:
    # The warning must report E1's stroke, not the digit in E2's heat column (col 22).
    archive = parse_hy3_lines([*_HEAD, d1(), e1(dist="75", stroke="A"), e2(heat="25")])
    warning = archive.report.warnings_for(field="event", severity=Severity.SKIPPED)[0]
    assert f"stroke={Stroke.FREESTYLE}" in warning.reason
    assert "stroke=2" not in warning.reason


def test_e2_orphan_without_e1() -> None:
    archive = parse_hy3_lines([*_HEAD, d1(), e2()])
    assert archive.meets[0].individual_swims == []
    assert archive.report.warnings_for(record_type="E2", kind=IssueKind.ORPHANED)


def test_e2_no_athlete_skipped() -> None:
    archive = parse_hy3_lines([*_HEAD, d1(number="1"), e1(number="999"), e2()])
    assert archive.meets[0].individual_swims == []
    assert archive.report.warnings_for(record_type="E2", kind=IssueKind.ORPHANED)


@pytest.mark.parametrize(
    "flag,status,has_time",
    [
        ("", ResultStatus.OK, True),
        ("Q", ResultStatus.DQ, True),
        ("D", ResultStatus.DNF, False),
        ("F", ResultStatus.NS, False),
        ("R", ResultStatus.NS, False),
        ("S", ResultStatus.OK, True),
    ],
)
def test_e2_status_flags(flag: str, status: ResultStatus, has_time: bool) -> None:
    archive = parse_hy3_lines([*_HEAD, d1(), e1(), e2(time="61.64", status=flag)])
    swim = archive.meets[0].individual_swims[0]
    assert swim.status is status
    assert (swim.time is not None) == has_time


@pytest.mark.parametrize("flag", ["", "R", "F", "Q", "S"])
def test_untimed_result_of_a_scratched_entry_is_a_scratch(flag: str) -> None:
    lines = [*_HEAD, d1(), e1(scratched="Y"), e2(time="0.00", status=flag, dqcode="3D")]
    swim = parse_hy3_lines(lines).meets[0].individual_swims[0]
    assert swim.status is ResultStatus.SCR
    assert swim.time is None and swim.dq_code is None


def test_scratched_entry_that_was_swum_keeps_its_time() -> None:
    lines = [*_HEAD, d1(), e1(scratched="Y"), e2(time="61.64")]
    swim = parse_hy3_lines(lines).meets[0].individual_swims[0]
    assert swim.status is ResultStatus.OK and str(swim.time) == "1:01.64"


@pytest.mark.parametrize("rnd", ["P", "S"])
def test_scratched_final_is_marked_on_the_qualifying_swim(rnd: str) -> None:
    # `S` marks a good prelim whose swimmer then scratched the final.
    swim = parse_hy3_lines(_one_swim(rnd=rnd, status="S")).meets[0].individual_swims[0]
    assert swim.status is ResultStatus.OK and str(swim.time) == "1:01.64"
    assert swim.scratched_final
    normal = parse_hy3_lines(_one_swim(rnd=rnd)).meets[0].individual_swims[0]
    assert not normal.scratched_final


def test_scratched_flag_on_a_final_or_without_a_time() -> None:
    final = parse_hy3_lines(_one_swim(rnd="F", status="S")).meets[0].individual_swims[0]
    assert final.status is ResultStatus.OK and not final.scratched_final
    untimed = parse_hy3_lines(_one_swim(rnd="P", time="0.00", status="S")).meets[0]
    assert untimed.individual_swims[0].status is ResultStatus.SCR
    assert not untimed.individual_swims[0].scratched_final


@pytest.mark.parametrize(
    "flag,status,scratched_final",
    [
        ("", ResultStatus.EXHIBITION, False),
        ("S", ResultStatus.EXHIBITION, True),
        ("Q", ResultStatus.DQ, False),
        ("R", ResultStatus.NS, False),
    ],
)
def test_exhibition_flag(flag: str, status: ResultStatus, scratched_final: bool) -> None:
    lines = [*_HEAD, d1(), e1(exhibition="X"), e2(rnd="P", status=flag, exhibition="X")]
    swim = parse_hy3_lines(lines).meets[0].individual_swims[0]
    assert swim.status is status and swim.scratched_final is scratched_final


def test_exhibition_flag_on_the_entry_alone_is_not_enough() -> None:
    lines = [*_HEAD, d1(), e1(exhibition="X"), e2()]
    assert parse_hy3_lines(lines).meets[0].individual_swims[0].status is ResultStatus.OK


def test_e2_dq_keeps_time_and_code() -> None:
    archive = parse_hy3_lines([*_HEAD, d1(), e1(), e2(time="61.64", status="Q", dqcode="3D")])
    swim = archive.meets[0].individual_swims[0]
    assert swim.status is ResultStatus.DQ
    assert str(swim.time) == "1:01.64"
    assert swim.dq_code == "3D"


def test_e2_unknown_status_recovers_to_ok() -> None:
    archive = parse_hy3_lines([*_HEAD, d1(), e1(), e2(status="Z")])
    assert archive.meets[0].individual_swims[0].status is ResultStatus.OK
    assert archive.report.warnings_for(field="status", kind=IssueKind.UNKNOWN_CODE)


@pytest.mark.parametrize(
    "rnd,event_type,session",
    [
        ("P", "", Session.PRELIMS),
        ("S", "", Session.SEMI_FINALS),
        ("F", "", Session.FINALS),
        ("F", "T", Session.FINALS),  # time trial
        ("F", "S", Session.SWIM_OFFS),  # a swim-off is its own event, with only a final
        ("P", "S", Session.PRELIMS),
    ],
)
def test_e2_rounds(rnd: str, event_type: str, session: Session) -> None:
    archive = parse_hy3_lines([*_HEAD, d1(), e1(event_type=event_type), e2(rnd=rnd)])
    assert archive.meets[0].individual_swims[0].session is session
    assert archive.report.warnings == []


@pytest.mark.parametrize(
    "rnd,session",
    [
        ("P", Session.PRELIMS),
        ("I", Session.SEMI_FINALS),
        ("F", Session.FINALS),
        ("S", Session.SWIM_OFFS),  # a semi-final in Meet Manager's files
        ("T", Session.FINALS),  # time trial
    ],
)
def test_team_manager_rounds(rnd: str, session: Session) -> None:
    lines = [_A1_TEAM_MANAGER, *_HEAD[1:], d1(), e1(), e2(rnd=rnd), f1(), f2(rnd=rnd)]
    archive = parse_hy3_lines(lines)
    (meet,) = archive.meets
    assert meet.individual_swims[0].session is session
    assert meet.relays[0].session is session
    assert archive.report.warnings == []


@pytest.mark.parametrize("rnd", ["Z", "I", "T"])  # `I` and `T` are Team Manager's
def test_e2_unknown_round_warns_and_defaults_to_finals(rnd: str) -> None:
    archive = parse_hy3_lines(_one_swim(rnd=rnd))
    assert archive.meets[0].individual_swims[0].session is Session.FINALS
    assert archive.report.warnings_for(field="round", kind=IssueKind.UNKNOWN_CODE)


def test_e2_zero_time_is_none() -> None:
    archive = parse_hy3_lines([*_HEAD, d1(), e1(), e2(time="0.00", status="F")])
    assert archive.meets[0].individual_swims[0].time is None


def test_e2_negative_or_zero_place_is_none() -> None:
    archive = parse_hy3_lines([*_HEAD, d1(), e1(), e2(place="0")])
    assert archive.meets[0].individual_swims[0].rank is None


def test_e2_backup_times() -> None:
    archive = parse_hy3_lines(
        [*_HEAD, d1(), e1(), e2(time="61.64", watch1="61.60", watch2="61.70", watch3="0.00")]
    )
    swim = archive.meets[0].individual_swims[0]
    assert [str(t) for t in swim.backup_times] == ["1:01.60", "1:01.70"]


def test_e2_backup_time_fills_its_field() -> None:
    # A faulty timer's reading can need all eight columns.
    swim = parse_hy3_lines(_one_swim(watch1="12345.67")).meets[0].individual_swims[0]
    assert [str(t) for t in swim.backup_times] == ["205:45.67"]


# -- Points (E1, F1) -----------------------------------------------------------


@pytest.mark.parametrize(
    "points,jd_points,expected",
    [
        ("20.00", "0.00", 20.0),
        ("4.50", "", 4.5),  # a tie
        ("0.00", "0.00", None),
        ("20.00", "40.00", 40.0),  # judge's-decision points replace the computed ones
        ("20.00", "-1.00", None),
    ],
)
def test_points(points: str, jd_points: str, expected: float | None) -> None:
    lines = [*_HEAD, d1(), e1(points=points, jd_points=jd_points), e2()]
    assert parse_hy3_lines(lines).meets[0].individual_swims[0].points == expected


@pytest.mark.parametrize("rounds", ["FP", "PF", "FSP", "PSF"])
def test_points_are_only_on_the_last_round(rounds: str) -> None:
    # Every round's `E1` repeats the event's points; adding them all up would double them.
    lines = [*_HEAD, d1()]
    for rnd in rounds:
        lines += [e1(event_number="12", points="16.00"), e2(rnd=rnd)]
    swims = parse_hy3_lines(lines).meets[0].individual_swims
    assert {s.session: s.points for s in swims if s.points} == {Session.FINALS: 16.0}


def test_points_stay_on_a_prelim_with_no_final() -> None:
    lines = [*_HEAD, d1(), e1(event_number="12", points="3.00"), e2(rnd="P")]
    assert parse_hy3_lines(lines).meets[0].individual_swims[0].points == 3.0


def test_points_of_events_that_share_a_number() -> None:
    lines = [
        *_HEAD,
        d1(),
        e1(event_number="49A", dist="200", stroke="B", points="7.00"),
        e2(),
        e1(event_number="49A", dist="100", stroke="B", points="9.00"),
        e2(rnd="P"),
    ]
    assert [s.points for s in parse_hy3_lines(lines).meets[0].individual_swims] == [7.0, 9.0]


def test_points_with_prelims_in_yards_and_finals_in_meters() -> None:
    lines = [
        *_HEAD,
        d1(),
        e1(event_number="41", dist="50", points="4.00"),
        e2(rnd="F", course="L"),
        e1(event_number="41", dist="50", points="4.00"),
        e2(rnd="P", course="Y"),
    ]
    assert [s.points for s in parse_hy3_lines(lines).meets[0].individual_swims] == [4.0, None]


def test_relay_points_belong_to_each_relay() -> None:
    lines = [
        *_HEAD,
        f1(letter="A", event_number="9", points="40.00"),
        f2(rnd="F"),
        f1(letter="A", event_number="9", points="40.00"),
        f2(rnd="P"),
        f1(letter="B", event_number="9", points="26.00"),
        f2(rnd="F"),
    ]
    relays = parse_hy3_lines(lines).meets[0].relays
    assert [(r.relay_letter, r.points) for r in relays] == [("A", 40.0), ("A", None), ("B", 26.0)]


# -- Relays (F1, F2, F3) -------------------------------------------------------


def _relay_meet() -> list[str]:
    return [
        *_HEAD,
        d1(number="1", last="Aa", first="A", member="MEMBERAAAAAA01"),
        e1(number="1"),
        e2(),
        d1(number="2", last="Bb", first="B", member="MEMBERBBBBBB02"),
        e1(number="2"),
        e2(),
        f1(letter="A", dist="200", stroke="A"),
        f2(time="105.95", place="1"),
        f3(f3_slot("F", "1", "Aa", "F", "1"), f3_slot("F", "2", "Bb", "F", "2")),
    ]


def test_relay_basic() -> None:
    archive = parse_hy3_lines(_relay_meet())
    relay = archive.meets[0].relays[0]
    assert relay.event is Event.FREE_200_RELAY_SCY
    assert relay.event_sex is Sex.MIXED
    assert relay.relay_letter == "A"
    assert str(relay.time) == "1:45.95"
    assert relay.rank == 1
    assert [leg.order.name for leg in relay.legs] == ["LEG_1", "LEG_2"]
    assert [leg.swimmer.last_name for leg in relay.legs] == ["Aa", "Bb"]
    assert archive.meets[0].swimmers[0].relay_swims[0].relay is relay


def test_relay_medley_stroke() -> None:
    lines = [*_HEAD, f1(letter="A", dist="200", stroke="E"), f2(time="120.00")]
    archive = parse_hy3_lines(lines)
    assert archive.meets[0].relays[0].event is Event.MEDLEY_200_RELAY_SCY


@pytest.mark.parametrize(
    "dist,stroke,event",
    [
        ("100", "A", Event.FREE_100_RELAY_SCY),
        ("100", "E", Event.MEDLEY_100_RELAY_SCY),
        ("100", "B", Event.BACK_100_RELAY_SCY),
        ("200", "C", Event.BREAST_200_RELAY_SCY),
        ("200", "D", Event.FLY_200_RELAY_SCY),
    ],
)
def test_short_and_single_stroke_relays(dist: str, stroke: str, event: Event) -> None:
    archive = parse_hy3_lines([*_HEAD, f1(dist=dist, stroke=stroke), f2(time="105.95")])
    assert archive.meets[0].relays[0].event is event
    assert archive.report.warnings == []


def test_relay_status_exhibition_and_session() -> None:
    lines = [
        *_HEAD,
        f1(letter="A"),
        f2(rnd="P", status="S"),
        f1(letter="B"),
        f2(exhibition="X"),
        f1(letter="C"),
        f2(time="0.00", status="R"),
        f3(f3_slot("F", "9", "Zz", "F", "1")),
    ]
    qualified, exhibition, no_show = parse_hy3_lines(lines).meets[0].relays
    assert qualified.status is ResultStatus.OK and qualified.scratched_final
    assert qualified.session is Session.PRELIMS
    assert exhibition.status is ResultStatus.EXHIBITION
    assert no_show.status is ResultStatus.NS
    assert no_show.legs[0].status is ResultStatus.NS


def test_relay_takeoff_times() -> None:
    legs = [f3_slot("F", str(i), "Xx", "F", str(i)) for i in range(1, 6)]
    lines = [
        *_HEAD,
        f1(letter="A"),
        f2(takeoffs=("+0.71", "0.23", "-0.05", "NRT")),
        f3(*legs),
        f1(letter="B"),
        f2(takeoffs=("0.00", "", "+0.08")),
        f3(*legs),
    ]
    first, second = parse_hy3_lines(lines).meets[0].relays
    assert [leg.takeoff_time for leg in first.legs] == [71, 23, -5, None]
    assert [leg.takeoff_time for leg in second.legs] == [None, None, 8, None]
    assert first.alternates[0].takeoff_time is None


def test_relay_alternate_leg() -> None:
    lines = [
        *_HEAD,
        d1(number="3", last="Cc", first="C", member="MEMBERCCCCCC03"),
        f1(letter="A", dist="200", stroke="A"),
        f2(time="105.95"),
        f3(f3_slot("F", "3", "Cc", "F", "A")),  # leg char 'A' -> alternate
    ]
    archive = parse_hy3_lines(lines)
    relay = archive.meets[0].relays[0]
    assert relay.legs == []
    assert len(relay.alternates) == 1 and relay.alternates[0].swimmer is not None
    assert archive.meets[0].swimmers[0].relay_swims == []


def test_relay_leg_unknown_athlete_kept_with_none_swimmer() -> None:
    lines = [
        *_HEAD,
        f1(letter="A", dist="200", stroke="A"),
        f2(time="105.95"),
        f3(f3_slot("F", "99", "Zz", "F", "1")),
    ]
    archive = parse_hy3_lines(lines)
    assert archive.meets[0].relays[0].legs[0].swimmer is None


def test_f2_orphan_without_f1() -> None:
    archive = parse_hy3_lines([*_HEAD, f2(time="105.95")])
    assert archive.meets[0].relays == []
    assert archive.report.warnings_for(record_type="F2", kind=IssueKind.ORPHANED)


def test_f3_orphan_without_f2() -> None:
    archive = parse_hy3_lines([*_HEAD, f3(f3_slot("F", "1", "Aa", "F", "1"))])
    assert archive.report.warnings_for(record_type="F3", kind=IssueKind.ORPHANED)


def test_f1_missing_letter_is_fatal() -> None:
    bad = hy3_rec((1, "F1"), (15, "X"), (19, "200"), (22, "A"))
    with pytest.raises(ParseError):
        parse_hy3_lines([*_HEAD, bad, f2(time="105.95")])


def test_relay_unresolvable_event_skipped() -> None:
    archive = parse_hy3_lines([*_HEAD, f1(letter="A", dist="201", stroke="A"), f2(time="105.95")])
    assert archive.meets[0].relays == []
    assert archive.report.warnings_for(field="event", severity=Severity.SKIPPED)


# -- Splits (G1) ---------------------------------------------------------------


def test_g1_individual_splits() -> None:
    lines = [
        *_HEAD,
        d1(),
        e1(dist="100", stroke="A"),
        e2(time="61.64"),
        g1(g1_block("F", 2, "29.00"), g1_block("F", 4, "61.64")),
    ]
    archive = parse_hy3_lines(lines)
    splits = archive.meets[0].individual_swims[0].splits
    assert [(s.distance, str(s.time), s.split_type) for s in splits] == [
        (50, "29.00", SplitType.CUMULATIVE),
        (100, "1:01.64", SplitType.CUMULATIVE),
    ]
    assert archive.report.splits_parsed == 2


def test_g1_skips_zero_placeholder() -> None:
    lines = [
        *_HEAD,
        d1(),
        e1(dist="100", stroke="A"),
        e2(),
        g1(g1_block("F", 2, "0.00"), g1_block("F", 4, "61.64")),
    ]
    archive = parse_hy3_lines(lines)
    splits = archive.meets[0].individual_swims[0].splits
    assert [s.distance for s in splits] == [100]  # the 0.00 placeholder is dropped
    assert archive.report.splits_parsed == 1


def test_g1_malformed_time_kept_as_none() -> None:
    lines = [
        *_HEAD,
        d1(),
        e1(dist="100", stroke="A"),
        e2(),
        g1(g1_block("F", 2, "29.00"), "F 4 xx.yy "),
    ]
    archive = parse_hy3_lines(lines)
    splits = archive.meets[0].individual_swims[0].splits
    assert any(s.time is None for s in splits)
    assert archive.report.warnings_for(field="split_time", kind=IssueKind.MALFORMED)


def test_g1_malformed_counter_skipped() -> None:
    lines = [*_HEAD, d1(), e1(dist="100", stroke="A"), e2(), g1("F** 29.00 ")]
    archive = parse_hy3_lines(lines)
    assert archive.meets[0].individual_swims[0].splits == []
    assert archive.report.warnings_for(field="split_distance", kind=IssueKind.MALFORMED)


def _splits(
    dist: str, time: str, *entries: tuple[int, str], course: str = "Y"
) -> list[tuple[int, str]]:
    """The splits read for one swim from its `G1` (counter, time) entries, 11 to a line."""
    blocks = [g1_block("F", counter % 100, split) for counter, split in entries]
    lines = [*_HEAD, d1(), e1(dist=dist), e2(time=time, course=course)]
    lines += [g1(*blocks[i : i + 11]) for i in range(0, len(blocks), 11)]
    archive = parse_hy3_lines(lines)
    assert archive.report.warnings == []
    splits = archive.meets[0].individual_swims[0].splits
    assert archive.report.splits_parsed == len(splits)
    return [(s.distance, str(s.time)) for s in splits]


def test_g1_relay_splits() -> None:
    lines = [
        *_HEAD,
        f1(dist="200"),
        f2(time="105.95"),
        g1(g1_block("F", 2, "25.10"), g1_block("F", 4, "0.00"), g1_block("F", 8, "105.95")),
        f3(f3_slot("F", "1", "Aa", "F", "1")),
    ]
    (relay,) = parse_hy3_lines(lines).meets[0].relays
    assert [(s.distance, str(s.time)) for s in relay.splits] == [(50, "25.10"), (200, "1:45.95")]
    assert len(relay.legs) == 1


def test_g1_long_course_counts_25s() -> None:
    splits = _splits("200", "130.00", (2, "31.00"), (4, "64.00"), (8, "130.00"), course="L")
    assert splits == [(50, "31.00"), (100, "1:04.00"), (200, "2:10.00")]


@pytest.mark.parametrize("course,counters", [("L", (2, 4)), ("Y", (1, 2, 4))])
def test_g1_unit_of_50(course: str, counters: tuple[int, ...]) -> None:
    entries = [(c, f"{c * 30}.00") for c in counters]
    splits = _splits("200", "120.00", *entries, course=course)
    assert [d for d, _ in splits] == [c * 50 for c in counters]


def test_g1_last_split_is_the_finish_when_touches_were_missed() -> None:
    # The lone split of a 100 is its finish, not the 50...
    assert _splits("100", "58.12", (2, "58.12")) == [(100, "58.12")]
    # ...a counter that gives no possible unit counts 25s...
    assert _splits("400", "262.81", (4, "68.01"), (6, "262.81")) == [
        (100, "1:08.01"),
        (400, "4:22.81"),
    ]
    # ...and so do even counters that would give 50 in a 25-yard pool.
    assert _splits("400", "254.89", (4, "77.57"), (6, "0.00"), (8, "254.89")) == [
        (100, "1:17.57"),
        (400, "4:14.89"),
    ]


def test_g1_counter_wraps_after_99() -> None:
    # A 1500 counted in 12.5s runs 4, 8, ... 96, 00, 04, ... 20.
    entries = [(c, f"{c * 10}.00") for c in range(4, 124, 4)]
    splits = _splits("1500", "1200.00", *entries, course="L")
    assert [d for d, _ in splits] == list(range(50, 1550, 50))
    assert splits[-1] == (1500, "20:00.00")


def test_g1_splits_after_the_finish_are_dropped() -> None:
    # The timing system ran on into the next race, then repeated the finish time.
    entries = [(2, "24.00"), (4, "49.86"), (6, "75.00"), (8, "0.00"), (10, "49.86")]
    assert _splits("100", "49.86", *entries) == [(50, "24.00"), (100, "49.86")]


def test_g1_early_split_with_the_finish_time_is_not_the_finish() -> None:
    # A missed touch can put the finish time on an earlier split. 500 yards at counter
    # 18 is no possible unit, so the finish is still the last split.
    entries = [(c, f"{c * 15}.00") for c in range(2, 18, 2)] + [(18, "300.00"), (20, "300.00")]
    splits = _splits("500", "300.00", *entries)
    assert splits[-2:] == [(450, "5:00.00"), (500, "5:00.00")]


def test_g1_counters_past_the_race_are_dropped() -> None:
    # Neither the last counter nor any other gives a possible unit.
    assert _splits("100", "60.00", (2, "28.00"), (4, "59.00"), (6, "60.00")) == [
        (50, "28.00"),
        (100, "1:00.00"),
    ]


def test_g1_splits_written_twice_are_read_once() -> None:
    entries = [(2, "29.00"), (2, "29.00"), (4, "60.00"), (4, "60.00")]
    assert _splits("100", "60.00", *entries) == [(50, "29.00"), (100, "1:00.00")]


def test_g1_placeholder_finish_still_gives_the_unit() -> None:
    # An unfinished 200 counted in 12.5s: 16 is the finish, though it has no time.
    lines = [
        *_HEAD,
        d1(),
        e1(dist="200"),
        e2(time="0.00", status="D"),
        g1(g1_block("F", 4, "30.00"), g1_block("F", 8, "64.00"), g1_block("F", 16, "0.00")),
    ]
    splits = parse_hy3_lines(lines).meets[0].individual_swims[0].splits
    assert [(s.distance, str(s.time)) for s in splits] == [(50, "30.00"), (100, "1:04.00")]


def test_g1_placeholders_are_not_taken_for_the_finish() -> None:
    # Only the first touch of this long course 200 was recorded. The `0.00` at counter 4
    # is not a finish, though 200 / 4 would be a possible unit.
    lines = [
        *_HEAD,
        d1(),
        e1(dist="200"),
        e2(time="0.00", status="D", course="L"),
        g1(*(g1_block("F", c, "31.00" if c == 2 else "0.00") for c in (2, 4, 6, 8))),
    ]
    splits = parse_hy3_lines(lines).meets[0].individual_swims[0].splits
    assert [(s.distance, str(s.time)) for s in splits] == [(50, "31.00")]


def test_g1_splits_that_stop_before_the_finish() -> None:
    # Team Manager drops the splits past counter 99, so a 1500 counted in 12.5s stops at
    # 1200. The swimmer's pace tells the unit.
    entries = [(c, f"{c * 9}.00") for c in range(4, 100, 4)]
    splits = _splits("1500", "1130.00", *entries, course="L")
    assert [d for d, _ in splits] == list(range(50, 1250, 50))
    # It can leave the finish out of a short race too, or a placeholder in its place.
    assert _splits("50", "36.49", (2, "17.20")) == [(25, "17.20")]
    assert _splits("100", "62.21", (2, "29.95"), course="L") == [(50, "29.95")]
    assert _splits("200", "133.17", (2, "31.10"), (4, "0.00"), course="L") == [(50, "31.10")]


def test_g1_no_usable_split() -> None:
    # Slower than the whole race, so it says nothing about the pace.
    assert _splits("50", "47.87", (2, "9440.00")) == []


def test_g1_skips_a_time_too_big_for_the_field() -> None:
    # A timing system's fault, written as `99999.00`.
    assert _splits("100", "61.64", (2, "99999.00"), (4, "61.64")) == [(100, "1:01.64")]


def test_g1_zero_counter_does_not_break_the_unit() -> None:
    assert _splits("100", "60.00", (0, "60.00")) == [(100, "1:00.00")]


def test_g1_malformed_time_raises_in_strict_mode() -> None:
    lines = [*_HEAD, d1(), e1(), e2(), g1(g1_block("F", 2, "29.00"), "F 4 xx.yy ")]
    with pytest.raises(ParseError, match="malformed split time"):
        parse_hy3_lines(lines, strict=True)


def test_g1_orphan_without_swim() -> None:
    archive = parse_hy3_lines([*_HEAD, d1(), g1(g1_block("F", 2, "29.00"))])
    assert archive.report.warnings_for(record_type="G1", kind=IssueKind.ORPHANED)


def test_g1_continuation_across_records() -> None:
    # A 1000 free's 20 splits spill past the 11-block limit into a second G1.
    blocks1 = [g1_block("F", c, f"{c * 15}.00") for c in range(2, 24, 2)]  # counters 2..22
    blocks2 = [g1_block("F", c, f"{c * 15}.00") for c in range(24, 42, 2)]  # counters 24..40
    lines = [
        *_HEAD,
        d1(),
        e1(dist="1000", stroke="A"),
        e2(time="600.00"),
        g1(*blocks1),
        g1(*blocks2),
    ]
    archive = parse_hy3_lines(lines)
    splits = archive.meets[0].individual_swims[0].splits
    assert len(splits) == 20
    assert splits[0].distance == 50  # counter 2 * 25
    assert splits[-1].distance == 1000  # counter 40 * 25


def test_g1_doubled_counter_scales_to_event_distance() -> None:
    # Half-length granularity: a 200 SCY with counters 4/8/12/16 is still 50/100/150/200.
    blocks = [
        g1_block("F", 2, "0.00"),
        g1_block("F", 4, "27.72"),
        g1_block("F", 6, "0.00"),
        g1_block("F", 8, "59.14"),
        g1_block("F", 10, "0.00"),
        g1_block("F", 12, "92.78"),
        g1_block("F", 14, "0.00"),
        g1_block("F", 16, "127.30"),
    ]
    lines = [*_HEAD, d1(), e1(dist="200", stroke="D"), e2(time="127.30"), g1(*blocks)]
    archive = parse_hy3_lines(lines)
    splits = archive.meets[0].individual_swims[0].splits
    assert [s.distance for s in splits] == [50, 100, 150, 200]


def test_g1_lone_finishing_split_uses_event_distance() -> None:
    # A lone finishing split with doubled counter 8 maps to the 100, not 200.
    lines = [
        *_HEAD,
        d1(),
        e1(dist="100", stroke="E"),
        e2(time="71.31"),
        g1(g1_block("F", 8, "71.31")),
    ]
    archive = parse_hy3_lines(lines)
    splits = archive.meets[0].individual_swims[0].splits
    assert [s.distance for s in splits] == [100]


# -- DQ reason (H1 / H2) -------------------------------------------------------


def test_h1_dq_reason() -> None:
    lines = [*_HEAD, d1(), e1(), e2(status="Q", dqcode="3D"), h1(code="3D", text="One hand touch")]
    archive = parse_hy3_lines(lines)
    assert archive.meets[0].individual_swims[0].dq_reason == "One hand touch"


def test_h1_h2_dq_reason_concatenated() -> None:
    h2 = hy3_rec((1, "H2"), (3, "3D"), (5, "on the turn"))
    lines = [*_HEAD, d1(), e1(), e2(status="Q", dqcode="3D"), h1(text="One hand touch"), h2]
    archive = parse_hy3_lines(lines)
    assert archive.meets[0].individual_swims[0].dq_reason == "One hand touch on the turn"


def test_h1_reason_fills_the_record() -> None:
    reason = ("Shoulders at or past vertical toward the breast " * 3)[:124].strip()
    lines = [*_HEAD, d1(), e1(), e2(status="Q", dqcode="2A"), h1(code="2A", text=reason)]
    assert parse_hy3_lines(lines).meets[0].individual_swims[0].dq_reason == reason


def test_h1_on_relay() -> None:
    lines = [
        *_HEAD,
        f1(letter="A", dist="200", stroke="A"),
        f2(time="105.95", status="Q", dqcode="62"),
        h1(code="62", text="Early takeoff"),
    ]
    archive = parse_hy3_lines(lines)
    relay = archive.meets[0].relays[0]
    assert relay.status is ResultStatus.DQ
    assert relay.dq_code == "62"
    assert relay.dq_reason == "Early takeoff"


def test_h1_without_result_ignored() -> None:
    archive = parse_hy3_lines([*_HEAD, d1(), h1()])
    assert not archive.report.warnings_for(record_type="H1")


# -- Structural: checksum, unknown records, lengths, strict mode ---------------


def test_trailing_checksum_is_ignored() -> None:
    # Not validated: `USAS Club Times Export` files omit it.
    good = e2(time="61.64")
    corrupt = good[:128] + "99"
    archive = parse_hy3_lines([*_HEAD, d1(), e1(), corrupt])
    assert str(archive.meets[0].individual_swims[0].time) == "1:01.64"
    assert not archive.report.warnings_for(field="checksum")


def test_unknown_record_warns() -> None:
    unknown = hy3_rec((1, "Z9"))
    archive = parse_hy3_lines([*_HEAD, unknown, d1(), e1(), e2()])
    assert archive.report.warnings_for(record_type="Z9", kind=IssueKind.UNKNOWN_RECORD)


def test_over_long_line_skipped() -> None:
    archive = parse_hy3_lines([*_HEAD, "B1" + "x" * 200, d1(), e1(), e2()])
    assert archive.report.warnings_for(kind=IssueKind.BAD_LENGTH)


def test_short_line_padded() -> None:
    short = "C1   ABCD"
    archive = parse_hy3_lines([A1, B1_HY3, B2_HY3, short, d1(), e1(), e2()])
    assert archive.meets[0].individual_swims


def test_blank_lines_skipped() -> None:
    archive = parse_hy3_lines([A1, "", B1_HY3, "   ", B2_HY3, C1_HY3, d1(), e1(), e2()])
    assert len(archive.meets) == 1


def test_strict_mode_raises_on_first_warning() -> None:
    with pytest.raises(ParseError):
        parse_hy3_lines([*_HEAD, d1(), e1(event_sex="Z"), e2()], strict=True)


def test_report_counts() -> None:
    archive = parse_hy3_lines(_relay_meet() + [g1(g1_block("F", 4, "105.95"))])
    assert archive.report.files_read == 1
    assert archive.report.meets_parsed == 1
    assert archive.report.swimmers_parsed == 2
    assert archive.report.individual_swims_parsed == 2
    assert archive.report.relays_parsed == 1
    assert archive.report.splits_parsed == 1


def test_records_before_meet_are_noops() -> None:
    # B2/C1/C3/E1/E2/F1/F2/G1/H1 before any B1 must not crash.
    pre = [
        A1,
        B2_HY3,
        C1_HY3,
        hy3_rec((1, "C3"), (93, "x@y.z")),
        e1(),
        e2(),
        f1(),
        f2(),
        g1(g1_block("F", 2, "29.00")),
        h1(),
    ]
    archive = parse_hy3_lines(pre + [B1_HY3, C1_HY3, d1(), e1(), e2()])
    assert len(archive.meets) == 1 and archive.meets[0].individual_swims
