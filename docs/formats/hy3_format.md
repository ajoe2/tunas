# The Hy-Tek `.hy3` file format

`.hy3` is Hy-Tek's proprietary results and entries format, the counterpart to the open [`.cl2` / SDIF v3](cl2_format.md) interchange format. Hy-Tek publishes no specification for it, so this page is reverse engineered.

!!! note "Reference Documentation"
    This page is the field-level reference behind [`read_hy3`](../guide/parsing.md#read_hy3), which parses the main fields documented here into the same [`Meet`](../guide/models.md) object graph as `read_cl2`. Some fields are not read: see [What `read_hy3` leaves out](#what-read_hy3-leaves-out).

### Specification Context
The details in this document come from comparing `.hy3` files with other records of the same meets:

- **Pacific Swimming:** 1,879 [public results files](https://www.pacswim.org/swim-meet-results) (2013–2026, about 9 million records), 1,869 of them paired with the SDIF `.cl2` export of the same meet. 3,291,438 individual results were matched between the two formats (see [Validation](#11-validation-and-compatibility)).
- **Michigan Swimming:** 1,381 [public results files](https://www.miswim.org/page/events/archived-results) (2008–2016 and 2022–2026), all with their SDIF twin: 896 from Meet Manager and 485 from Team Manager.
- **Meet Manager databases:** many Michigan hosts also posted the meet's database. 757 of them (Meet Manager 2.0 to 8.0) were read, and 703 results files checked against the database of the same meet. This settles fields that SDIF doesn't have.
- **Entries exports and Team Manager files:** a 2026 survey of all 59 USA Swimming LSC websites (calendars back to their first events, plus the Wayback Machine) found real entries files at 8 LSCs — Meet Manager merged entries (2008–2026), Team Manager team entries with matching SDIF files (2002–2019), and TeamUnify `.sd3` entries, many inside TouchPad meet archives — plus Team Manager "Exported Results" files (2003–2017). Entries `.hy3` were cross-checked field by field against their SDIF counterparts (see [Entries Files](#entries-files)).
- **Hy-Tek's own material:** the user guides for [Meet Manager 8](https://hytek.active.com/user_guides_html/swmm8/) and [Team Manager 8](https://hytek.active.com/User_Guides_HTML/SwTM8/HTML/index.html), which describe the options behind many of the codes, and the release notes ([Meet Manager 5](https://hytek.active.com/swim/mm/mm5releasenotes/index.html) and [8](https://hytek.active.com/swim/mm/MM8ReleaseNotes/currentupdates.htm)).
- **Other people's code:** code lists in [swimming-tech-toolkit](https://github.com/themattharris/swimming-tech-toolkit) and [swimlib](https://github.com/dmanusrex/swimlib), and the Team Manager roster layouts in [wp-swimteam](https://github.com/wp-plugins/wp-swimteam).
- **Meet sheets:** the two fee fields were checked against published meet sheets.

Each field carries a confidence level: **C** (confirmed by at least one of the sources above) or **I** (inferred: it fits the data, but nothing independent confirms it). [Known Gaps](#9-known-gaps-and-unresolved-fields) lists what is still unexplained.

---

## 1. Relationship to SDIF / `.cl2`

The `.hy3` format is distinct from USA Swimming's open SDIF (`.cl2`/`.sd3`) format:

| Feature | SDIF (`.cl2`) | Hy-Tek (`.hy3`) |
|---|---|---|
| Record Length | 160 characters | 130 characters (128 data + 2 checksum) |
| Line Checksum | None in the standard; Hy-Tek adds [2 digits](cl2_format.md#7-how-real-cl2-files-deviate-from-the-spec) | 2 trailing digits |
| Encoding | CP-1252 / ASCII | CP-1252 / ASCII |
| File Terminator | `Z0` record | None |

### Semantic Record Mapping

| `.hy3` Code | SDIF Code | Meaning |
|---|---|---|
| `A1` | `A0` | File / software description |
| `B1` | `B1` | Meet |
| `B2` | `B2` (part) | Meet settings |
| `C1` | `C1` | Team / club |
| `C2` | `C2` (part) | Team mailing address |
| `C3` | `C2` (part) | Team contact |
| `D1` | `D0`+`D3` (athlete part) | Athlete identity |
| `E1` | `D0` (entry part) | Individual event entry / seed |
| `E2` | `D0` (result part) | Individual event result |
| `F1` | `E0` (entry part) | Relay entry / seed |
| `F2` | `E0` (result part) | Relay result |
| `F3` | `F0` (×N) | Relay athletes (legs) |
| `G1` | `G0` | Splits |
| `H1`/`H2` | DQ code on result | Disqualification reason text |

Unlike SDIF—which packs athlete identity, entry, and result data into a single `D0` record—`.hy3` splits this information across three separate records: `D1` (athlete), `E1` (entry), and `E2` (result).

---

## 2. Physical Layout

- **Record Structure:** Fixed-width records, one per line, exactly 130 characters including data and checksum.
- **Line Terminator:** CRLF (`\r\n`).
- **Record Type (Columns 1–2):** 2-character code (e.g., `A1`, `B1`).
- **Data Fields (Columns 3–128):** Fixed-position, space-padded fields.
- **Line Checksum (Columns 129–130):** Two-digit checksum.
- **Encoding:** CP-1252 (single-byte). Keep raw bytes to preserve alignment when parsing accented characters.

All column ranges are 1-based and inclusive.

### Record Inventory

| Code | Record Type | Description |
|---|---|---|
| `A1` | File Description | Standard header (1 per file) |
| `B1` | Meet | Meet details (1 per file) |
| `B2` | Meet Settings | Heading text, meet type, course, fees, sanction (1 per file) |
| `C1` | Team | Club/team registration |
| `C2` | Team Address | Club mailing address (optional) |
| `C3` | Team Contact | Club phones and email (optional) |
| `C4`/`C5` | More Coaches | Names of further coaches; Team Manager exports |
| `C6`/`C7` | Coach | One coach's contact details (`C6`) and certifications (`C7`); entries exports |
| `C8` | Alternate Team Name | For the few teams that have one |
| `D1` | Athlete | Swimmer registration details |
| `D2`–`D9`, `DA`–`DF` | Athlete Details | Home address, contacts, medical notes; Team Manager rosters |
| `E1` | Individual Entry / Seed | Entry times and event metadata |
| `E2` | Individual Result | Swum times, placing, and status |
| `F1` | Relay Entry / Seed | Relay entry times and event metadata |
| `F2` | Relay Result | Relay times, placing, and status |
| `F3` | Relay Athletes | Relay swimmer lookup (legs 1–4 and alternates) |
| `G1` | Splits | Cumulative split times |
| `H1` | DQ Reason (Primary) | Primary disqualification text |
| `H2` | DQ Reason (Secondary) | Relays only: the stroke rule broken |
| `B3`, `E3` | Rare | Seen once each; see [Known Gaps](#9-known-gaps-and-unresolved-fields) |

### File Variants

The `A1` file-type code (cols 3–4) indicates the file's primary purpose:

- `07`: Meet results (Standard) — `Results From MM to TM`
- `04`: Merged meet results — `Merge Meet Results`
- `09`: Team Manager results export — `Exported Results` (written by Win-TM). It has its own [round letters](#round-codes-e2f2-column-3), writes event sex `F`, and leaves the heat, lane, and swim date blank
- `01`: Meet Manager entries export — `Merge Meet Entries` (whole-meet entries; see [Entries Files](#entries-files))
- `02`: Team Manager entries export — `Meet Entries` (one team's entries, paired with an SDIF `.cl2` coded `20`); a variant described `SM Meet Entries` (software field `SM 3.154.0.19`) has also been seen
- `03`: Team Manager roster — `Rosters Only` (teams and athletes, no events). Meet Manager's export of athletes and teams has the same type
- `08`: Meet Manager advancers — qualifiers exported as entries for the next meet (from other people's code; none seen)
- `17`: USAS Club Times Export (Does not contain meet results; does not use the standard results checksum)

A code `11` file with a blank description (Win-TM 2.1, meet name "Best Times for Proof", with an undocumented `E3` record after each `E1`) has also been observed once; it is not modeled.

Other software writes the format too. One SwimTopia export uses type `07` and Hy-Tek's vendor text, with `SwimTopia` in the software field.

Type `09` changes what the round letters mean; otherwise the code is informational. Whether an `E1`/`F1` is a result or an entry depends on the record that follows it (see [Entries Files](#entries-files)).

---

## 3. Line Checksum (Columns 129–130)

Each record contains a 2-digit checksum computed over the raw bytes of the first 128 columns.

```python
def hy3_checksum(data: bytes) -> str:
    """Computes the 2-digit checksum for a 128-byte record (CP-1252 encoded)."""
    assert len(data) == 128
    sum_odd = sum(data[i] for i in range(0, 128, 2))   # 1-based odd positions
    sum_even = sum(data[i] for i in range(1, 128, 2))  # 1-based even positions
    result = (2 * sum_even + sum_odd) // 21 + 205
    tens, units = (result // 10) % 10, result % 10
    return f"{units}{tens}"   # Emitted in reverse order (units digit first)
```

### Calculation Steps

1. Sum the byte values at 1-based **odd** positions (cols 1, 3, 5, ..., 127).
2. Sum the byte values at 1-based **even** positions (cols 2, 4, 6, ..., 128).
3. Compute `result = (2 * sum_even + sum_odd) // 21 + 205` using integer division.
4. Extract the last two digits of `result` and reverse their order: the units digit is placed in column 129, and the tens digit in column 130.

Every record in the Pacific and Michigan archives passes, apart from the type `17` file and three `A1` lines in files whose other records all pass.

!!! warning
    Meet Manager computes the checksum over the file's raw single-byte (CP-1252) representation. To avoid validation mismatches on records containing accented characters or non-ASCII symbols, the checksum must be calculated on raw bytes rather than decoded Unicode string characters.

!!! note
    `USAS Club Times Export` files (type `17`) do not use this checksum algorithm.

---

## 4. File and Record Hierarchy

```
A1                              File description (1 per file)
B1                              Meet (1 per file)
B2                              Meet settings (1 per file)
(repeated per team:)
  C1                            Team
  C2                            Team address (optional)
  C3                            Team contact (optional)
  (repeated per athlete:)
    D1                          Athlete
    (repeated per individual swim:)
      E1                        Entry / seed
      E2                        Result
      G1                        Splits (0+ lines; long races span several lines)
      H1                        Reason text (DQ, declared false start, did not finish)
  (repeated per relay, after the team's athletes:)
    F1                          Relay entry / seed
    F2                          Relay result
    G1                          Splits
    F3                          Relay athletes (legs)
    H1 [H2]                     Reason text
```

- **Rounds:** An athlete who swims an event in more than one round has an `E1`/`E2` pair per round.
- **Linkage:** `E*` and `F3` records associate with their corresponding `D1` athlete using a 5-digit athlete number (cols 4–8) and appear sequentially after the athlete's `D1` record. The number is unique within a file.
- **Reason text:** `H1`/`H2` records follow the result they explain. The code in `H1` always matches the code in `E2`/`F2` cols 14–15. A few coded results have no `H1`.
- **Termination:** The file has no terminator record and ends immediately after the last result-related record.

### Entries Files

Entries exports (`A1` type `01` or `02`) use the same hierarchy with the results removed. Seeds of `0.00` mark no-time (NT) entries.

- **Before seeding:** each athlete's `E1` records follow one another with no `E2`, `G1`, or `H1`, and each relay's `F1` is followed directly by its `F3` athlete records (legs already assigned; round letter `F` or blank) or by the next `F1`.
- **After seeding:** an `E1`/`F1` with a lane is followed by an `E2`/`F2` that holds only the round, heat, and lane. Every other column is blank, including the time and course. 5 of 12 sample files are like this.

So an `E2`/`F2` whose time field (cols 4–11) is entirely blank is a lane assignment, not a result. Results always have a time there, `0.00` if none was recorded.

Entries exports can also carry `C6`/`C7` coach records after the team's `C3`. Meet Manager uses event sex `X` for mixed events; Team Manager uses `F` for women's events.

`read_hy3` buffers each `E1`/`F1`. When the next record is not its result, or is only a lane assignment, it emits an entry (`ResultStatus.ENTERED`), with the heat and lane if there are any. With no result to give the event's course, the meet course (`B2` col 99) is used — unless the event isn't swum in that course, in which case the course of the converted seed (col 51), then the as-entered seed (col 60), is used.

Meet Manager sometimes writes an entries export with only its `A1`, `B1`, and `B2` records (no teams or entries at all), apparently as a meet template.

---

## 5. Individual / Common Records

The people and contact details in the examples are made up.

### 5.1 `A1` — File Description

Example:
```
A107Results From MM to TM    Hy-Tek, Ltd    MM5 6.0De     12202016  6:52 AMFAST - CA
```

| Cols | Field | Conf | Description / Notes |
|---|---|---|---|
| 1–2 | Record Code | C | Constant `A1` |
| 3–4 | File/Result Type | C | See [File Variants](#file-variants) |
| 5–29 | Description | C | Matches the type: `Results From MM to TM`, `Merge Meet Results`, etc. |
| 30–44 | Software Vendor | C | `Hy-Tek, Ltd` (`US Swimming` on type `17`) |
| 45–58 | Software Name/Version | C | E.g., `MM5 8.0Fg` (Meet Manager 5, version and build) or `Win-TM 8.0De` (Team Manager) |
| 59–66 | Creation Date | C | `MMDDYYYY` format |
| 68–75 | Creation Time | C | `H:MM` format plus `AM`/`PM` (colon at col 70) |
| 76–128 | Licensee / Registered To | C | Organization or LSC name |

### 5.2 `B1` — Meet

Example:
```
B12016 CA December CA NV Speedo Sectionals     East Los Angeles College                     121620161219201612162016   0
```

| Cols | Field | Conf | Description / Notes |
|---|---|---|---|
| 1–2 | Record Code | C | Constant `B1` |
| 3–47 | Meet Name | C | Name of the meet (45 characters) |
| 48–92 | Facility / Location | C | Location of the meet (45 characters) |
| 93–100 | Start Date | C | `MMDDYYYY` format |
| 101–108 | End Date | C | `MMDDYYYY` format |
| 109–116 | Age-Up Date | C | `MMDDYYYY` format. Athletes compete at their age on this date (true of 99.8% of athletes with a birth date) |
| 117–120 | Altitude | C | Altitude in feet, right-justified |

### 5.3 `B2` — Meet Settings

Example:
```
B22016 CA December CA NV Speedo Sectionals     Hosted by: SCS & FAST                        010102Y1 10.00  S16-321
```

| Cols | Field | Conf | Description / Notes |
|---|---|---|---|
| 1–2 | Record Code | C | Constant `B2` |
| 3–47 | Report Heading 1 | C | Free text for printed reports; usually blank, sometimes the meet name |
| 48–92 | Report Heading 2 | C | Second heading line; usually blank, often the host |
| 93–94 | ID Format | C | Which registration IDs the meet uses: `01` = USA Swimming, `02` = New Zealand, `03` = South Africa, `04` = Australia, `05` = British Swimming, `06` = Other, `07` = BCSSA (British Columbia's summer league), `08` = US Masters. Some hosts pick the wrong one |
| 95–96 | Meet Type | C | How divisions work: `01` = Standard, `02` = Division by Event, `03` = Division by Team, `04` = Division by Entry, `05` = Flighted, `06` = By Time Standard |
| 97–98 | Meet Class | C | `01` = Age Group, `02` = Senior/Open, `03` = High School, `04` = College, `05` = YMCA, `06` = Masters, `07` = Para Swimming ("Disability" in older versions). Team Manager writes a meet type that its user defines, such as `YM` |
| 99 | Meet Course | C | Primary meet course: `Y` (SCY), `L` (LCM), `S` (SCM) |
| 100 | Meet Style | C | `1` = Standard, `2` = Team Dual, `3` = 3+ Team Double Dual |
| 101–106 | Athlete Surcharge | C | Fee per athlete (`NN.NN`), on top of the per-event fee in `E1`. Many hosts leave it at `0.00` |
| 107–108 | Course Rule | C | Team Manager only: which best times can be entered. `Y`, `S`, `L` = from any course, converted to that one; `YO`, `SO`, `LO` = only from that course; `YS`, `YL`, `SL`, `LS` = unconverted, tried against each course's cut in that order |
| 109–125 | Sanction Number | C | Up to 17 characters, e.g., `S16-321`, `25-075`, `PC-22-107` |

### 5.4 `C1` — Team

Example:
```
C1EXSC Example Swim Club             Example SC      CAPat Sample                                                     0  0
```

| Cols | Field | Conf | Description / Notes |
|---|---|---|---|
| 1–2 | Record Code | C | Constant `C1` |
| 3–7 | Team Abbreviation | C | 5-character team code (e.g., `EXSC`) |
| 8–37 | Team Name | C | Full team name (30 characters) |
| 38–53 | Short Team Name | C | 16-character abbreviated name |
| 54–55 | LSC Code | C | 2-letter Local Swim Committee code (e.g., `PC`, `CA`) |
| 56–85 | Head Coach | C | Name (30 characters); filled in for about one team in seven |
| 86–115 | Assistant Coach | C | Name (30 characters); usually repeats the head coach |
| 116 | Team Status | C | `x` = exhibition team (rare) |
| 118–119 | Team Division | C | The team's division number, `0` if none |
| 120–122 | Region | C | The team's region number, `0` if none. Team Manager writes the team type here instead, right-justified: `AGE`, `HS`, `COL`, `MAS`, `REC`, `OTH` |

`read_hy3` stores `Club.team_code` with the LSC prefix prepended (e.g. `CAEXSC`), matching `read_cl2` whose SDIF `C1` already carries the prefixed code. The bare abbreviation is kept only when the LSC field is blank.

### 5.5 `C2` — Team Address

Example:
```
C2EXSC                          100 Main Street               Monrovia                      CA91016     USA
```

| Cols | Field | Conf | Description / Notes |
|---|---|---|---|
| 1–2 | Record Code | C | Constant `C2` |
| 3–32 | Address Line 1 | C | Address line 1 or attention name |
| 33–62 | Address Line 2 | C | Street address |
| 63–92 | City | C | Team city |
| 93–94 | State | C | 2-letter state code |
| 95–104 | Postal Code | C | Postal code (up to 10 characters) |
| 105–107 | Country | C | Country code (e.g., `USA`), often blank |
| 108 | State, Third Letter | C | Meet Manager's state field holds three letters. Filled on 11 rows, mostly where an import ran the city's name into it |
| 109–112 | Registration Body | C | Team Manager only: `USS` = USA Swimming, `AUST` = Australia, `BCSS` = BCSSA, `NZSF` = New Zealand, `SSA` = South Africa, `UK` = British Swimming, `OTH` = other |
| 113–117 | Alternate Abbreviation | C | A second abbreviation that results can be exported under, such as the real club when a meet splits it into squads |

### 5.6 `C3` — Team Contact

Example:
```
C3                              6265550100          6265550101          6265550102          coach@example.com
```

| Cols | Field | Conf | Description / Notes |
|---|---|---|---|
| 1–2 | Record Code | C | Constant `C3` |
| 33–52 | Daytime Phone | C | Free text, left-justified |
| 53–72 | Evening Phone | C | Free text, left-justified |
| 73–92 | Fax | C | Free text, left-justified |
| 93–128 | Email | C | Contact email address (36 characters) |

Cols 3–32 are always blank: `C3` carries no contact name.

### 5.7 `D1` — Athlete

Examples:
```
D1F 3420Example             Dana                                    A033199DANAEXAM    003311999 17     0       USA         N
D1M 3008Sample              Lee                 Lee                  082299LEE*SAMP    008221999 17SO   0                   N
```

| Cols | Field | Conf | Description / Notes |
|---|---|---|---|
| 1–2 | Record Code | C | Constant `D1` |
| 3 | Sex | C | Swimmer sex: `M` or `F` |
| 4–8 | Athlete Number | C | Unique in-file ID (5 digits, right-justified), links to `E*` and `F3` |
| 9–28 | Last Name | C | Athlete last name (20 characters) |
| 29–48 | First Name | C | Athlete first name (20 characters) |
| 49–68 | Preferred Name | C | Athlete preferred name (20 characters) |
| 69 | Middle Initial | C | Swimmer middle initial (blank if none) |
| 70–83 | USA-S Member ID | C | 14-character ID (see format notes below) |
| 84–88 | Competitor Number | C | Number given to the athlete for this meet, right-justified; `0` if none. It is not an ID: the same swimmer gets a different one at each meet |
| 89–96 | Birth Date | C | `MMDDYYYY` format (blank in privacy-filtered files) |
| 97–99 | Age | C | Swimmer age in years (right-justified) |
| 100–101 | Grade/Class | C | School class or grade (e.g., `SR`, `JR`, `SO`, `FR`, or numeric grade) |
| 102 | Athlete Status | C | Blank = normal, `*` = foreign, `x`/`X` = exhibition, `%` = disabled, `#` = rookie |
| 103–105 | Division Number | I | Always `0`, or blank from Team Manager. The column is empty in the databases too |
| 106–108 | Group | C | Team Manager only |
| 109–111 | Subgroup | C | Team Manager only |
| 112 | Inactive | C | Team Manager only: `X` = inactive athlete |
| 113–115 | Citizenship | C | Country code (e.g., `USA`, often blank) |
| 117–122 | Workout Groups | I | Team Manager only: Workout Manager group (117–119) and subgroup (120–122). Never seen filled |
| 125 | Masters Registration Verified | C | `N` in every Meet Manager file since 5.0Ci (May 2014). Blank before that, when its databases had no such setting |

#### Member ID Formats
The USA Swimming member ID format varies by meet file generation era:

- **DOB-Based IDs:** Formatted as `MMDDYY` + first three characters of first name + middle initial + first four characters of last name (`*` for a missing initial and to pad short names, e.g., `033199DANAEXAM` or `082299LEE*SAMP`). 96.5% of 443,438 older IDs match the athlete's other fields exactly.
- **SWIMS IDs:** Modern files carry a 14-character randomized alphanumeric SWIMS ID (e.g., `9F58190E90084A`). Do not attempt to decode birth dates from these IDs.

#### Privacy Filtering (WODOB)
Many files are exported without date of birth (often designated by `-wodob` in filenames). In these cases, the birth date field (cols 89–96) is left entirely blank, and only the age field (cols 97–99) is populated.

### 5.8 `E1` — Individual Entry / Seed

Example:
```
E1F 3420ExampFW   200A  0109  0S 11.00 17   114.87Y  114.87Y   16.00    0.00   NN               N
```

| Cols | Field | Conf | Description / Notes |
|---|---|---|---|
| 1–2 | Record Code | C | Constant `E1` |
| 3 | Swimmer Sex | C | `M` or `F` |
| 4–8 | Athlete Number | C | 5-digit in-file ID linking back to `D1` |
| 9–13 | Last Name Prefix | C | First 5 characters of athlete's last name |
| 14 | Event Gender | C | `M`, `F`, or `X` (mixed). This is the event's gender, not the swimmer's |
| 15 | Event Sex | C | Competition category: `W` (Women), `M` (Men), `G` (Girls), `B` (Boys), `X` (Mixed), `F` (Team Manager) |
| 16–21 | Event Distance | C | Distance in yards or meters, right-justified. Open water can be in miles (`1.5`), and nothing says so |
| 22 | Stroke Code | C | See [Stroke Codes](#stroke-codes-e1f1-column-22) |
| 23–25 | Event Min Age | C | Minimum event age, right-justified; `0` = no lower bound (e.g. "10 & Under") |
| 26–28 | Event Max Age | C | Maximum event age, right-justified; `109` = no upper bound (e.g. "11 & Over") |
| 29–31 | Event Division Number | C | The event's division, right-justified; `0` if none. Cols 92–94 give its code |
| 32 | Event Status | C | How far the event had got when the file was written; see [Event Status](#event-status-e1f1-column-32) |
| 33–38 | Event Fee | C | Entry fee for the event (`NN.NN` format) |
| 39–41 | Event Number | C | Event sequence number, right-justified |
| 42 | Event Letter | C | Suffix on the event number, such as the `B` in event `40B`; blank if none |
| 44–50 | Converted Seed Time | C | Seed time converted to the meet's primary course (seconds as a decimal, e.g., `114.87`) |
| 51 | Converted Seed Course | C | Course code for converted seed time |
| 53–59 | Original Seed Time | C | Original entered seed time (seconds as a decimal, e.g., `114.87`) |
| 60 | Original Seed Course | C | Original entered course code |
| 61–68 | Points | C | Points the swimmer scored in the event, such as `4.50` (or `7.333333` for a three-way tie). SDIF's points field fits only the `4.`, so Meet Manager puts the `50` in SDIF cols 151–152. Meet Manager repeats the points on the `E1` of every round, so count them once (they match in all 234,550 prelim and final pairs). Team Manager gives them only on the round that scored |
| 69–76 | JD Points | C | Judge's-decision points. When not `0.00`, they replace cols 61–68, and SDIF carries them instead; `-1.00` means zero points |
| 77–79 | Entry Division | C | Division code of this entry (e.g., `JV`, `VAR`); can vary within an event |
| 80 | Scratched | C | `Y` if the entry was scratched. An untimed result is then a scratch, whatever its status (see [Status Flags](#result-status-flags-e2f2-column-13)) |
| 81 | Alternate | C | `Y` if the swimmer is an alternate |
| 82 | Special Mark | C | A mark the meet puts on an entry: `*`, `#`, `!`, `$`. Hy-Tek's guide uses `*` for an extra event or missing proof of time |
| 84 | Exhibition | C | `X` = exhibition entry. Use `E2` col 16 to tell whether a swim was exhibition |
| 85 | Two per Lane | C | `2` = the swimmer chose to swim two to a lane, in an event seeded "2 per Choice" (one file) |
| 86–88 | Qualifying Place | C | The place that earned this entry, in the meet the swimmer advanced from; `0` if none. Team Manager writes the swimmer's age here |
| 89–91 | Age | C | Team Manager only: the swimmer's age again |
| 92–94 | Event Division Code | C | Code of the event's division (e.g., `VR`, `JV`, `10U`); the same for every entry in the event |
| 95 | Relay Leg | C | Team Manager only: `L` = a [relay lead-off](#relay-lead-offs) saved as a swim of its own. `N` = another leg (in Hy-Tek's guide; never seen) |
| 96 | Event Type | C | Blank = standard, `T` = time trial, `S` = swim-off, `D` = multi-disability, `O` = open water |
| 97 | Bonus Entry | C | `Y` = bonus event, otherwise `N` |

#### Event Sex Coding
The event sex character (col 15) represents competition categorization conventions:

- `G` (Girls) / `B` (Boys): Typically used in age-group divisions.
- `W` (Women) / `M` (Men): Typically used in senior or open divisions.
- `F` (Female): Written by Team Manager (`A1` types `02` and `09`) for women's and girls' events.
- `X` (Mixed): Used for co-ed events.

#### Event Age Range
The event's age group is two right-justified integers: minimum age (cols 23–25) and maximum age (cols 26–28). Open-ended groups use sentinels — `0` for no lower bound and `109` for no upper bound — so `0`/`8` is "8 & Under", `11`/`109` is "11 & Over", and `0`/`109` is an open event. (Earlier revisions of this document mislabeled cols 25–28 as the event number; the event number is at cols 39–42.)

#### Diving Entries
For diving events, the stroke code is `F`, `G`, or `H`, and the event distance field contains the number of dives (typically `5`, `6`, or `11`).

#### Relay Lead-Offs
Team Manager can save a relay's lead-off leg as an individual result, since it counts as an official time. The row has `L` in col 95, and the relay's event number with an `L` in col 42: `64L` is the lead-off of relay `64`. It has no place or points. 1.7% of the results in Michigan's Team Manager files are like this. SDIF gives them the relay's event number without the `L`, so they look like ordinary swims.

`read_hy3` returns them as individual swims with the event number `64L`.

#### Time Representation
All times are represented in total seconds as a decimal without colons (e.g., `114.87` represents 1 minute and 54.87 seconds). Values can be converted to centiseconds via `round(seconds * 100)`. Swimmers entered with "No Time" (NT) are represented by a time value of `0.00`; the seed's course letter is still written, so `read_hy3` drops it (no seed time means no seed course), matching an SDIF `NT` seed.

#### Seed Times and Course Mappings
`E1` records contain two seed time fields: the target meet course conversion (cols 44–50) and the original as-entered time (cols 53–59). In single-course meets, these values are identical. SDIF carries only the as-entered one.

!!! warning
    The `E1` record does not define the event's actual course. Col 51 is the course of the converted seed, and col 60 is the course of the as-entered seed. The authoritative course of the event itself is in **`E2` column 12**. When that is blank, use the meet course (`B2` col 99).

### 5.9 `E2` — Individual Result

Examples:
```
E2P  117.91Y       0 10  8  5 113  0  118.00  118.01    0.00       117.91     0.00     12182016
E2F   62.29YQ7A    0  2  4  0   0  0   62.39   62.32    0.00        62.29     0.00     12172016
```

| Cols | Field | Conf | Description / Notes |
|---|---|---|---|
| 1–2 | Record Code | C | Constant `E2` |
| 3 | Competition Round | C | `P` (prelims), `F` (finals or timed finals), and others; see [Round Codes](#round-codes-e2f2-column-3) |
| 4–11 | Result Time | C | Swum time in seconds, right-justified (e.g., `117.91`). `0.00` if none was recorded; blank only in [entries files](#entries-files) |
| 12 | Authoritative Course | C | Authoritative event course code: `Y` (SCY), `L` (LCM), `S` (SCM). Blank on about 1,100 results, none with a time |
| 13 | Result Status Flag | C | See [Status Flags](#result-status-flags-e2f2-column-13) |
| 14–15 | DQ Code | C | 2-character code, filled for statuses `Q`, `F`, and `D` |
| 16 | Exhibition | C | `X` = exhibition swim, which does not score. 92 of 4,492 have it here but not in `E1` col 84, and none of those has a place or points. The one swim with only the `E1` flag was placed and scored |
| 17–20 | Points in Round | I | Always `0`, or blank from Team Manager. Meet Manager's databases have such a column for each round, and never fill it: the real points are in `E1` cols 61–68 |
| 22–23 | Heat Number | C | Heat number in which the athlete swam |
| 25–26 | Lane Number | C | Lane number in which the athlete swam |
| 28–29 | Heat Place | C | Place among everyone in the heat, including swimmers from other events sharing it (events `12A` and `12B` swum together) |
| 31–33 | Overall Place | C | Swimmer's overall ranking in the event |
| 34–36 | JD Place | C | Place set by judge's decision, mostly to break ties; `0` if none |
| 37–44 | Backup Time 1 | C | First backup (button) time in seconds |
| 45–52 | Backup Time 2 | C | Second backup time |
| 53–60 | Backup Time 3 | C | Third backup time |
| 61–63 | Points ×10 | C | Team Manager only: the points in `E1` cols 61–68, times ten |
| 66–73 | Touch-Pad Time | C | Electronic touch-pad time in seconds (often matches Result Time). `99999.00` is a faulty reading |
| 75–82 | Manual Watch Time | C | Hand-held watch time, rarely filled. Usually present because the pad time was bad |
| 83–87 | Reaction Time | C | Start reaction in seconds, sometimes signed (`+0.71`) |
| 88–95 | Swim Date | C | `MMDDYYYY` format. Blank from Team Manager and Meet Manager 2, and on 0.3% of later results |
| 96 | Time Adjustment | C | Blank = no problem; `?` = the backups suggest the pad time may need adjusting; `A` = the pad time was adjusted; `K` = an operator checked a `?` and kept the pad time. Written since Meet Manager 5.0Cf (January 2014) |
| 99–100 | DQ Official | C | Number of the official who made the call; `0` or blank if none. Written since Meet Manager 5.0Cf (January 2014) |
| 121–123 | JD Heat Place | I | Probably the heat place set by judge's decision, which Meet Manager keeps for finals only. Always `0` on finals and blank on other rounds. In the databases it is `0` too; the other two numbers kept only for finals don't fit (see [Known Gaps](#9-known-gaps-and-unresolved-fields)) |

#### Result Disqualifications
If a swimmer is disqualified, the `E2` record usually retains the swum time in columns 4–11 (about 95% of the time), whereas the corresponding SDIF record nulls the time.

### 5.10 Other Team and Athlete Records

These hold staff and home contact details. All but `C4`, `C5`, and `C8` appear only in entries exports and rosters, of which a handful of files were available.

| Record | Cols | Field | Conf | Description / Notes |
|---|---|---|---|---|
| `C4`, `C5` | 3–32, 33–62, 63–92, 93–122 | More Coaches | C | Names of up to eight further coaches, four per record (Team Manager) |
| `C6` | 3–32 | Coach Name | C | Full name |
| `C6` | 33–47 | Title | C | E.g., `Head Coach` |
| `C6` | 48–67 | Phone | C | |
| `C6` | 68–87 | Cell Phone | C | |
| `C6` | 88–123 | Email | C | |
| `C6` | 124–128 | Flags | I | Five `Y`/`N` letters: probably "export with entries", then men's head coach, women's head coach, coaches men only, and coaches women only |
| `C7` | 3–62 | Certifications | C | Four 15-character names |
| `C7` | 63–86 | Expiry Dates | C | Four `MMDDYY` dates, one per certification |
| `C7` | 87–106 | Last Name | C | |
| `C7` | 107–126 | First Name | C | |
| `C8` | 111–126 | Alternate Team Name | C | 16 characters, such as a school's mascot. Follows `C1`, or `C2` and `C3` if there are any |

The `D2`–`DF` records follow an athlete's `D1` in Team Manager rosters. One public sample was available. The names come from wp-swimteam, which writes these records, and Team Manager's athlete form, so all are **I**. Each athlete has a first and a second set of parents or guardians:

| Record | Contents (cols) |
|---|---|
| `D2` | Address 3–32, 33–62; city 63–92; state 93–94; postal code 95–104; country 105–107 |
| `D3` | Father's office phone 33–52; home phone 53–72; fax 73–92; father's email 93–128 |
| `D4` | Second address: mail-to 3–42; address 43–72; city 73–92; state 103–104; postal code 105–114; country 115–117 |
| `D5` | Mail-to 3–42; second address, line 2 43–72; a fixed `X` 73; thirteen fixed `F`s 75–87; registration date 92–99; the ends of long city names 108–117, 118–127 |
| `D6` | Doctor 3–32, phone 33–52; emergency contact 53–82, phone 83–102 |
| `D7` | Second parents: phones 3–22, 23–42; fax 43–62; email 63–112; the end of a long city name 113–126 |
| `D8`, `D9` | Medical notes 3–122; medication 3–122 |
| `DA` | Three custom fields, each a 20-character name and a 20-character value |
| `DB` | Father's last name, father's first name, mother's first name; second parents' last name and two first names (20 characters each) |
| `DC` | Blank |
| `DD` | Father's cell phone; mother's office and cell phones; second parents' phones: first cell, second office, second cell (20 characters each) |
| `DE` | Mother's email 3–38; second parents' second email 39–88, with its end in 89–102; mother's last name 103–122 |
| `DF` | Middle name 3–22; cell phone 23–42; email 43–92 |

---

## 6. Relay Records

### 6.1 `F1` — Relay Entry / Seed

Example:
```
F1ALPH A   0FFW   400E  0109  0S 24.00 11   243.30Y  243.30Y    0.00    0.00   NN   4           NA
```

Columns 22–97 match `E1` except where noted.

| Cols | Field | Conf | Description / Notes |
|---|---|---|---|
| 1–2 | Record Code | C | Constant `F1` |
| 3–7 | Team Abbreviation | C | Same code as `C1` cols 3–7 (e.g., `ALPH`) |
| 8 | Relay Letter | C | `A`, `B`, `C`, etc. SDIF uses the same letter, except in 9 files where its letters run on from one event to the next |
| 10–12 | Relay Age | C | Typed in for Masters and multi-age events: any age within the relay's age group, such as `12` for 11–12. Otherwise `0` |
| 13 | Relay Gender | C | `M`, `F`, or `X` |
| 14 | Event Gender | C | `M`, `F`, or `X` |
| 15 | Event Sex | C | Event category: `W`, `M`, `G`, `B`, `X`, `F` |
| 19–21 | Relay Distance | C | Total relay distance (e.g., `400`, `800`) |
| 22 | Relay Stroke Code | C | `A` (Freestyle Relay), `E` (Medley Relay), or `B`, `C`, `D` for single-stroke relays |
| 23–25 | Event Min Age | C | Minimum event age, right-justified; `0` = no lower bound |
| 26–28 | Event Max Age | C | Maximum event age, right-justified; `109` = no upper bound |
| 29–31 | Event Division Number | C | As `E1` |
| 32 | Event Status | C | As `E1` |
| 33–38 | Event Fee | C | As `E1` |
| 39–41 | Event Number | C | Event sequence number, right-justified |
| 42 | Event Letter | C | As `E1` |
| 44–50 | Converted Seed Time | C | Converted seed time in seconds |
| 51 | Converted Seed Course | C | Course code for converted seed time |
| 53–59 | Original Seed Time | C | Original entered seed time in seconds |
| 60 | Original Seed Course | C | Original entered course code |
| 61–68 | Points | C | As `E1` |
| 69–76 | JD Points | C | As `E1` |
| 77–79 | Entry Division | C | As `E1` |
| 80 | Scratched | C | As `E1` |
| 81 | Alternate | C | As `E1` |
| 82 | Special Mark | C | As `E1` |
| 84 | Exhibition | C | As `E1` |
| 85 | Number of Legs | C | `4`, or `5` for a 450-yard relay |
| 86–88 | Qualifying Place | C | As `E1` |
| 92–94 | Event Division Code | C | As `E1` |
| 96 | Event Type | C | As `E1` |
| 97 | Bonus Entry | C | As `E1` |
| 98 | Letter Within Event | C | The relay's letter among the team's relays in this event. A team's JV relays can be `C` and `D` in col 8 but `A` and `B` here |

### 6.2 `F2` — Relay Result

Example:
```
F2F  249.87Y       0  6  5  3   9  0  249.81  249.93    0.00       249.87     0.00+0.71+0.23+0.08+0.3112172016            0
```

Columns 3–63 and 66–82 match `E2`. The rest differ:

| Cols | Field | Conf | Description / Notes |
|---|---|---|---|
| 64–65 | Second DQ Code | C | The stroke rule broken, when the primary code is a relay swimmer's stroke infraction. Matches the code in `H2` |
| 83–87 | Lead-Off Reaction | C | First swimmer's reaction time in seconds |
| 88–92 | Exchange 1 | C | Second swimmer's takeoff relative to the touch, in seconds. Negative = left early |
| 93–97 | Exchange 2 | C | Third swimmer's takeoff |
| 98–102 | Exchange 3 | C | Fourth swimmer's takeoff |
| 103–110 | Swim Date | C | `MMDDYYYY` format |
| 111 | Time Adjustment | C | As `E2` col 96 |
| 114–115 | DQ Official | C | As `E2` cols 99–100 |
| 121–123 | JD Heat Place | I | As `E2` |

The exchange columns are filled in only 41 of the Pacific files, and SDIF leaves its takeoff field blank even then. Early-takeoff disqualifications confirm which swimmer each column belongs to: the swimmer named in the `H1` text has a negative time in 113 of the 117 with times. A blank, `NRT`, or `+0.0` means that no time was recorded. So does most of `0.00`, though a few exchanges of exactly `0.00` look real.

### 6.3 `F3` — Relay Athletes

Example:
```
F3F 3422ExampF1F 3417SamplF2F 3414Demo F3F 3415TesteF4
```

| Cols | Field | Conf | Description / Notes |
|---|---|---|---|
| 1–2 | Record Code | C | Constant `F3` |
| 3–15 | Swimmer Slot 1 | C | 13-character athlete description (Leg 1) |
| 16–28 | Swimmer Slot 2 | C | 13-character athlete description (Leg 2) |
| 29–41 | Swimmer Slot 3 | C | 13-character athlete description (Leg 3) |
| 42–54 | Swimmer Slot 4 | C | 13-character athlete description (Leg 4) |
| 55–106 | Alternate Slots | C | Up to 4 alternates (13 characters each) |

Each 13-character athlete slot is formatted as follows:

| Offset | Field | Description / Notes |
|---|---|---|
| 1 | Athlete Sex | Swimmer sex: `M` or `F` |
| 2–6 | Athlete Number | 5-digit in-file athlete ID linking back to `D1` |
| 7–11 | Last Name Prefix | First 5 characters of athlete last name |
| 12 | Event Round | Round letter matching the relay result (`P` or `F`); can be blank in entries files |
| 13 | Leg/Slot Number | Leg number `1` to `4`, or `5` to `8` for alternates |

---

## 7. Splits and Reason Text

### 7.1 `G1` — Splits

Examples:
```
G1P 2   27.29P 4   56.68P 6   87.17P 8  117.91
G1F 2   26.04F 4   55.61 ... F22  328.23
G1F24  360.30F26  386.71F28  416.46F30  447.44F32  479.16
```

- **Record Structure:** `G1` records contain up to 11 consecutive 11-character split blocks starting at column 3.
- **Continuation:** For long-distance events containing more than 11 split blocks, splits continue on subsequent `G1` records.

Each 11-character split block is structured as follows:

| Offset | Field | Description / Notes |
|---|---|---|
| 1 | Round Code | Round letter matching the result record |
| 2–3 | Distance Counter | Distance from the start, in a unit that has to be worked out (see below). Two digits, so it wraps from `99` to `00` |
| 4–11 | Cumulative Time | Cumulative elapsed time in seconds; `0.00` if that split was not recorded. `99999.00` is a timing fault: a time too big for the field |

#### Finding a split's distance

The counter's unit is not stored:

- **Usually 25.** One unit is 25 yards or meters in most files, **including long course**, where a 50 m split is counter `2`. Units of 12.5 and 50 also occur, and 6.25 rarely.
- **It can change within a file.** 381 of 892 files use more than one unit across their events, depending on how each event was timed.
- **Counters wrap.** With a 12.5 m unit, a 1500 m swim runs `F92`, `F96`, `F00`, `F04`, … `F20`. Team Manager drops the entries past `99` instead, so its splits stop at 1200 m.
- **The last entry is the finish.** In Meet Manager files, its time equals the result time in all 2,102,510 swims that have one. In Team Manager files, 1.1% of swims have splits that stop before the finish. The finish's counter can fall short of the race distance when touches were missed: a 100-yard swim with the single entry `F 2   58.12` holds the finish time, not the 50 split.
- **Extra entries can follow the finish.** In about 800 swims the timing system kept counting, sometimes into the next race. The finish time then appears at its real place and again in the last entry.

To place the splits of one swim, as `read_hy3` does:

1. Join all its `G1` lines. The first line of a long race doesn't settle the unit by itself.
2. Add 100 each time the counter goes down.
3. The unit can be 6.25, 12.5, 25, or 50, but not 50 in a 25-yard or 25-meter pool when every counter is even: that means the last touches were missed.
4. Go through the entries that have the last entry's time, in order (only the last entry itself, if it is `0.00`). The finish is the first one where `race distance / counter` is a possible unit. If none fits, the finish is the last entry and the unit is 25.
5. If the swim has a time and the last entry isn't it, there is no finish. The unit is then the one that puts the last recorded split nearest to `race distance × split time / result time`. That picks a clear winner in 4,957 of 4,994 swims.
6. The finish is at the race distance, and each other entry at `counter × unit`. Drop entries after the finish, at or past the race distance, or written twice.

The swimmer's pace is a check on the unit: it fits best in 99.6% of 1,111,389 swims, and clearly points to another in 0.2%. SDIF has the same odd distances for about three quarters of those, so the timing system probably miscounted the touches.

#### Differences relative to SDIF (`.cl2`) splits
- `hy3` files have `0.00` for a split that wasn't recorded, where Meet Manager's SDIF leaves a blank.
- Both formats include the finish as the last split.
- SDIF states the distance between splits, while `hy3` only stores the counter, so the distance must be inferred as described above. The result matches SDIF's distances in 99.65% of 1,038,036 swims. Nearly all the rest (3,497 of 3,623) fit the swimmer's pace better here than in SDIF, which can put the finish time at an earlier distance or count an entry that was written twice.

### 7.2 `H1` / `H2` — Reason Text

| Cols | Field | Conf | Description / Notes |
|---|---|---|---|
| 1–2 | Record Code | C | `H1` or `H2` |
| 3–4 | Code | C | `H1`: same as `E2`/`F2` cols 14–15. `H2`: same as `F2` cols 64–65 |
| 5–128 | Text | C | Description of the code. The longest seen ends at col 94. Blank when the code isn't in the set that the meet uses |

`H1` follows results with status `Q`, `F`, or `D`. `H2` appears only on relays: when the primary code is a stroke infraction by a named relay swimmer, `H2` says which rule was broken.

---

## 8. Enumerations

### Stroke Codes (`E1`/`F1` column 22)

| Code | Stroke | Relay Type |
|---|---|---|
| `A` | Freestyle | Freestyle Relay |
| `B` | Backstroke | Backstroke Relay |
| `C` | Breaststroke | Breaststroke Relay |
| `D` | Butterfly | Butterfly Relay |
| `E` | Individual Medley | Medley Relay |
| `F` | 1-meter Springboard Diving | — |
| `G` | 3-meter Springboard Diving | — |
| `H` | Platform Diving | — |

SDIF has no code for single-stroke relays. Meet Manager writes them there with stroke `H`.

### Course Codes
- `Y`: Short Course Yards (SCY / 25 yards)
- `L`: Long Course Meters (LCM / 50 meters)
- `S`: Short Course Meters (SCM / 25 meters)

### Sex and Competition Category
- **Swimmer Sex:** `M` (Male), `F` (Female)
- **Event Gender:** `M`, `F`, `X` (Mixed)
- **Event Sex:** `W` (Women), `M` (Men), `G` (Girls), `B` (Boys), `F` (Female; Team Manager), `X` (Mixed)

### Round Codes (`E2`/`F2` column 3)
Team Manager's results exports (`A1` type `09`) have their own letters. The same `S` means something else there:

| Code | Meet Manager | Team Manager |
|---|---|---|
| `P` | Prelims | Prelims |
| `F` | Finals / timed finals | Finals / timed finals |
| `S` | Semi-finals, in events with three rounds | **Swim-off** |
| `I` | | Semi-finals |
| `T` | | Time trial |

SDIF has no code for a semi-final or a time trial. Meet Manager's SDIF export omits semi-finals, and Team Manager's writes a row without a time for both. `read_hy3` reads time trials as finals.

In Meet Manager, a swim-off is not a round. It is a separate event, often with letter `S` (such as `80S`), marked `S` in `E1` col 96, and its results use round `F`. SDIF puts them in its swim-off columns. A time trial is also a separate event, marked `T`.

### Event Status (`E1`/`F1` column 32)

| Code | Meaning | Conf |
|---|---|---|
| `U` | Not seeded | C |
| `1` | Seeded, not swum | C |
| `2` | Prelims swum, final still to come | C |
| `A` | Timed final swum, not scored | C |
| `B` | Prelims and final swum, not scored | C |
| `C` | Prelims, semi-final, and final swum, not scored | C |
| `S` | Scored (whether or not the meet awards points) | C |

SwimTopia writes `U` for every event, scored or not.

### Result Status Flags (`E2`/`F2` column 13)

| Flag | Meaning | SDIF | Time | Description |
|---|---|---|---|---|
| ` ` (blank) | OK | Time | Yes | Normal, valid finish |
| `Q` | Disqualified | `DQ` | Usually | DQ code is in cols 14–15 |
| `R` | No-show or scratch | `NS` / `SCR` | `0.00` | A **no-show** unless `E1`/`F1` col 80 is `Y` (see below). Nearly all are no-shows |
| `F` | Declared false start | `NS` | `0.00` | Scratched by declaring a false start; code `7P` or `7B` |
| `D` | Did not finish | `DNF` | `0.00` | Code `7Q` or `7C` |
| `S` | Scratched from the final | Time | Yes | A normal prelim swim, with a valid time and place, by a swimmer who then scratched from the final. 15 have no time |

Whatever the status, a result with no time is a scratch (SDIF `SCR`) if `E1`/`F1` col 80 is `Y`. A result with a time keeps it.

`S` has nothing to do with exhibition swims. Those are marked `X` in `E2`/`F2` col 16 and `E1`/`F1` col 84, and can have any status.

### Disqualification Codes (`H1`/`H2` records)
Meet Manager offers several code sets (USA Swimming, FINA, UK-ASA, and a custom set the meet can edit), and the file does not say which one it uses. Always prefer the text in the `H1` and `H2` records.

The first digit gives the stroke category: `1` butterfly, `2` backstroke, `3` breaststroke, `4` freestyle, `5` individual medley, `6` relay, `7` miscellaneous.

Two USA Swimming sets are in circulation, and both still appear in 2026 files. The same letter often means different things in each, so tell them apart by the false-start codes in the file:

- **Set 1** uses `7O` false start, `7P` declared false start, and `7Q` did not finish. Hy-Tek calls it "USA-S DQ Codes Sep 2009".
- **Set 2** uses `7A`, `7B`, and `7C` for the same three. It is "USA-S DQ Codes Nov 2013", added in Meet Manager 5.0Cc. The update in 8.0Fc (October 2024) added `1T` and `5C`, reworded `3R`, and dropped `3F`, `3G`, and `7F`–`7N`, though meets still use some of those.

A meet can also edit its own list, so neither set may apply. 55 Pacific files (2013–2018) have one whose texts start with a two-digit number, such as `34 Delay Initiating Turn`; some of them have other letters too, such as `7D` for a declared false start. 16 files use the FINA list and 6 the UK-ASA one.

??? note "Codes in both USA Swimming sets"
    Taken from `H1`/`H2` text in the Pacific archive and checked against [published copies](https://github.com/themattharris/swimming-tech-toolkit/tree/main/standards/dqCodes) of both lists. Blank means that the set doesn't have the code.

    | Code | Set 1 | Set 2 |
    |---|---|---|
    | `1A` | Alternating kick | Alternating kick |
    | `1B` | Kick breaststroke type | Kick breaststroke type |
    | `1C` | Scissors kick | Scissors kick |
    | `1E` | Non-simultaneous arms | Non-simultaneous arms |
    | `1F` | Arms underwater recovery | Arms underwater recovery |
    | `1J` | One-hand touch | One-hand touch |
    | `1K` | No touch | Not separated |
    | `1L` | Non-simultaneous touch | Non-simultaneous touch |
    | `1M` | Shoulders not at or past vertical toward breast off the wall | No touch |
    | `1N` | Head did not break the surface by 15 meters | Not toward the breast off the wall |
    | `1P` | | Head did not break the surface by 15 meters |
    | `1R` | | Re-submerged |
    | `1T` | | Other (since 2024) |
    | `2A` | | No touch at turn |
    | `2B` | | Delay initiating arm pull |
    | `2C` | | Delay initiating turn |
    | `2D` | | Multiple strokes |
    | `2E` | | Toes over lip of gutter after the start |
    | `2F` | | Head did not break the surface by 15 meters |
    | `2G` | | Re-submerged |
    | `2H` | | Not on back off wall |
    | `2I` | No touch at turn | |
    | `2J` | Non-continuous turning action | |
    | `2K` | Not on back off wall | |
    | `2L` | Shoulders past vertical toward breast | Shoulders past vertical toward breast |
    | `2N` | Head did not break the surface by 15 meters | |
    | `2P` | Toes curled over gutter after the start | |
    | `2Q` | Did not finish on back | |
    | `2R` | Completely submerged prior to turn or finish | |
    | `2S` | Delay initiating arm pull at turn | |
    | `2T` | Delay initiating turn after past vertical | Other |
    | `2U` | Multiple strokes past vertical at turn | |
    | `3A` | Alternating kick | Alternating kick |
    | `3B` | Non-simultaneous kick | Butterfly kick |
    | `3C` | Downward butterfly kick | Scissors kick |
    | `3D` | Scissors kick | Arms past hipline |
    | `3E` | Hands brought beyond the hipline during stroke | Non-simultaneous arms |
    | `3F` | Non-simultaneous arms | Two strokes under water |
    | `3G` | Arms two strokes underwater | Arms not in same horizontal plane |
    | `3H` | Arms not in same horizontal plane | Elbows recovered over water |
    | `3I` | Elbows recovered over water | |
    | `3J` | One-hand touch | One-hand touch |
    | `3K` | No touch | Hands not separated |
    | `3L` | Non-simultaneous touch | Non-simultaneous touch |
    | `3M` | Shoulders not at or past vertical toward breast off the wall | No touch |
    | `3N` | | Not toward the breast off the wall |
    | `3P` | Head under for two or more strokes | Kick before pull during cycle |
    | `3Q` | Incomplete stroke cycle other than one pull followed by one kick | |
    | `3R` | | Head not up (since 2024: before hands turn inward) |
    | `3S` | Double pulls/kicks (added by hosts) | Double pulls/kicks |
    | `3T` | | Other |
    | `4A` | | No touch on turn |
    | `4B` | | Head did not break the surface by 15 meters |
    | `4C` | | Re-submerged |
    | `4K` | No touch on turn | |
    | `4N` | Head did not break the surface by 15 meters | |
    | `5A` | | Stroke infraction |
    | `5B` | | Out of sequence |
    | `5C` | | Fourth distance swum in style of previous stroke (since 2024) |
    | `5P` | Strokes out of sequence | |
    | `61`–`64` | Stroke infraction, swimmers 1–4 | |
    | `66`–`68` | Early take-off, swimmers 2–4 | |
    | `6A`–`6D` | | Stroke infraction, swimmers 1–4 |
    | `6F`–`6H` | | Early take-off, swimmers 2–4 |
    | `6L` | | Changed order of swimmers |
    | `6P` | Changed order of swimmers | |
    | `6Q` | Not enough swimmers | |
    | `6T` | | Other |
    | `7A` | | False start |
    | `7B` | | Declared false start |
    | `7C` | | Did not finish |
    | `7D` | | Delay of meet |
    | `7F` | | Entered water without permission |
    | `7G` | | Interfered with another swimmer |
    | `7H` | | Walking on or springing from bottom |
    | `7J` | | Standing on bottom. Some hosts use it for a no-show for the previous race (penalty event) |
    | `7K` | | Pulling on lane line |
    | `7L` | | Finish in wrong lane |
    | `7M` | | Unsportsmanlike conduct |
    | `7N` | | No show penalty event |
    | `7O` | False start | |
    | `7P` | Declared false start | |
    | `7Q` | Did not finish | |
    | `7R` | Delay of meet | |
    | `7S` | Entered water without permission | |
    | `7T` | Interfered with another swimmer | Other |
    | `7U` | Walking on or springing from bottom | |
    | `7V` | Standing on bottom | |
    | `7W` | Pulling on lane line | |
    | `7X` | Finish in wrong lane | |
    | `7Y` | Unsportsmanlike conduct | |
    | `7Z` | No show penalty event | |

---

## 9. Known Gaps and Unresolved Fields

- **Fields that nobody fills:** `E2`/`F2` cols 17–20 and 121–123, and `D1` cols 103–105 and 117–122. No file or database seen has a value in them, so their names are inferred. For cols 121–123, Meet Manager's database has three numbers that it keeps for finals only. The place used for scoring is out: it is `999` on 590 results where the file has `0`. The group is always empty. That leaves the judge's-decision heat place, which is always `0`, as in the files.
- **`C6` col 124:** the first of the five coach flags.
- **`D2`–`DF`:** the roster layouts rest on one file and other people's code. The fixed letters in `D5` are unexplained.
- **Status `S` on finals:** 138 final results in three meets by one host carry `S` along with a normal time, place, and often points. Everywhere else it marks prelims.
- **Rare records:** `B3` (one, blank), and `E3` in the one type `11` file (Team Manager "Best Times for Proof").

---

## 10. Appendix — Quick Column Reference

```
Record  Key fields (cols)
A1      type 3-4 | desc 5-29 | vendor 30-44 | software 45-58 | date 59-66 (MMDDYYYY) |
        time 68-75 (H:MM AM/PM) | licensee 76-128
B1      meet 3-47 | venue 48-92 | start 93-100 | end 101-108 | ageup 109-116 |
        altitude(ft) 117-120
B2      heading1 3-47 | heading2 48-92 | id-format 93-94 | type 95-96 | class 97-98 |
        course 99 | style 100 | athlete-fee 101-106 | course-rule 107-108 (TM) |
        sanction 109-125
C1      abbr 3-7 | name 8-37 | shortname 38-53 | LSC 54-55 | head-coach 56-85 |
        asst-coach 86-115 | status 116 | division 118-119 | region 120-122
C2      addr1 3-32 | addr2 33-62 | city 63-92 | state 93-94 | zip 95-104 | ctry 105-107 |
        state-letter3 108 | reg-body 109-112 (TM) | alt-abbr 113-117
C3      day-phone 33-52 | evening-phone 53-72 | fax 73-92 | email 93-128
C4/C5   coaches 4×30 from col 3 (TM)
C8      alt-name 111-126
D1      sex 3 | num 4-8 | last 9-28 | first 29-48 | pref 49-68 | middle-init 69 |
        member-id 70-83 | competitor# 84-88 | dob 89-96 (MMDDYYYY, blank if WODOB) |
        age 97-99 | class 100-101 | status 102 | division 103-105 | group 106-108 (TM) |
        subgroup 109-111 (TM) | inactive 112 (TM) | citizen 113-115 | masters-verified 125
E1      sex 3 | num 4-8 | last5 9-13 | evgender 14 | evsex 15 | dist 16-21 | stroke 22 |
        agemin 23-25 (0=open) | agemax 26-28 (109=open) | evdiv# 29-31 | evstatus 32 |
        fee 33-38 | event# 39-41 + letter 42 | seed_conv 44-50 course 51 |
        seed_entered 53-59 course 60 | points 61-68 | jd-points 69-76 | division 77-79 |
        scratched 80 | alternate 81 | mark 82 | exhibition 84 | two-per-lane 85 |
        qualifying-place 86-88 (TM: age 86-88 and 89-91) | evdiv 92-94 | relay-leg 95 (TM) |
        evtype 96 (T/S/D/O) | bonus 97
E2      round 3 (P/S/F; TM: P/I/F/S/T) | time 4-11 | course 12 | status 13 | dqcode 14-15 |
        exhibition 16 | heat 22-23 | lane 25-26 | place_in_heat 28-29 | place 31-33 |
        jd-place 34-36 | backup1 37-44 | backup2 45-52 | backup3 53-60 |
        points×10 61-63 (TM) | pad 66-73 | watch 75-82 | reaction 83-87 |
        date 88-95 (MMDDYYYY) | adjusted 96 | dq-official 99-100 | jd-heat-place 121-123
F1      team 3-7 | letter 8 | relay-age 10-12 | gender 13 | evgender 14 | evsex 15 |
        dist 19-21 | stroke 22 (A/E, rarely B/C/D) | 23-84 and 92-97 as E1 | legs 85 |
        letter-in-event 98
F2      3-63 and 66-82 as E2 | dqcode2 64-65 | leadoff 83-87 | exchanges 88-102 (3×5) |
        date 103-110 (MMDDYYYY) | adjusted 111 | dq-official 114-115 | jd-heat-place 121-123
F3      up to 8×13-char slots from col 3: [sex(1) num(5) last5(5) round(1) leg(1)]
G1      11×11-char blocks from col 3: [round(1) counter(2, wraps at 100; not in TM) cumtime(8)]
H1/H2   code 3-4 | text 5-128
all     time fields = total seconds (decimal, no colon); checksum 129-130 (over bytes)
```

---

## 11. Validation and Compatibility

### Coverage
Every column that is filled in the 3,259 Pacific and Michigan results files (15.9 million records) is documented on this page. The one exception is a single `D1` row whose end is shifted by a character.

### Database Cross-Validation
250 Meet Manager exports were compared with the database of the same meet, matching rows by athlete and event number: 498,609 individual and 11,346 relay results, from Meet Manager 2.0 to 6.0. Where they differ, the database was mostly edited after the export:

| Record | Columns compared | Agreement |
|---|---|---|
| `B1`, `B2` | Dates, altitude, ID format, class, style, surcharge | 100% |
| `C1`–`C3` | Names, LSC, coaches, address, phones, email, division, region, alternate abbreviation | 92–100% |
| `D1` | Names, initial, member ID, competitor number, age, grade, status, citizenship | 99.7–100% |
| `E1` | Event status, fee, seeds, points, divisions, scratched, event type, bonus | Over 99.99% |
| `E2` | Status, DQ code, exhibition, heat, lane, places, backups, pad, watch, reaction | Over 99.98% |

The round letters of the Team Manager exports were checked the same way. `T` is in an event marked as a time trial in all 4,810 cases, `S` in a swim-off event in all 133, and the time of an `I` is the semi-final time in all 41.

### Field Cross-Validation
Individual results in the paired Pacific files were matched by member ID, event number, and distance: 3,291,438 results, 99.1% of those in the `.hy3` files. Agreement with SDIF:

| Field | Agreement |
|---|---|
| Result time | All but 1 of 3,039,906 timed swims |
| Course, heat, lane, sex, citizenship | 100% |
| As-entered seed time | Over 99.999% |
| As-entered seed course | 99.98% |
| Age | Over 99.999% |
| Place | 99.999% (finals), 99.80% (prelims) |
| Swim date | 100% (prelims), 99.59% (finals) |
| Points | 99.997%. Nearly all the rest are thirds, which SDIF cuts to two decimals |
| Result status | 100%, except exhibition swims, which SDIF can't mark |
| Split distances | 99.65% of swims |

The Michigan pairs agree about as well, comparing what `read_hy3` and `read_cl2` return:

| Field | Meet Manager (1,452,173 swims) | Team Manager (865,203 swims) |
|---|---|---|
| Round | 100% | 100% |
| Points | 99.997% | 99.82%. The rest are fractions, which its SDIF cuts off |
| Place | 99.92% | 99.98% |
| Split distances | 99.51% | 99.95% |

The Team Manager column leaves out 5,327 time trials, which have no time in SDIF.

Crucial structural differences between `.hy3` and SDIF (`.cl2`) files include:

1. **DQ Times:** `.hy3` usually retains the actual swum time for disqualified swims, while SDIF nulls the result time.
2. **Seed Times:** `.hy3` holds both the original as-entered seed time and a meet-course converted time, whereas SDIF only stores the original as-entered seed.
3. **Names:** `.hy3` fields are wider and retain full names that SDIF frequently truncates.
4. **Splits:** `.hy3` numbers the splits and writes `0.00` for one that wasn't recorded. SDIF states their distance and leaves a blank.
5. **Rounds:** `.hy3` keeps semi-finals and time trials, which SDIF omits.

### What `read_hy3` leaves out
These are not read:

- **Meet:** report headings, meet type, class, and style, ID format, surcharge, and course rule
- **Team:** short name, coaches, division, region, addresses, and phone numbers
- **Athlete:** competitor number, status, group, and division
- **Entry:** event status, fee, divisions, qualifying place, and the alternate, special-mark, and bonus flags. Event type is only used to tell swim-offs apart
- **Result:** place in heat, judge's-decision places, touch-pad and manual watch times, individual reaction time, time adjustment, second DQ code, and DQ official
- **Relay:** relay age and letter within the event

It also skips events with no [`Event`][tunas.event.Event]: diving, and distances such as 25- and 50-yard relays or 450-yard relays.
