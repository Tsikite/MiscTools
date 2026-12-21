"""Pure calculations. Unknown consumption is never filled with zero."""

from __future__ import annotations

from datetime import date

import numpy as np
import pandas as pd

from electricity_analysis.data import SERIES, DataError, Dataset

FREQUENCIES = ["15 min", "Hour", "Day", "Week", "Month", "Year"]
INTRADAY_MINUTES = {"15 min": 15, "Hour": 60}
SHIFT_PERIODS = ["Day", "Week", "Month", "Year"]
COMPARISON_RESOLUTIONS = ["15 min", "Hour", "Day", "Month"]
WEEKDAYS = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]


def intervals(
    dataset: Dataset, meters: list[str], reading_type: str, *, combined: bool = False
) -> pd.DataFrame:
    frame = dataset.readings.loc[
        dataset.readings["meter_id"].isin(meters)
        & dataset.readings["reading_type"].eq(reading_type)
    ].copy()
    if frame.empty:
        raise DataError("No readings for the selected meters and reading type.")
    quality = dataset.quality[SERIES + ["cadence_minutes"]]
    frame = frame.merge(quality, on=SERIES, validate="many_to_one")
    frame["series"] = frame["meter_id"] + " (" + frame["reading_type"] + ")"
    frame["interval_complete"] = frame["cadence_minutes"].notna()
    frame["average_kw"] = frame["energy_kwh"] * 60 / frame["cadence_minutes"]
    if not combined:
        return frame.sort_values(["series", "timestamp"]).reset_index(drop=True)
    if set(frame["meter_id"]) != set(meters):
        raise DataError("Every selected meter must have readings of the selected type to combine.")
    cadences = frame["cadence_minutes"].drop_duplicates()
    if len(cadences) != 1 or cadences.isna().any():
        raise DataError(
            "Combined mode requires the same validated cadence on every selected meter."
        )
    grouped = frame.groupby("timestamp", sort=True)
    combined_frame = grouped.agg(
        energy_kwh=("energy_kwh", "sum"),
        contributors=("meter_id", "nunique"),
    ).reset_index()
    combined_frame.loc[combined_frame["contributors"].ne(len(meters)), "energy_kwh"] = np.nan
    combined_frame["series"] = "Combined (" + ", ".join(sorted(meters)) + ")"
    combined_frame["reading_type"] = reading_type
    combined_frame["cadence_minutes"] = float(cadences.iloc[0])
    combined_frame["expected_contributors"] = len(meters)
    combined_frame["interval_complete"] = combined_frame["contributors"].eq(len(meters))
    combined_frame["average_kw"] = (
        combined_frame["energy_kwh"] * 60 / combined_frame["cadence_minutes"]
    )
    return combined_frame


def date_bounds(start: date, end: date) -> tuple[pd.Timestamp, pd.Timestamp]:
    left, right = pd.Timestamp(start).normalize(), pd.Timestamp(end).normalize()
    if right < left:
        raise ValueError("The end date must not precede the start date.")
    return left, right + pd.Timedelta(days=1)


def select_range(frame: pd.DataFrame, start: date, end: date) -> pd.DataFrame:
    left, stop = date_bounds(start, end)
    return frame.loc[frame["timestamp"].ge(left) & frame["timestamp"].lt(stop)].copy()


def _bucket_start(value: pd.Timestamp, frequency: str, week_start: int) -> pd.Timestamp:
    if frequency in INTRADAY_MINUTES:
        return value.floor(f"{INTRADAY_MINUTES[frequency]}min")
    day = value.normalize()
    if frequency == "Day":
        return day
    if frequency == "Week":
        return day - pd.Timedelta(days=(day.day_of_week - week_start) % 7)
    if frequency == "Month":
        return day.replace(day=1)
    if frequency == "Year":
        return day.replace(month=1, day=1)
    raise ValueError(f"Unknown aggregation: {frequency}")


