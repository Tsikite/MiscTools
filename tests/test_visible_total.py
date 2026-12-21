import json
from datetime import date

import pandas as pd

from electricity_analysis.analysis import intervals
from electricity_analysis.visible_total import total_data


def test_total_payload_filters_dates_and_preserves_original_readings(dataset_for):
    frame = intervals(dataset_for(meters={"A": 1, "B": 2}), ["A", "B"], "consumption")
    payload = total_data(frame, date(2025, 1, 2), date(2025, 1, 2), "panel_0_chart")
    assert payload["start_ms"] == pd.Timestamp("2025-01-02").value // 1_000_000
    assert payload["end_ms"] == pd.Timestamp("2025-01-03").value // 1_000_000
    assert payload["chart_key"] == "panel_0_chart"
    assert [len(series["timestamps"]) for series in payload["series"]] == [96, 96]
    assert [sum(series["energy_kwh"]) for series in payload["series"]] == [96, 192]
    assert payload["series"][0]["timestamps"][0] == payload["start_ms"]
    assert payload["series"][0]["cadence_ms"] == 900_000
    json.dumps(payload, allow_nan=False)


def test_total_payload_keeps_combined_missing_reading_unknown(dataset_for):
    frame = intervals(
        dataset_for(meters={"A": 1, "B": 2}, missing={("B", pd.Timestamp("2025-01-01 00:00"))}),
        ["A", "B"],
        "consumption",
        combined=True,
    )
    payload = total_data(frame, date(2025, 1, 1), date(2025, 1, 1), "panel_0_chart")
    assert payload["series"][0]["energy_kwh"][0] is None
    assert payload["series"][0]["energy_kwh"][1] == 3
    json.dumps(payload, allow_nan=False)


def test_total_payload_retains_absent_series_for_missing_warning(dataset_for):
    missing = {("B", t) for t in pd.date_range("2025-01-02", periods=96, freq="15min")}
    frame = intervals(
        dataset_for(meters={"A": 0, "B": 1}, missing=missing), ["A", "B"], "consumption"
    )
    payload = total_data(frame, date(2025, 1, 2), date(2025, 1, 2), "panel_0_chart")
    assert payload["series"][0]["energy_kwh"] == [0] * 96
    assert payload["series"][1]["timestamps"] == []
    assert payload["series"][1]["energy_kwh"] == []
