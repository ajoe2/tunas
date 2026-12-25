# Changelog

All notable changes to `tunas` are documented here in Keep a Changelog format, adhering to Semantic Versioning.

## [Unreleased]

## [0.8.1] — 2026-12-25

Fixes from comparing `.hy3` files with the Meet Manager databases they were exported from, and 485 Team Manager results files with their SDIF twins.

### Fixed
- **`read_cl2` rejected Team Manager files**: Team Manager leaves the split type blank, which raised a `ParseError`. The splits are now read as cumulative, with a `RECOVERED` warning. Team Manager also states the wrong distance between them, so their distances are worked out from the finish, as in `read_hy3`. They match the `.hy3` for 99.95% of swims.
- **`read_hy3` rounds in Team Manager files**: `S` is a swim-off there, not a semi-final, and `I` is a semi-final. `I` was read as a final, with a warning.
- **`read_hy3` splits that stop before the finish**: Team Manager can leave the finish out, and drops the end of a long race. The last split was then placed at the race distance. The swimmer's pace now tells where the splits are.
- **`read_hy3` impossible splits**: a split of `99999.00` marks a timing fault. It was read as a time of 1666:39.00, and is now skipped.
- **`read_hy3` backup times**: the first digit of an eight-character time was cut off.

### Documentation
- **`.hy3` format page**: it now covers every column that is filled in 3,259 results files, and most of what was inferred or unknown is confirmed. It also corrects the columns of the backup and watch times, and says that SDIF splits include the finish.

## [0.8.0] — 2026-12-24

Fixes from comparing `.hy3` files with the SDIF exports of the same 1,869 Pacific Swimming meets.

### Added
- **`Session.SEMI_FINALS`** (`read_hy3` only): SDIF has no semi-final round.
- **`MeetResult.scratched_final`** (`read_hy3` only): `True` for a prelim or semi-final whose swimmer or squad qualified, then scratched the next round.
- **Relay events**: 100-yard/meter free and medley relays, and single-stroke relays (e.g. `Event.BREAST_200_RELAY_SCY`) with new `Stroke` members. `read_hy3` used to skip them. `read_cl2` now reads the 100 free and medley relays too, but SDIF has no code for single-stroke ones.
- **Points and takeoff times**: `read_hy3` now fills `MeetResult.points` and `RelaySwim.takeoff_time`. The file repeats an event's points on every round; only the last round swum has them, so they add up correctly.
- **Seeded entries files**: once an event is seeded, each entry has a line with its heat and lane and nothing else. `read_hy3` dropped these entries; they are now `ENTERED` swims with `heat` and `lane` set.

### Changed
- **Breaking — `read_hy3` statuses**: `.hy3` status `R` is a no-show, not a scratch, and `S` is a normal prelim whose swimmer scratched the final, not an exhibition swim.
  - A swim that never happened is now `NS`, or `SCR` if its entry was marked as scratched. It was always `SCR`.
  - A status `S` prelim is now `OK` with `scratched_final=True`. It was `EXHIBITION`.
  - `EXHIBITION` now comes from the file's exhibition flag, which was not read.
  - **Migration**: code that looked for `EXHIBITION` prelims to find scratched finals should use `scratched_final`. Code that counted `SCR` as no-shows should use `NS`.
- **Breaking — `read_hy3` sessions**: round `S` is a semi-final, so it is now `SEMI_FINALS` instead of `SWIM_OFFS`. Swim-offs are now `SWIM_OFFS` instead of `FINALS`, as in `read_cl2`.
- **`Event` order**: the 100 free and medley relays come before the 200s of the same course, and the single-stroke relays come last.