def _next_bucket(
    value: pd.Timestamp | pd.DatetimeIndex, frequency: str
) -> pd.Timestamp | pd.DatetimeIndex:
    if frequency in INTRADAY_MINUTES:
        return value + pd.Timedelta(minutes=INTRADAY_MINUTES[frequency])
    if frequency == "Day":
        return value + pd.Timedelta(days=1)
    if frequency == "Week":
        return value + pd.Timedelta(days=7)
    if frequency == "Month":
        return value + pd.offsets.MonthBegin(1)
    return value + pd.offsets.YearBegin(1)


def aggregate(
    frame: pd.DataFrame,
    start: date,
    end: date,
    frequency: str = "Day",
    week_start: int = 6,
) -> pd.DataFrame:
    """Include empty calendar buckets and report both full and selected coverage."""
    left, stop = date_bounds(start, end)
    if frequency not in FREQUENCIES or week_start not in range(7):
        raise ValueError("Invalid calendar aggregation settings.")
    selected = select_range(frame, start, end)
    if frequency == "Week":
        selected["bucket_start"] = selected["timestamp"].dt.normalize() - pd.to_timedelta(
            (selected["timestamp"].dt.day_of_week - week_start) % 7, unit="D"
        )
    elif frequency in INTRADAY_MINUTES:
        selected["bucket_start"] = selected["timestamp"].dt.floor(
            f"{INTRADAY_MINUTES[frequency]}min"
        )
    else:
        periods = {"Day": "D", "Month": "M", "Year": "Y"}[frequency]
        selected["bucket_start"] = selected["timestamp"].dt.to_period(periods).dt.start_time
    buckets = pd.date_range(
        _bucket_start(left, frequency, week_start),
        _bucket_start(stop - pd.Timedelta(microseconds=1), frequency, week_start),
        freq={
            "15 min": "15min",
            "Hour": "h",
            "Day": "D",
            "Week": "7D",
            "Month": "MS",
            "Year": "YS",
        }[frequency],
        name="bucket_start",
    )
    bucket_ends = _next_bucket(buckets, frequency)
    clipped_left = buckets.where(buckets >= left, left)
    clipped_end = bucket_ends.where(bucket_ends <= stop, stop)
    full_minutes = (bucket_ends - buckets).total_seconds() / 60
    selected_minutes = (clipped_end - clipped_left).total_seconds() / 60
    results = []
    for label, series_frame in frame.groupby("series", sort=True):
        cadence = series_frame["cadence_minutes"].iloc[0]
        known_cadence = pd.notna(cadence)
        bucket_minutes = INTRADAY_MINUTES.get(frequency)
        if known_cadence and bucket_minutes is not None and bucket_minutes % cadence != 0:
            bucket_label = "15-minute" if frequency == "15 min" else "hourly"
            duration = "15 minutes" if frequency == "15 min" else "one hour"
            raise DataError(
                f"{bucket_label.capitalize()} aggregation requires source intervals "
                f"that divide {duration}. {label} has {cadence:g}-minute intervals; "
                f"no {bucket_label} split is guessed."
            )
        grouped = selected.loc[selected["series"].eq(label)].groupby("bucket_start")
        table = pd.DataFrame(
            {
                "observed_kwh": grouped["energy_kwh"].sum(min_count=1),
                "observed_intervals": grouped["energy_kwh"].count(),
                "covered_intervals": grouped["interval_complete"].sum(),
            }
        ).reindex(buckets)
        for column in ["observed_intervals", "covered_intervals"]:
            table[column] = table[column].fillna(0).astype(int)
        table["series"] = label
        table["bucket_end_exclusive"] = bucket_ends
        table["expected_intervals"] = full_minutes / cadence if known_cadence else np.nan
        table["selected_expected_intervals"] = (
            selected_minutes / cadence if known_cadence else np.nan
        )
        table["coverage_pct"] = table["covered_intervals"] / table["expected_intervals"] * 100
        table["selection_coverage_pct"] = (
            table["covered_intervals"] / table["selected_expected_intervals"] * 100
        )
        table["partial_period"] = (
            (not known_cadence)
            | table["covered_intervals"].lt(table["expected_intervals"])
            | (buckets != clipped_left)
            | (bucket_ends != clipped_end)
        )
        results.append(table.reset_index())
    return pd.concat(results, ignore_index=True)


