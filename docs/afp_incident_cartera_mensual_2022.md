# Incident: export errors inside `cartera_mensual_2022.csv`

Status: **rows discarded, possible data gap between 2022-10-28 and 2022-11-30 to be verified against another source.**
Written: 2026-11-05. Applies to `consolidado_afp.parquet` v. 18,995,522 rows.

## 1. Summary

`chistAFP_2016_2026/cartera_mensual_2022.csv` contains **20 lines of error text** written by the program that exported the file, in the middle of the data (lines **317567–317586**). They are database connection errors, not data. The consolidation now **discards these 20 lines** and records them in the report.

Because the exporter was failing at that moment, some real rows around that point may never have been written to the file. **This has not been verified.** It must be checked against another source (see section 5).

## 2. What the discarded lines are

| Count | Text |
|---|---|
| 16 | `Error en conexion` |
| 4 | `dsn debe ser de la forma: pgsql://usuario:password@hosts/nombreBD\|port status=1` |

- None of the 20 lines contains the `;` separator, so they are not truncated data rows.
- They occupy 20 consecutive lines: 317567–317586 (header = line 1). The line numbers recorded in the report are approximate if the reader skipped blank lines, but in this file they matched the raw file exactly.
- The second message is a DSN-format error from the exporter (a template string, not a real credential).
- They were found because the consolidated parquet had exactly 20 rows with a null date; every one is in this block. No other line in the 31 source files failed date parsing.

## 3. Where the possible gap is

Rows in this file are ordered by date, then by fund (A to E), then by instrument type, with AFPs interleaved. The error block sits exactly at a month boundary:

| | Line | Date | AFP | Fund | Instrument type |
|---|---|---|---|---|---|
| Last row **before** the errors | 317566 | 2022-10-28 | cap | E | YSET |
| First row **after** the errors | 317587 | 2022-11-30 | cup | A | BTU |

Since the end of October is fund E and the start of November is fund A, any lost rows would be:

- **the tail of 2022-10-28**, last part of fund E (instrument types sorting after `YSET`), and/or
- **the head of 2022-11-30**, first part of fund A (instrument types sorting before `BTU`/`BTP`).

How many rows, if any, is unknown.

## 4. Evidence that the loss, if any, is small

Checks on the consolidated data (counts only):

- All 12 months of 2022 are present, and every month has all **35 AFP × fund combinations**.
- Rows per month are smooth (Oct 33,219; Nov 32,938; Sep 33,210; Dec 33,199).
- Fund E has the same set of 56 instrument types in Sep, Oct and Nov; the 3 types absent in all three months appear in Dec only.
- Fund A: `BFI`, `CDPE` and `KDPE` are missing in Sep, Oct and Nov alike. `TBE` is present in Sep and absent from Oct on, which is unrelated to the gap (it is also absent in Dec).
- Row counts per AFP and fund show no abnormal drop at Oct or Nov (largest moves are about 3 to 4 %, in line with normal month-to-month change).

Limits: a handful of lost rows would not show up in these totals.

## 5. What to verify with another source

1. For **2022-10-28**, fund **E**: compare the number of rows, and the total `inversion`, per AFP and instrument type against the other source. Look especially at instrument types sorting after `YSET`.
2. For **2022-11-30**, fund **A**: same comparison, especially instrument types sorting before `BTU`/`BTP`.
3. If the other source has per-date and per-fund totals, compare them with the parquet:
   ```python
   import pyarrow.parquet as pq
   t = pq.read_table("/mnt/data/projects/AfpAnalisis/output/consolidado_afp.parquet",
                     columns=["fecha", "tipo_de_fondo", "afp", "inversion"])
   # group by fecha / tipo_de_fondo / afp and sum "inversion"
   ```
4. If rows are missing, recover them from the other source and append them (or fix the source file). Do **not** edit the original CSV; it must stay untouched.

## 6. What changed in the code

- `afp_consolidate/consolidate.py`: rows with no parseable date **and** every other column empty are dropped while reading chunks. Each one is recorded in the report with `approx_line` and `text`.
- The JSON report has, for every file, `dropped_rows` (`count`, `reason`, `rows`) and a top-level `dropped_rows_total`.
- `afp_consolidate/cli.py`: prints `WARNING: dropped N non-data rows (approx. lines X..Y)` for any file where rows were dropped.
- Test added: `test_non_data_lines_are_dropped_and_logged` (59 tests pass).

## 7. Verification of the re-run

- Rows written: **18,995,522** (previous run 18,995,542, minus the 20 discarded lines).
- `dropped_rows_total` in the report: **20**, all in `chistAFP_2016_2026/cartera_mensual_2022.csv`.
- Null dates in the parquet: **0**.

Where to find the details afterwards:

- Report: `/mnt/data/projects/AfpAnalisis/output/consolidado_afp.parquet.report.json` (`dropped_rows` under the 2022 file).
- Inspect the lines in the source: `python3 show_line.py chistAFP_2016_2026/cartera_mensual_2022.csv 317567 --context 19`

## 8. Suggested follow-up

Report to whoever produces these files that the exporter wrote connection errors into the CSV and may have lost rows around 2022-10-28 / 2022-11-30.