### Fixed
- **`read_cl2` cut off fractions of points**: Hy-Tek writes a tie's `4.5` points as `  4.`, with the `50` in columns 151–152, so it read as `4`. The fraction is now added.
- **`read_cl2` relays with individual stroke codes**: an old Hy-Tek export writes a free relay's stroke as `1` instead of `6`, and a medley's as `5` instead of `7`. The relay got an individual event, so reading a leg's `event` raised `ValueError`. It now gets the relay event.
- **`read_hy3` split distances**: a finish could be placed short of the race distance, or splits could go backwards — in three quarters of long course 1500s, and wherever the pads missed a touch. A swim's splits are now placed together, and the finish tells how far apart they are. They match the distances in the `.cl2` for 99.65% of swims (99.3% before).
- **`read_hy3` dropped results with no course**: some no-shows and disqualifications have a blank course. They now take the meet's course, or the seed's if the event isn't swum in the meet's.
- **`read_hy3` cut off long text**: DQ reasons stopped at 48 characters, sanction numbers at 8, and club emails at 30. The full fields are now read.

## [0.7.0] — 2026-11-15

### Added
- **Entries / psych-sheet files**: both readers now parse entries files — the seeded entries a psych sheet is printed from — instead of silently dropping them. An entry is returned as an `IndividualSwim` (or `Relay`) with the new **`ResultStatus.ENTERED`**, `session=None`, `time=None`, and `date=None`, carrying its `seed_time`/`seed_course`, `event_number`, event age range, swimmer, and club. `read_hy3` reads an `E1`/`F1` that no `E2`/`F2` follows as an entry (Meet Manager "Merge Meet Entries" and Team Manager "Meet Entries" exports, with relay legs from the `F3`s that follow an `F1`); `read_cl2` reads a `D0`/`E0` with no time in any session as an entry (TeamUnify `.sd3` and Team Manager `.cl2` entries files, including those inside TouchPad meet archives). Relay swimmers an SDIF entries file lists without a leg (`F0` leg orders all `0`) are kept as `alternates` with order `NOT_SWUM`. An entry's event is swum in the meet's course unless the event doesn't exist in that course (a 500 or 1650 free), in which case the seed's course is used. See the new "Entries files" section of the parsing guide and the psych-sheet cookbook recipe.
- **`Hy3FileType` codes**: `MERGED_ENTRIES` (`01`, "Merge Meet Entries"), `MEET_ENTRIES` (`02`, "Meet Entries"), and `EXPORTED_RESULTS` (`09`, Team Manager "Exported Results"), which previously warned as unknown codes.

### Changed
- **Breaking — `MeetResult.session` is now `Session | None`** (and so is `RelaySwim.session`): it is `None` for an entry, which has not been swum in any session. Results keep their session as before.
  - **Migration**: code that reads `swim.session.value` / `.name` on every swim should allow for `None` (e.g. `swim.session.value if swim.session else "-"`), or skip entries with `swim.status is ResultStatus.ENTERED`. Results files only produce entries for events that haven't been swum.

### Fixed
- **`read_cl2` dropped swims of a swimmer with no USS#**: a `D0` with neither `id_short` nor a following `D3` `id_long` was skipped entirely, so a real result vanished from the meet (and its event's places showed a gap). The swim is now kept under a `Swimmer` whose `id_short` and `id_long` are both `None`, with a `RECOVERED` warning; consecutive ID-less records with the same name, sex, birthday and club share one swimmer. Code that keys swimmers on their ID should allow for `None`.
- **`read_hy3` dropped women's swims from Team Manager files**: Team Manager "Exported Results" (`A1` type `09`) and entries exports write event sex `F`, which was rejected as an unknown code, so every women's/girls' swim was skipped (e.g. 28 of 63 swims in one file). `F` now reads as `Sex.FEMALE`.
- **`read_hy3` round `T`**: Team Manager "Exported Results" mark a single timed swim with round `T`, which warned as an unknown round; it now reads as `Session.FINALS` without a warning.
- **`read_hy3` warned on coach records**: the `C4`/`C5` (Team Manager) and `C6`/`C7` (Meet Manager entries) coach/contact records are now recognized and skipped like `C2`/`C8`, instead of producing an "unmodeled record type" warning per record.
- **`read_hy3` NT seed course**: a `0.00` ("no time") seed reported a `seed_course` (and `converted_seed_course`) because the `.hy3` record still carries a course letter; both are now `None`, matching `read_cl2`'s `NT` seeds.
- **`read_cl2` "missing date" on roster rows**: a `D0`/`E0` with no time in any session (an entry, or a "Meet Registrations" roster row) no longer warns about its blank swim date; results still do.
- **Crash on an outcome code in a split**: a `G0` (or `.hy3` `G1`) split slot holding an outcome code instead of a time — some exporters write `DQ` there after a disqualification — raised an internal `AssertionError` that aborted the file even in lenient mode. The split is now kept with `time=None` and a `RECOVERED` warning, like any malformed split time.
- **Relay leg splits showed the relay's running time**: when a relay had no split at a leg's starting exchange (a missed touch), `RelaySwim.splits` could not re-base the leg and returned the relay's cumulative marks instead, still labelled `CUMULATIVE` at leg-relative distances, so a 50-yard leg could read `2:36.23`. Those splits now have `time=None`. A corrupt mark earlier than the leg's start also no longer raises from the property.
- **UTF-8 byte-order mark on files read from disk**: decoded as CP-1252 (the default), a UTF-8 BOM arrives as `ï»¿`, which the BOM stripping missed. The first record then overflowed the record width and was dropped, losing the `A0`/`A1` file header, and `strict=True` failed the file. It is now stripped like a decoded BOM.
- **`read_hy3` club code with an unknown LSC**: a `C1` whose LSC field held a code `LSC` doesn't know (e.g. `US`) kept the bare team code, while `read_cl2` keeps whatever prefix its SDIF code carries, so the same club differed between a meet's `.cl2` and `.hy3`. The team code is now prefixed with the LSC field as written.

