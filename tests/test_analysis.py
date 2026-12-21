from datetime import date

import numpy as np
import pandas as pd
import pytest

from electricity_analysis.analysis import (
    aggregate,
    anomalies,
    baseload_overnight,
    compare_summaries,
    estimate_cost,
    hourly_profile,
    intervals,
    load_duration,
    period_summary,
    recurring_slots,
    reference_period,
    select_range,
    shifted_period,
    zero_runs,
)
from electricity_analysis.data import DataError, load_dataset


def test_units_inclusive_dates_and_zero_days(dataset_for):
    dataset = dataset_for(meters={"A": 0.0})
    frame = intervals(dataset, ["A"], "consumption")
    assert frame["average_kw"].eq(0).all()
    assert len(select_range(frame, date(2025, 1, 1), date(2025, 1, 1))) == 96
    daily = aggregate(frame, date(2025, 1, 1), date(2025, 1, 2))
    assert daily["observed_kwh"].tolist() == [0.0, 0.0]
    assert daily["coverage_pct"].tolist() == [100.0, 100.0]
    assert not daily["partial_period"].any()


def test_quarter_hour_energy_is_average_kw(dataset_for):
    frame = intervals(dataset_for(meters={"A": 1.5}), ["A"], "consumption")
    assert frame["average_kw"].eq(6).all()
    curve = load_duration(frame)
    assert curve.iloc[-1]["exceedance_pct"] == 100
    assert curve.iloc[-1]["observed_hours"] == 48


def test_hourly_sums_keep_missing_partial_and_zero_hours_distinct(dataset_for):
    missing = {("A", t) for t in pd.date_range("2025-01-01 01:00", periods=4, freq="15min")}
    missing.add(("A", pd.Timestamp("2025-01-01 02:15")))
    zeros = {("A", t): 0 for t in pd.date_range("2025-01-01 03:00", periods=4, freq="15min")}
    frame = intervals(
        dataset_for(days=1, meters={"A": 1.5}, missing=missing, overrides=zeros),
        ["A"],
        "consumption",
    )
    table = aggregate(frame, date(2025, 1, 1), date(2025, 1, 1), "Hour")
    assert len(table) == 24
    assert table.iloc[0]["observed_kwh"] == 6
    assert table.iloc[0]["bucket_end_exclusive"] == pd.Timestamp("2025-01-01 01:00")
    assert np.isnan(table.iloc[1]["observed_kwh"])
    assert table.iloc[1]["coverage_pct"] == 0
    assert table.iloc[2]["observed_kwh"] == 4.5
    assert table.iloc[2]["coverage_pct"] == 75
    assert table.iloc[2]["partial_period"]
    assert table.iloc[3]["observed_kwh"] == 0
    assert table.iloc[3]["coverage_pct"] == 100
    assert not table.iloc[3]["partial_period"]
    assert table["observed_kwh"].sum() == frame["energy_kwh"].sum()
    assert table.iloc[-1]["bucket_end_exclusive"] == pd.Timestamp("2025-01-02")


def test_hourly_aggregation_cannot_split_long_source_intervals(csv_content):
    rows = [("A", "consumption", "01/01/2025", f"{hour}:00", 2) for hour in range(0, 24, 2)]
    dataset = load_dataset([("two-hour.csv", csv_content(rows))])
    frame = intervals(dataset, ["A"], "consumption")
    with pytest.raises(DataError, match="no hourly split is guessed"):
        aggregate(frame, date(2025, 1, 1), date(2025, 1, 1), "Hour")


def test_fifteen_minute_buckets_preserve_readings_missing_values_and_zeros(dataset_for):
    frame = intervals(
        dataset_for(
            days=1,
            meters={"A": 1.5},
            missing={("A", pd.Timestamp("2025-01-01 00:15"))},
            overrides={("A", pd.Timestamp("2025-01-01 00:30")): 0},
        ),
        ["A"],
        "consumption",
    )
    table = aggregate(frame, date(2025, 1, 1), date(2025, 1, 1), "15 min")
    assert len(table) == 96
    assert table.iloc[0]["observed_kwh"] == 1.5
    assert table.iloc[0]["bucket_end_exclusive"] == pd.Timestamp("2025-01-01 00:15")
    assert np.isnan(table.iloc[1]["observed_kwh"])
    assert table.iloc[1]["coverage_pct"] == 0
    assert table.iloc[1]["partial_period"]
    assert table.iloc[2]["observed_kwh"] == 0
    assert table.iloc[2]["coverage_pct"] == 100
    assert not table.iloc[2]["partial_period"]
    assert table["expected_intervals"].eq(1).all()
    assert table["observed_kwh"].sum() == frame["energy_kwh"].sum()
    assert table.iloc[-1]["bucket_end_exclusive"] == pd.Timestamp("2025-01-02")