def period_summary(
    frame: pd.DataFrame, start: date, end: date, weekdays: set[int] | None = None
) -> pd.DataFrame:
    daily = aggregate(frame, start, end)
    if weekdays is not None:
        daily = daily.loc[daily["bucket_start"].dt.day_of_week.isin(weekdays)]
    records = []
    for label in sorted(frame["series"].unique()):
        group = daily.loc[daily["series"].eq(label)]
        complete = group.loc[~group["partial_period"]]
        expected = group["expected_intervals"].sum(min_count=1)
        records.append(
            {
                "series": label,
                "observed_kwh": group["observed_kwh"].sum(min_count=1),
                "observed_days": int(group["observed_intervals"].gt(0).sum()),
                "eligible_days": len(group),
                "complete_days": len(complete),
                "avg_complete_day_kwh": complete["observed_kwh"].mean(),
                "coverage_pct": group["covered_intervals"].sum() / expected * 100
                if expected > 0
                else np.nan,
            }
        )
    return pd.DataFrame(records)


def shifted_period(start: date, end: date, period: str) -> tuple[date, date, str]:
    """Move both inclusive endpoints back by one calendar unit."""
    left, _ = date_bounds(start, end)
    offsets = {
        "Day": pd.DateOffset(days=1),
        "Week": pd.DateOffset(weeks=1),
        "Month": pd.DateOffset(months=1),
        "Year": pd.DateOffset(years=1),
    }
    if period not in offsets:
        raise ValueError("Unsupported interval shift.")
    old_start = left - offsets[period]
    old_end = pd.Timestamp(end) - offsets[period]
    adjusted = old_start.day != start.day or old_end.day != end.day
    if period == "Year" and adjusted:
        note = "Leap-day endpoint adjusted to 28 February in the reference year."
    elif period == "Month" and adjusted:
        note = (
            "A day-of-month does not exist in the earlier month; "
            "that endpoint was adjusted to the month's last day."
        )
    else:
        note = ""
    return old_start.date(), old_end.date(), note


def reference_period(start: date, end: date, mode: str) -> tuple[date, date, str]:
    left, stop = date_bounds(start, end)
    if mode == "Previous period":
        length = stop - left
        return (left - length).date(), (left - pd.Timedelta(days=1)).date(), ""
    if mode != "Previous year":
        raise ValueError("Unsupported reference period.")
    return shifted_period(start, end, "Year")


def compare_summaries(a: pd.DataFrame, b: pd.DataFrame) -> pd.DataFrame:
    result = a.merge(b, on="series", suffixes=("_a", "_b"), validate="one_to_one")
    result["change_kwh"] = result["observed_kwh_a"] - result["observed_kwh_b"]
    baseline = result["observed_kwh_b"].replace(0, np.nan)
    result["change_pct"] = result["change_kwh"] / baseline * 100
    average_baseline = result["avg_complete_day_kwh_b"].replace(0, np.nan)
    result["daily_average_change_pct"] = (
        (result["avg_complete_day_kwh_a"] - result["avg_complete_day_kwh_b"])
        / average_baseline
        * 100
    )
    return result


def hourly_profile(frame: pd.DataFrame) -> pd.DataFrame:
    data = frame.copy()
    data["weekday_number"] = data["timestamp"].dt.day_of_week
    data["hour"] = data["timestamp"].dt.hour
    result = (
        data.groupby(["series", "weekday_number", "hour"], sort=True)
        .agg(
            mean_interval_kwh=("energy_kwh", "mean"),
            mean_average_kw=("average_kw", "mean"),
            samples=("energy_kwh", "count"),
        )
        .reset_index()
    )
    result["weekday"] = result["weekday_number"].map(dict(enumerate(WEEKDAYS)))
    return result