## [0.6.1] — 2026-05-30

### Fixed
- **`read_hy3` member ID stored in the wrong field**: the 14-character `.hy3` `D1` member ID (cols 70–83) was written to `Swimmer.id_short`, leaving `id_long` unset — the opposite of `read_cl2`, whose `id_short`/`id_long` hold the 12- and 14-char forms. The 14-char ID now populates `id_long`, and `id_short` is derived as its 12-char prefix, so the same swimmer carries matching IDs across a meet's `.cl2` and `.hy3` exports. (Rare legacy DOB-based IDs whose stored 12-char form differs from the 14-char prefix cannot be recovered from the `.hy3` alone.)
- **`read_hy3` never set `IndividualSwim.attach_status`**: every Hy-Tek individual swim defaulted to `ATTACHED`, even for athletes under the `UN`/`Unattached` team. The status is now derived from the team (matching `read_cl2`), so unattached swims are marked `UNATTACHED`.
- **`read_hy3` read the wrong column for `swimmer_age_class`**: it took the numeric Age field (cols 98–99), yielding `'0'` where `read_cl2` reports the grade/class (`JR`, `SO`, …). It now prefers a real (non-zero) age and otherwise falls back to the `D1` Grade/Class field (cols 100–101), matching the single "age or class" field `read_cl2` reads from the SDIF `D0`.
- **`read_cl2` relay split distances shifted short on missing splits**: relay `G0` cumulative distances were derived from a running count of recorded splits, so a blank interior split — or a final leg with a `G0` but no `F0` record of its own (`NO SWIMMER NAME`) — shifted every later mark down one increment (e.g. a 4×50's final mark labeled `150` instead of `200`). The distance is now derived from a running leg index (seeded from each `F0` leg number, advanced once per `G0` record), so missing interior splits and unnamed final legs no longer displace the remaining marks.

## [0.6.0] — 2026-05-29

### Changed
- **Breaking — `read_hy3` club `team_code` now carries the LSC prefix**: a Hy-Tek club's `team_code` is now the LSC-prefixed code (e.g. `PCSCSC` instead of `SCSC`), matching `read_cl2`, which already stores the prefixed code from the SDIF `C1` record. The bare code is kept only when the file carries no LSC. This aligns club (and relay) identity across the two readers — previously the prefix difference made the same club look different between a meet's `.cl2` and `.hy3` exports.

### Fixed
- **`.hy3` `D1` with a blank athlete name no longer aborts the file**: a missing first (or last) name on a `D1` athlete record was treated as a fatal structural violation, so a single malformed record made the entire meet unparseable even in lenient mode. The record is now skipped with a `SKIPPED` warning (and its following entries/results orphan-skip cleanly); strict mode still raises.

## [0.5.0] — 2026-05-29

### Changed
- **Relay leg splits (`RelaySwim.splits`) are now derived, not stored**: relay splits live on the relay row (`Relay.splits`) as whole-relay cumulative marks, and a leg's `splits` is computed on demand from that row — the marks swum during the leg, re-based to the leg start so the leg reads like a flat-start swim (distances from 0, cumulative time from the leg's takeoff). It remains a `list[Split]` (empty when there is nothing to derive — the relay has no splits, or the slot is an alternate), preserving the uniform `Swim.splits` type. The property is read-only.