def test_fifteen_minute_buckets_sum_shorter_intervals_on_quarter_hour_boundaries(csv_content):
    rows = [
        ("A", "consumption", "01/01/2025", timestamp.strftime("%H:%M"), 1)
        for timestamp in pd.date_range("2025-01-01", periods=6, freq="5min")
    ]
    frame = intervals(load_dataset([("five-minute.csv", csv_content(rows))]), ["A"], "consumption")
    table = aggregate(frame, date(2025, 1, 1), date(2025, 1, 1), "15 min")
    assert table["observed_kwh"].iloc[:2].tolist() == [3, 3]
    assert table["coverage_pct"].iloc[:2].tolist() == [100, 100]
    assert table["observed_kwh"].iloc[2:].isna().all()


@pytest.mark.parametrize("cadence", [10, 30])
def test_fifteen_minute_aggregation_does_not_invent_splits(csv_content, cadence):
    rows = [
        ("A", "consumption", "01/01/2025", timestamp.strftime("%H:%M"), 2)
        for timestamp in pd.date_range("2025-01-01", periods=12, freq=f"{cadence}min")
    ]
    frame = intervals(load_dataset([("intervals.csv", csv_content(rows))]), ["A"], "consumption")
    with pytest.raises(DataError, match="no 15-minute split is guessed"):
        aggregate(frame, date(2025, 1, 1), date(2025, 1, 1), "15 min")


@pytest.mark.parametrize(
    ("frequency", "expected_start", "expected_end"),
    [
        ("Day", "2025-01-01", "2025-01-02"),
        ("Week", "2024-12-29", "2025-01-05"),
        ("Month", "2025-01-01", "2025-02-01"),
        ("Year", "2025-01-01", "2026-01-01"),
    ],
)
def test_calendar_buckets(dataset_for, frequency, expected_start, expected_end):
    frame = intervals(dataset_for(days=1), ["A"], "consumption")
    bucket = aggregate(frame, date(2025, 1, 1), date(2025, 1, 1), frequency).iloc[0]
    assert bucket["bucket_start"] == pd.Timestamp(expected_start)
    assert bucket["bucket_end_exclusive"] == pd.Timestamp(expected_end)
    assert bucket["observed_kwh"] == 96
    assert bucket["selection_coverage_pct"] == 100
    assert bool(bucket["partial_period"]) == (frequency != "Day")


def test_configurable_week_start_and_cross_year(dataset_for):
    frame = intervals(dataset_for(start="2024-12-29", days=8), ["A"], "consumption")
    sunday = aggregate(frame, date(2024, 12, 29), date(2025, 1, 5), "Week", 6)
    monday = aggregate(frame, date(2024, 12, 29), date(2025, 1, 5), "Week", 0)
    assert sunday["observed_kwh"].tolist() == [672, 96]
    assert monday["observed_kwh"].tolist() == [96, 672]
    assert sunday["partial_period"].tolist() == [False, True]


def test_unknown_day_not_zero_and_partial_daily_average_excluded(dataset_for):
    missing = {("A", t) for t in pd.date_range("2025-01-02", periods=96, freq="15min")}
    missing.add(("A", pd.Timestamp("2025-01-03 00:15")))
    frame = intervals(dataset_for(days=3, missing=missing), ["A"], "consumption")
    daily = aggregate(frame, date(2025, 1, 1), date(2025, 1, 3))
    assert np.isnan(daily.iloc[1]["observed_kwh"])
    summary = period_summary(frame, date(2025, 1, 1), date(2025, 1, 3)).iloc[0]
    assert summary["observed_kwh"] == 191
    assert summary["complete_days"] == 1
    assert summary["avg_complete_day_kwh"] == 96
    assert summary["coverage_pct"] == pytest.approx(191 / 288 * 100)