def recurring_slots(
    frame: pd.DataFrame,
    high_quantile: float = 0.9,
    low_quantile: float = 0.1,
    min_days: int = 3,
    min_fraction: float = 0.3,
) -> pd.DataFrame:
    columns = [
        "series",
        "pattern",
        "weekday",
        "weekday_number",
        "time",
        "clock_minutes",
        "window_minutes",
        "qualifying_days",
        "eligible_days",
        "recurrence_pct",
        "typical_interval_kwh",
        "threshold_kwh",
    ]
    records = []
    for label, group in frame.groupby("series", sort=True):
        group = group.dropna(subset=["energy_kwh"]).copy()
        if group.empty or group["energy_kwh"].nunique() < 2:
            continue
        group["weekday_number"] = group["timestamp"].dt.day_of_week
        group["clock_minutes"] = group["timestamp"].dt.hour * 60 + group["timestamp"].dt.minute
        group["day"] = group["timestamp"].dt.date
        median = group["energy_kwh"].median()
        for pattern, quantile in [("High", high_quantile), ("Low", low_quantile)]:
            threshold = group["energy_kwh"].quantile(quantile)
            if pattern == "High":
                group["qualifies"] = group["energy_kwh"].ge(threshold) & group["energy_kwh"].gt(
                    median
                )
            else:
                group["qualifies"] = group["energy_kwh"].le(threshold) & group["energy_kwh"].lt(
                    median
                )
            stats = group.groupby(["weekday_number", "clock_minutes"]).agg(
                eligible_days=("day", "nunique"),
                qualifying_days=("qualifies", "sum"),
                typical_interval_kwh=("energy_kwh", "median"),
            )
            stats["fraction"] = stats["qualifying_days"] / stats["eligible_days"]
            stats = stats.loc[
                stats["qualifying_days"].ge(min_days) & stats["fraction"].ge(min_fraction)
            ]
            for (weekday, clock), row in stats.iterrows():
                records.append(
                    {
                        "series": label,
                        "pattern": pattern,
                        "weekday": WEEKDAYS[weekday],
                        "weekday_number": weekday,
                        "time": f"{clock // 60:02d}:{clock % 60:02d}",
                        "clock_minutes": clock,
                        "window_minutes": group["cadence_minutes"].iloc[0],
                        "qualifying_days": int(row["qualifying_days"]),
                        "eligible_days": int(row["eligible_days"]),
                        "recurrence_pct": row["fraction"] * 100,
                        "typical_interval_kwh": row["typical_interval_kwh"],
                        "threshold_kwh": threshold,
                    }
                )
    return pd.DataFrame(records, columns=columns)


def anomalies(
    frame: pd.DataFrame, sensitivity: float = 4.0, minimum_samples: int = 4
) -> pd.DataFrame:
    data = frame.dropna(subset=["energy_kwh"]).copy()
    data["weekday_number"] = data["timestamp"].dt.day_of_week
    data["clock_minutes"] = data["timestamp"].dt.hour * 60 + data["timestamp"].dt.minute
    keys = ["series", "weekday_number", "clock_minutes"]
    grouped = data.groupby(keys)["energy_kwh"]
    data["baseline_kwh"] = grouped.transform("median")
    data["baseline_samples"] = grouped.transform("count")
    data["deviation_kwh"] = data["energy_kwh"] - data["baseline_kwh"]
    data["absolute_deviation"] = data["deviation_kwh"].abs()
    data["mad_kwh"] = data.groupby(keys)["absolute_deviation"].transform("median")
    scale = data["mad_kwh"] * 1.4826
    data["robust_score"] = data["absolute_deviation"] / scale.replace(0, np.nan)
    zero_dispersion = scale.eq(0) & data["absolute_deviation"].gt(1e-9)
    flagged = data["baseline_samples"].ge(minimum_samples) & (
        data["robust_score"].gt(sensitivity) | zero_dispersion
    )
    result = data.loc[flagged].copy()
    result["direction"] = np.where(result["deviation_kwh"].gt(0), "High", "Low")
    result["reason"] = np.where(
        result["mad_kwh"].eq(0),
        "Departure from constant seasonal baseline",
        "Robust seasonal score",
    )
    return result