### Fixed
- **`.cl2` relay splits misplaced on legs at a bogus distance, and some dropped entirely**: SDIF `G0` relay splits are whole-relay cumulative times (e.g. a 200 medley relay's 50/100/150/200 marks), but the reader attached each to an individual leg and, because every leg's `G0` restarts at slot 0, stamped *every* split with `distance=50` — so leg 2's cumulative time read as a 50-yard split. Relays whose `G0`s followed the `E0` directly with no `F0` leg records had their splits orphaned and dropped. Relay splits now attach to the relay row (`Relay.splits`, matching the `.hy3` reader and the documented "whole-relay cumulative splits" contract) with distances climbing 50/100/150/200/… across the relay's `G0` records, and the no-`F0` case is rescued rather than dropped. Per-leg segments are exposed through the derived `RelaySwim.splits` described above.
- **`.hy3` split distances on half-length-counter files**: some timing systems index `G1` split counters by half-length (e.g. a 200 SCY at counters `4/8/12/16` instead of `2/4/6/8`), which a blind `counter × 25` mapped to impossible 100/200/300/400-yard splits. The per-counter distance is now resolved by anchoring the furthest counter in the swim to the event distance (halving the pool-length unit until it fits), so these resolve to the correct 50/100/150/200 and a lone finishing split lands on the event distance. The mapping is also course-aware now (50 m per length for LCM rather than a hardcoded 25).
- **Compound first names truncated in `.cl2` (and any SDIF `Last, First MI` field)**: a whole-word second given-name token (e.g. `Zhou, Melissa Hanlin`, `Lam, Lok Yiu`) was treated as a middle *initial*, yielding `first="Melissa"`, `middle="H"`. A trailing token is now taken as a middle initial only when it is genuinely initial-like (a single letter, optionally dotted); otherwise it stays part of `first_name` (`first="Melissa Hanlin"`, no middle initial). Real trailing initials (`Smith, John Q`) are unchanged.

## [0.4.0] — 2026-05-28

### Changed
- **Breaking — removed the `max_workers` parameter** from `read_cl2` and `read_hy3`. Parsing is now always single-threaded. The work is CPU-bound pure Python, so the thread pool serialized under the GIL and, even on a free-threaded build (3.13t+), plateaued at a sublinear ~2.4× before regressing as workers contended on atomic refcounts over shared immutables and on cyclic-GC coordination — complexity that bought no reliable speed-up. The readers remain lazy and yield one `MeetArchive` per file in source order, keeping peak memory flat regardless of corpus size.
  - **Migration**: drop the `max_workers` argument (the default `1` was already the only value worth using). To parse across multiple cores, shard the file list over separate processes and fold the per-file reports with `ParseReport.merge`.

### Internal
- Simplified the `parser.py` driver to a plain sequential generator, removing the `ThreadPoolExecutor` and the bounded order-preserving `_imap_ordered` look-ahead.

## [0.3.1] — 2026-05-27

### Fixed
- **Model `repr()`/`str()` no longer blow up**: the aggregates form a cyclic graph (`Meet` ↔ `Club` ↔ `Swimmer` ↔ result, plus `RelaySwim.relay`), so the dataclass-generated `__repr__` walked the back-references and expanded combinatorially — a populated meet rendered into megabytes and effectively hung (and could hit `RecursionError`). `Meet`, `Club`, `Swimmer`, `MeetResult`, `IndividualSwim`, `Relay`, and `RelaySwim` now define a concise `__repr__`/`__str__` that summarises collections by count and names related objects by a short label (a club's `team_code`, a swimmer's `full_name`) instead of recursing, so each renders as a single short line.

## [0.3.0] — 2026-05-26

### Changed
- **Breaking — streaming reader API**: `read_cl2` and `read_hy3` now return a **lazy `Iterator[MeetArchive]`** — one archive per source file — instead of `tuple[list[Meet], ParseReport]`. Files are parsed as the iterator is consumed, so a large corpus is processed one file at a time without holding every meet in memory at once, and each file's diagnostics stay attached to that file rather than being merged into one report. `max_workers` now dispatches files across a thread pool behind a bounded, order-preserving look-ahead window (archives are still yielded in source order); on a free-threaded interpreter the per-file work parses in genuine parallel.
  - **Migration**: to recover the old behaviour, flatten the iterator — `meets = [m for arc in read_cl2(src) for m in arc.meets]` — and, if a single combined report is needed, fold the per-file reports with `ParseReport.merge`. For a single file/stream, `(archive,) = read_cl2(src)` or `archive = next(iter(read_cl2(src)))` yields the one archive.

### Added
- **`MeetArchive`**: the per-file parse result yielded by both readers, wrapping `source` (path or `"<stream>"`), `meets` (a file may hold more than one), and a per-file `report`. Exported from the top-level package.
- **`.hy3` event metadata**: `read_hy3` now populates `event_min_age`, `event_max_age`, and `event_number` on individual (`E1`/`E2`) and relay (`F1`/`F2`) results, decoded from the newly-confirmed `E1`/`F1` columns (age range 23–28, event number 39–42). Open-ended age bounds use the SDIF `None` convention (the `0`/`109` file sentinels map to `None`).

### Fixed
- **`.hy3` format reference**: Corrected the `E1`/`F1` field map — cols 23–28 are the event age range (min 23–25, max 26–28), and the event number is at cols 39–42, not 25–28 as previously documented.
- **SDIF club back-reference**: when a swimmer appears unattached and then attached to a real team under the same USS# within one file, merging now registers the swimmer on `club.swimmers` (not just `swimmer.club`), so the two sides of the graph stay consistent.
- **`.hy3` unresolvable-event diagnostic**: the skip warning for an `E2`/`F2` result now reports the parsed entry stroke instead of mis-reading the result record's heat column (the stroke lives on the `E1`/`F1` entry, not the result).

### Internal
- Reworked the `parser.py` driver into a lazy archive iterator: eager argument validation, a per-file engine, and a bounded order-preserving `_imap_ordered` look-ahead over the thread pool (at most `2 * max_workers` files in flight) in place of the old map-and-merge parallel path.
- Refactored the shared parse engine for readability with **no change** to per-file parse output: hoisted the duplicated event-resolution and split-appending logic out of `_parser/cl2.py` and `_parser/hy3.py` into `_BaseEngine` (`_resolve_event`, `_append_split`), and unified the generic code-enum helpers on Python 3.12 type-parameter syntax.

## [0.2.0] — 2026-05-25

### Added
- **`read_hy3`**: A reader for Hy-Tek `.hy3` result files, mirroring `read_cl2`'s signature and producing the same `Meet` object graph. Parses confirmed fields from `A1` through `H2` records.
- **`.hy3`-only model fields**: Added fields for data carried only by `.hy3` files (defaulting to `None`/empty for `read_cl2`): `SourceFile` (`hy3_file_type`, `created_time`, `licensee`), `Meet` (`venue`, `age_up_date`, `sanction_number`), `Club` (`email`), `MeetResult` (`dq_code`, `dq_reason`, `converted_seed_time`, `converted_seed_course`, `backup_times`), and `Relay.splits` (whole-relay cumulative splits). Added `Hy3FileType` enum and `ResultStatus.EXHIBITION`.

### Changed
- **Parser refactoring**: Shared a common parsing core (`_BaseEngine` in `_parser/engine.py`) between SDIF (`_parser/cl2.py`) and Hy-Tek (`_parser/hy3.py`) formats, with no change to `read_cl2` output.

### Documentation
- **`.hy3` parsing**: Updated guides, API references, and format documentation to cover `read_hy3` and `.hy3` support.
- **Expanded `.hy3` format reference:** Reverse-engineered the `.hy3` format using meet results from Pacific Swimming (2013–2026, ~1,680 meets) and Michigan Swimming (425 meets) matched against `.cl2` siblings. Decoded the line checksum, athlete numbering, springboard diving strokes, watch-time columns, exhibition statuses, and relay structures.
- **Complete `.cl2` / SDIF v3 reference:** Rewrote the `.cl2` guide into a comprehensive field-level reference covering all record types (`A0`–`Z0`, registration `D1`/`D2`, time-standards `J0`–`J2`), column ranges, and code tables. Documented empirically-verified deviations of real-world Hy-Tek/TeamUnify output (measured over 2,190 files).
- **Guide & API Reference Updates:** Expanded the data model guide with PII value types, `Time` accessors, and event helpers. Added cookbook recipes for split arithmetic, concurrent parsing, and standards lookups. Added a parser-internals breakdown to the architecture page and a public symbol index.
- **Docs Styling & Organization:** Set a neutral black dark mode theme and renamed the "Data" navigation section to "File Format".
- **README Polish:** Simplified the dependency note and improved core concept definitions.

## [0.1.1] — 2026-05-24

### Added
- **Parallel parsing:** `read_cl2` gains a `max_workers` parameter (default `1`); `max_workers > 1` parses multiple files concurrently (one file per thread) and merges the per-file results back in source order, producing output identical to the sequential default.

### Documentation
- **Hosted docs site:** Published a MkDocs Material site at <https://ajoe2.github.io/tunas/>, deployed automatically on release.
- **Guide:** Getting started, parsing & error handling, the data model, a recipe cookbook, and the SDIF/`.cl2` file-format reference.
- **Complete API reference:** Generated from source docstrings and type hints, so it always matches the installed version; docstrings now cover every public class, function, property, and enum.

### Internal
- Refactored the parse engine and supporting modules for readability with **no change** to the public API or parse output: unified the duplicated per-session result parsing, replaced magic column offsets with named `SessionColumns` layouts, centralized record-orphan handling, and named the remaining magic constants (split layout, Z0 count checks, affiliation flags).

## [0.1.0] — 2026-05-24

Initial release of the `tunas` library, providing a parser and domain model for USA Swimming `.cl2` (Hy-Tek SDIF v3) files.

### Added
- **Unified Entry Point:** `read_cl2(source, *, strict=False, encoding="cp1252", errors="replace") -> tuple[list[Meet], ParseReport]` accepts paths, directories, lists, or file-like objects.
- **Spec Coverage:** Parses every meet-results record type (`A0`–`G0`, `Z0`); qualifying-time records (`J0`–`J2`) surface as warnings.
- **Domain Model:** Dataclass graph covering `Meet`, `Club`, `Swimmer`, and the swim/result hierarchy (`Swim` → `IndividualSwim`, `RelaySwim`; `MeetResult` → `IndividualSwim`, `Relay`), as well as `Split`, `SwimmerContact`, `SwimmerRegistration`, `MeetHost`, `SourceFile`, `Time`, and `Event`. Swimmers expose a unified `swims` list.
- **Pure and Faithful Parsing:** Meets are self-contained. Swimmers are unified within a meet by member ID (`id_short`, falling back to `id_long`).
- **Zero Data Loss:** All entered swims are kept, including non-time outcomes (scratches, DQs, no-shows tracked via `ResultStatus`). Missing optional fields are set to `None`. Raw line contents are preserved on validation failures.
- **Structured Error Model:** Structural (M1) violations raise `ParseError`. Data quality (M2) violations emit warnings or raise in `strict` mode. `ParseReport` provides query helpers (`by_severity`, `warnings_for`) and aggregates counts.
- **Time Standards:** Offline lookup helpers (`qualifies_for`, `standard_time`, `all_qualified`) using bundled 2025–2028 motivational standards.
- **Type-hinted:** Fully type-hinted and marked `py.typed`.