def test_combined_missing_contributor_is_unknown(dataset_for):
    dataset = dataset_for(
        meters={"A": 1, "B": 2}, missing={("B", pd.Timestamp("2025-01-01 00:00"))}
    )
    frame = intervals(dataset, ["A", "B"], "consumption", combined=True)
    assert np.isnan(frame.iloc[0]["energy_kwh"])
    assert not frame.iloc[0]["interval_complete"]
    assert frame.iloc[1]["energy_kwh"] == 3
    summary = period_summary(frame, date(2025, 1, 1), date(2025, 1, 2)).iloc[0]
    assert summary["observed_kwh"] == 191 * 3
    assert summary["complete_days"] == 1
    assert summary["avg_complete_day_kwh"] == 288


def test_combined_ambiguous_cadence_rejected(csv_content):
    dataset = load_dataset(
        [("small.csv", csv_content([("A", "consumption", "01/01/2025", "0:00", 1)]))]
    )
    separate = intervals(dataset, ["A"], "consumption")
    assert separate["average_kw"].isna().all()
    summary = period_summary(separate, date(2025, 1, 1), date(2025, 1, 1)).iloc[0]
    assert np.isnan(summary["coverage_pct"])
    assert np.isnan(summary["avg_complete_day_kwh"])
    with pytest.raises(DataError, match="validated cadence"):
        intervals(dataset, ["A"], "consumption", combined=True)


def test_previous_period_and_leap_day_reference():
    start, end, note = reference_period(date(2025, 3, 5), date(2025, 3, 7), "Previous period")
    assert (start, end, note) == (date(2025, 3, 2), date(2025, 3, 4), "")
    start, end, note = reference_period(date(2024, 2, 29), date(2024, 3, 1), "Previous year")
    assert (start, end) == (date(2023, 2, 28), date(2023, 3, 1))
    assert "Leap-day" in note


@pytest.mark.parametrize(
    ("shift", "expected_start", "expected_end"),
    [
        ("Day", date(2025, 11, 2), date(2025, 11, 4)),
        ("Week", date(2025, 10, 27), date(2025, 10, 29)),
        ("Month", date(2025, 10, 3), date(2025, 10, 5)),
        ("Year", date(2024, 11, 3), date(2024, 11, 5)),
    ],
)
def test_interval_shift_moves_both_dates_by_one_unit(shift, expected_start, expected_end):
    start, end, note = shifted_period(date(2025, 11, 3), date(2025, 11, 5), shift)
    assert (start, end) == (expected_start, expected_end)
    assert note == ""


def test_calendar_shift_clamps_missing_month_and_leap_dates():
    start, end, note = shifted_period(date(2025, 3, 30), date(2025, 3, 31), "Month")
    assert (start, end) == (date(2025, 2, 28), date(2025, 2, 28))
    assert "month's last day" in note
    start, end, note = shifted_period(date(2024, 2, 28), date(2024, 2, 29), "Year")
    assert (start, end) == (date(2023, 2, 28), date(2023, 2, 28))
    assert "Leap-day" in note


def test_unsupported_shift_reports_an_error():
    with pytest.raises(ValueError, match="Unsupported interval shift"):
        shifted_period(date(2025, 1, 1), date(2025, 1, 2), "Hour")


def test_unequal_periods_daily_normalization(dataset_for):
    frame = intervals(dataset_for(days=3), ["A"], "consumption")
    a = period_summary(frame, date(2025, 1, 1), date(2025, 1, 1))
    b = period_summary(frame, date(2025, 1, 2), date(2025, 1, 3))
    comparison = compare_summaries(a, b).iloc[0]
    assert comparison["change_pct"] == -50
    assert comparison["daily_average_change_pct"] == 0
    assert comparison["complete_days_a"] == 1
    assert comparison["complete_days_b"] == 2


def test_zero_and_absent_reference_not_fabricated(dataset_for):
    frame = intervals(dataset_for(meters={"A": 0}), ["A"], "consumption")
    a = period_summary(frame, date(2025, 1, 1), date(2025, 1, 1))
    assert np.isnan(compare_summaries(a, a).iloc[0]["change_pct"])
    missing = period_summary(frame, date(2024, 1, 1), date(2024, 1, 1))
    assert np.isnan(missing.iloc[0]["observed_kwh"])
    assert np.isnan(compare_summaries(a, missing).iloc[0]["change_pct"])