def zero_runs(frame: pd.DataFrame, minimum_minutes: float = 30) -> pd.DataFrame:
    columns = ["series", "start", "end_exclusive", "duration_minutes", "intervals"]
    records = []
    for label, group in frame.groupby("series", sort=True):
        cadence = group["cadence_minutes"].iloc[0]
        if pd.isna(cadence):
            continue
        group = group.sort_values("timestamp").copy()
        zeros = group["energy_kwh"].eq(0)
        adjacent = group["timestamp"].diff().eq(pd.Timedelta(minutes=cadence))
        group["run"] = (~zeros | ~zeros.shift(fill_value=False) | ~adjacent).cumsum()
        for _, run in group.loc[zeros].groupby("run"):
            duration = len(run) * cadence
            if duration >= minimum_minutes:
                records.append(
                    {
                        "series": label,
                        "start": run["timestamp"].iloc[0],
                        "end_exclusive": run["timestamp"].iloc[-1] + pd.Timedelta(minutes=cadence),
                        "duration_minutes": duration,
                        "intervals": len(run),
                    }
                )
    return pd.DataFrame(records, columns=columns)


def baseload_overnight(
    frame: pd.DataFrame, start_hour: int = 22, end_hour: int = 6, quantile: float = 0.1
) -> pd.DataFrame:
    if not 0 <= start_hour <= 23 or not 0 <= end_hour <= 23 or start_hour == end_hour:
        raise ValueError("Choose different overnight start/end hours, from 0 to 23.")
    records = []
    for label, group in frame.groupby("series", sort=True):
        hours = group["timestamp"].dt.hour
        if start_hour > end_hour:
            night = hours.ge(start_hour) | hours.lt(end_hour)
        else:
            night = hours.ge(start_hour) & hours.lt(end_hour)
        total = group["energy_kwh"].sum(min_count=1)
        night_energy = group.loc[night, "energy_kwh"].sum(min_count=1)
        records.append(
            {
                "series": label,
                "baseload_kw": group["average_kw"].quantile(quantile),
                "baseload_percentile": quantile * 100,
                "overnight_kwh": night_energy,
                "observed_kwh": total,
                "overnight_share_pct": night_energy / total * 100 if total > 0 else np.nan,
                "overnight_start_hour": start_hour,
                "overnight_end_hour_exclusive": end_hour,
            }
        )
    return pd.DataFrame(records)


def load_duration(frame: pd.DataFrame) -> pd.DataFrame:
    result = []
    for label, group in frame.groupby("series", sort=True):
        ordered = group.dropna(subset=["average_kw"]).sort_values("average_kw", ascending=False)
        if ordered.empty:
            continue
        result.append(
            pd.DataFrame(
                {
                    "series": label,
                    "average_kw": ordered["average_kw"].to_numpy(),
                    "exceedance_pct": np.arange(1, len(ordered) + 1) / len(ordered) * 100,
                    "observed_hours": ordered["cadence_minutes"].cumsum().to_numpy() / 60,
                }
            )
        )
    if not result:
        return pd.DataFrame(columns=["series", "average_kw", "exceedance_pct", "observed_hours"])
    return pd.concat(result, ignore_index=True)


def estimate_cost(energy: pd.Series, price_per_kwh: float) -> pd.Series:
    if not np.isfinite(price_per_kwh) or price_per_kwh < 0:
        raise ValueError("The flat price must be finite and nonnegative.")
    return energy * price_per_kwh
