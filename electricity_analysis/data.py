"""Validate exported interval-energy files without altering their contents."""

from __future__ import annotations

import csv
import io
from collections.abc import Sequence
from dataclasses import dataclass

import numpy as np
import pandas as pd

HEADERS = {
    "קוד ומספר מונה": "meter_id",
    "סוג מונה": "reading_type",
    "תאריך": "date",
    "מועד תחילת הפעימה": "time",
    'צריכה/ייצור בקוט"ש': "energy_kwh",
}
READING_TYPES = {
    "צריכה": "consumption",
    "ייצור": "production",
    "consumption": "consumption",
    "production": "production",
}
IDENTITY = ["meter_id", "reading_type", "timestamp"]
SERIES = ["meter_id", "reading_type"]


class DataError(ValueError):
    """An import cannot safely be used for analysis."""


@dataclass
class Dataset:
    readings: pd.DataFrame
    quality: pd.DataFrame
    duplicate_count: int
    sources: tuple[str, ...]


def _row_error(frame: pd.DataFrame, mask: pd.Series, message: str) -> None:
    if mask.any():
        examples = frame.loc[mask, ["source_file", "source_row"]].head(5)
        references = ", ".join(
            f"{row.source_file}: row {row.source_row}" for row in examples.itertuples(index=False)
        )
        raise DataError(f"{message} ({int(mask.sum())} rows). Examples: {references}.")


def parse_csv(content: bytes, source: str) -> pd.DataFrame:
    """Read the Hebrew utility export; source row references survive normalization."""
    try:
        text = content.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise DataError(f"{source}: expected a UTF-8 CSV export.") from exc
    reader = csv.reader(io.StringIO(text, newline=""), strict=True)
    records = []
    try:
        header = next(reader, None)
        if header is None:
            raise DataError(f"{source}: the file is empty.")
        header = [value.strip() for value in header]
        if len(header) != len(HEADERS) or set(header) != set(HEADERS):
            raise DataError(
                f"{source}: unsupported columns. Expected the five Hebrew utility-export "
                "headers: meter, type, date, interval start, and kWh."
            )
        for row in reader:
            if len(row) != len(header):
                raise DataError(
                    f"{source}: row {reader.line_num} has {len(row)} columns; expected 5."
                )
            records.append([value.strip() for value in row] + [reader.line_num])
    except csv.Error as exc:
        raise DataError(f"{source}: invalid CSV near row {reader.line_num}: {exc}.") from exc
    if not records:
        raise DataError(f"{source}: no readings below the header.")
    frame = pd.DataFrame(records, columns=[HEADERS[h] for h in header] + ["source_row"])
    frame["source_file"] = source
    _row_error(frame, frame["meter_id"].eq(""), "Missing meter identifier")
    frame["reading_type"] = frame["reading_type"].map(READING_TYPES)
    _row_error(frame, frame["reading_type"].isna(), "Unsupported reading type")
    valid_format = frame["date"].str.fullmatch(r"\d{2}/\d{2}/\d{4}") & frame["time"].str.fullmatch(
        r"\d{1,2}:\d{2}"
    )
    frame["timestamp"] = pd.to_datetime(
        frame["date"] + " " + frame["time"], format="%d/%m/%Y %H:%M", errors="coerce"
    )
    _row_error(frame, ~valid_format | frame["timestamp"].isna(), "Invalid day-first date or time")
    frame["energy_kwh"] = pd.to_numeric(frame["energy_kwh"], errors="coerce")
    _row_error(frame, ~np.isfinite(frame["energy_kwh"]), "Energy must be a finite number")
    _row_error(frame, frame["energy_kwh"].lt(0), "Negative interval energy is not supported")
    return frame[IDENTITY + ["energy_kwh", "source_file", "source_row"]]


def infer_cadence(timestamps: pd.Series) -> float | None:
    """Infer a supported fixed clock grid, allowing gaps but not guessed durations."""
    times = timestamps.sort_values().drop_duplicates()
    if len(times) < 4:
        return None
    differences = times.diff().dropna().dt.total_seconds().div(60)
    modes = differences.mode()
    if len(modes) != 1:
        return None
    minutes = float(modes.iloc[0])
    if minutes <= 0 or 1440 % minutes != 0:
        return None
    if differences.eq(minutes).mean() < 0.5:
        return None
    offsets = (times - times.dt.normalize()).dt.total_seconds().div(60)
    if not offsets.mod(minutes).eq(0).all() or not differences.mod(minutes).eq(0).all():
        return None
    return minutes


def quality_report(readings: pd.DataFrame) -> pd.DataFrame:
    records = []
    for (meter, kind), group in readings.groupby(SERIES, sort=True):
        times = group["timestamp"].sort_values()
        cadence = infer_cadence(times)
        start, end = times.iloc[0], times.iloc[-1]
        calendar_days = (end.normalize() - start.normalize()).days + 1
        expected = calendar_days * 1440 / cadence if cadence is not None else np.nan
        if cadence is not None:
            counts = times.groupby(times.dt.normalize()).size()
            complete_days = int(counts.eq(1440 / cadence).sum())
            internal_expected = int((end - start).total_seconds() / (cadence * 60)) + 1
            missing = internal_expected - len(times)
            status = "gaps" if missing else "regular"
        else:
            complete_days, missing, status = np.nan, np.nan, "ambiguous cadence"
        records.append(
            {
                "meter_id": meter,
                "reading_type": kind,
                "start": start,
                "end": end,
                "readings": len(group),
                "cadence_minutes": cadence,
                "cadence_status": status,
                "missing_internal_intervals": missing,
                "calendar_days": calendar_days,
                "complete_days": complete_days,
                "coverage_pct": len(group) / expected * 100 if expected > 0 else np.nan,
                "zero_readings": int(group["energy_kwh"].eq(0).sum()),
                "negative_readings": int(group["energy_kwh"].lt(0).sum()),
                "observed_kwh": group["energy_kwh"].sum(),
            }
        )
    return pd.DataFrame(records)


def load_dataset(files: Sequence[tuple[str, bytes]]) -> Dataset:
    if not files:
        raise DataError("Select at least one local CSV or upload an export.")
    frame = pd.concat([parse_csv(content, name) for name, content in files], ignore_index=True)
    duplicates = frame.duplicated(IDENTITY, keep=False)
    repeated = frame.loc[duplicates]
    if not repeated.empty:
        conflicts = repeated.groupby(IDENTITY)["energy_kwh"].nunique().gt(1)
        if conflicts.any():
            identities = conflicts.loc[conflicts].reset_index()[IDENTITY].head(3)
            examples = repeated.merge(identities, on=IDENTITY).head(6)
            details = "; ".join(
                f"{r.source_file}: row {r.source_row}, meter {r.meter_id}, "
                f"{r.timestamp}, {r.energy_kwh:g} kWh"
                for r in examples.itertuples(index=False)
            )
            raise DataError(f"Conflicting readings; import rejected. {details}")
    duplicate_count = int(frame.duplicated(IDENTITY).sum())
    frame = frame.drop_duplicates(IDENTITY).sort_values(IDENTITY).reset_index(drop=True)
    return Dataset(
        frame,
        quality_report(frame),
        duplicate_count,
        tuple(name for name, _ in files),
    )