def test_weekend_averages_use_only_eligible_complete_days(dataset_for):
    frame = intervals(dataset_for(start="2025-01-05", days=7), ["A"], "consumption")
    weekend = period_summary(frame, date(2025, 1, 5), date(2025, 1, 11), {4, 5}).iloc[0]
    weekday = period_summary(frame, date(2025, 1, 5), date(2025, 1, 11), {0, 1, 2, 3, 6}).iloc[0]
    assert weekend["eligible_days"] == 2
    assert weekday["eligible_days"] == 5
    assert weekend["avg_complete_day_kwh"] == weekday["avg_complete_day_kwh"] == 96


def test_heatmap_is_mean_not_sum(dataset_for):
    frame = intervals(dataset_for(days=14), ["A"], "consumption")
    heatmap = hourly_profile(frame)
    assert len(heatmap) == 7 * 24
    assert heatmap["mean_interval_kwh"].eq(1).all()
    assert heatmap["mean_average_kw"].eq(4).all()
    assert heatmap["samples"].eq(8).all()


def test_recurring_peaks_count_distinct_eligible_days(dataset_for):
    times = pd.date_range("2025-01-01 18:00", periods=4, freq="7D")
    changes = {("A", t): 10 for t in times}
    missing = {("A", times[-1])}
    frame = intervals(
        dataset_for(days=28, overrides=changes, missing=missing), ["A"], "consumption"
    )
    patterns = recurring_slots(frame, min_days=3)
    peak = patterns.loc[patterns["pattern"].eq("High")].iloc[0]
    assert peak["qualifying_days"] == peak["eligible_days"] == 3
    assert peak["recurrence_pct"] == 100
    assert peak["window_minutes"] == 15
    assert peak["time"] == "18:00"


def test_constant_usage_has_no_recurring_peaks_or_anomalies(dataset_for):
    frame = intervals(dataset_for(days=28), ["A"], "consumption")
    assert recurring_slots(frame).empty
    assert anomalies(frame).empty


def test_anomaly_constant_baseline_and_insufficient_history(dataset_for):
    changed = pd.Timestamp("2025-01-22 12:00")
    frame = intervals(dataset_for(days=28, overrides={("A", changed): 9}), ["A"], "consumption")
    flags = anomalies(frame)
    assert flags["timestamp"].tolist() == [changed]
    assert flags.iloc[0]["baseline_kwh"] == 1
    assert "constant" in flags.iloc[0]["reason"]
    short = select_range(frame, date(2025, 1, 20), date(2025, 1, 25))
    assert anomalies(short).empty


def test_zero_runs_do_not_bridge_missing_intervals(dataset_for):
    zeros = pd.date_range("2025-01-01 01:00", periods=5, freq="15min")
    frame = intervals(
        dataset_for(
            days=1,
            overrides={("A", t): 0 for t in zeros},
            missing={("A", zeros[2])},
        ),
        ["A"],
        "consumption",
    )
    runs = zero_runs(frame, 30)
    assert runs["duration_minutes"].tolist() == [30, 30]
    assert runs.iloc[0]["end_exclusive"] == zeros[2]
    assert runs.iloc[1]["start"] == zeros[3]


def test_overnight_crosses_midnight_and_baseload_units(dataset_for):
    frame = intervals(dataset_for(days=1), ["A"], "consumption")
    summary = baseload_overnight(frame, 22, 6).iloc[0]
    assert summary["overnight_kwh"] == 32
    assert summary["overnight_share_pct"] == pytest.approx(100 / 3)
    assert summary["baseload_kw"] == 4
    assert baseload_overnight(frame, 1, 3).iloc[0]["overnight_kwh"] == 8
    with pytest.raises(ValueError, match="different"):
        baseload_overnight(frame, 5, 5)


def test_flat_cost_preserves_unknown_and_accepts_zero_price():
    values = pd.Series([10.0, 0.0, np.nan])
    assert estimate_cost(values, 0.5).iloc[0] == 5
    assert estimate_cost(values, 0).iloc[0] == 0
    assert np.isnan(estimate_cost(values, 0).iloc[-1])
    with pytest.raises(ValueError, match="finite"):
        estimate_cost(values, float("inf"))
