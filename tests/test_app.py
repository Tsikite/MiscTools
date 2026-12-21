import json
from datetime import date
from pathlib import Path

import pandas as pd
import pytest
from streamlit.testing.v1 import AppTest

from electricity_analysis import dashboard as electricity_page

APP = Path(__file__).resolve().parents[1] / "app.py"
ELECTRICITY_PAGE = "tool_pages/electricity.py"


def consumption_payload(dashboard, index=0):
    for element in dashboard.get("bidi_component"):
        if element.proto.component_name == "consumption_chart":
            payload = json.loads(element.proto.json)
            if payload["totals"]["chart_key"] == f"panel_{index}_chart":
                return payload
    raise AssertionError(f"Consumption chart {index} was not rendered")


def chart_count(dashboard):
    return len(dashboard.get("plotly_chart")) + len(dashboard.get("bidi_component"))


@pytest.fixture
def dashboard(tmp_path, monkeypatch, csv_content):
    assets = tmp_path / "Assets"
    assets.mkdir()
    rows = []
    for meter, value in [("A", 1), ("B", 2)]:
        for timestamp in pd.date_range("2025-01-01", periods=35 * 96, freq="15min"):
            energy = value
            if timestamp == pd.Timestamp("2025-01-22 12:00"):
                energy = 9
            if pd.Timestamp("2025-01-03 01:00") <= timestamp < pd.Timestamp("2025-01-03 02:00"):
                energy = 0
            rows.append(
                (
                    meter,
                    "consumption",
                    timestamp.strftime("%d/%m/%Y"),
                    timestamp.strftime("%H:%M"),
                    energy,
                )
            )
    (assets / "sample.csv").write_bytes(csv_content(rows))
    monkeypatch.delenv("APP_HOSTED", raising=False)
    monkeypatch.setattr(electricity_page, "ROOT", tmp_path)
    site = AppTest.from_file(str(APP)).run()
    result = site.switch_page(ELECTRICITY_PAGE).run(timeout=30)
    assert not result.exception
    return result


def test_default_dashboard_and_png_export_config(dashboard):
    assert chart_count(dashboard) == 2
    assert len(dashboard.metric) == 8
    config = consumption_payload(dashboard)["config"]
    assert config["displayModeBar"] is True
    assert config["toImageButtonOptions"]["format"] == "png"
    assert config["responsive"] is True
    assert len(dashboard.get("download_button")) >= 4


def test_hosted_home_and_electricity_sample(tmp_path, monkeypatch):
    assets = tmp_path / "Assets"
    assets.mkdir()
    (assets / "private.csv").write_text("Private data outside the upload flow")
    monkeypatch.setattr(electricity_page, "ROOT", tmp_path)
    monkeypatch.setenv("APP_HOSTED", "1")

    site = AppTest.from_file(str(APP)).run()
    assert not site.exception
    assert site.title[0].value == "MiscTools"
    site.switch_page(ELECTRICITY_PAGE).run()
    assert not site.exception
    assert not site.error
    assert site.title[0].value == "Electricity Analysis"
    assert all(item.label != "Local CSV files" for item in site.multiselect)
    assert chart_count(site) == 0

    next(item for item in site.button if item.label == "Load sample data").click()
    site.run()
    assert not site.exception
    assert chart_count(site) > 0
    assert site.session_state["dataset"].sources == ("sample_readings.csv",)


def test_global_dates_recompute_all_panels(dashboard):
    old_energy = dashboard.metric[0].value
    dashboard.date_input(key="start_date").set_value(date(2025, 1, 1))
    dashboard.date_input(key="end_date").set_value(date(2025, 1, 1))
    dashboard.run(timeout=30)
    assert not dashboard.exception
    assert dashboard.metric[0].value == "96.00"
    assert dashboard.metric[0].value != old_energy
    spec = consumption_payload(dashboard)["figure"]
    assert len(spec["data"][0]["x"]) == 1
    assert len(consumption_payload(dashboard)["totals"]["series"][0]["timestamps"]) == 96


@pytest.mark.parametrize(("resolution", "points"), [("15 min", 96), ("Hour", 24)])
def test_consumption_subdaily_resolution(dashboard, resolution, points):
    dashboard.date_input(key="start_date").set_value(date(2025, 1, 1))
    dashboard.date_input(key="end_date").set_value(date(2025, 1, 1))
    dashboard.selectbox(key="panel_0_aggregation").select(resolution).run(timeout=30)
    assert not dashboard.exception
    spec = consumption_payload(dashboard)["figure"]
    assert len(spec["data"][0]["x"]) == points
    assert dashboard.selectbox(key="panel_1_resolution").value == "Day"


@pytest.mark.parametrize(
    ("resolution", "points", "buckets", "duration"),
    [("15 min", 4, 16, "4 hours"), ("Hour", 3, 12, "12 hours"), ("Day", 3, 12, "12 days")],
)
def test_consumption_fit_is_optional_and_receives_plotted_values(
    dashboard, resolution, points, buckets, duration
):
    assert consumption_payload(dashboard)["fit"] is False
    dashboard.checkbox(key="panel_0_fit").check().run(timeout=30)
    assert not dashboard.exception
    payload = consumption_payload(dashboard)
    assert payload["fit"] is True
    assert payload["fit_window"] == 5
    assert payload["fit_bucket_window"] == 20
    assert len(payload["fit_series"]) == 2
    assert len(payload["fit_series"][0]["values"]) == len(payload["figure"]["data"][0]["x"])
    dashboard.slider(key="panel_0_fit_window").set_value(points)
    dashboard.selectbox(key="panel_0_aggregation").select(resolution).run(timeout=30)
    assert not dashboard.exception
    payload = consumption_payload(dashboard)
    assert payload["fit_window"] == points
    assert payload["fit_bucket_window"] == buckets
    assert len(payload["fit_series"][0]["values"]) == len(payload["figure"]["data"][0]["x"])
    assert any(duration in element.value for element in dashboard.caption)


def test_one_to_four_panels_and_independent_controls(dashboard):
    dashboard.slider(key="panel_count").set_value(4).run(timeout=30)
    assert not dashboard.exception
    assert len([item for item in dashboard.selectbox if item.label == "Analysis"]) == 4
    dashboard.selectbox(key="panel_0_aggregation").select("Month").run(timeout=30)
    assert dashboard.selectbox(key="panel_1_resolution").value == "Day"
    assert not dashboard.exception
    dashboard.slider(key="panel_count").set_value(1).run(timeout=30)
    assert chart_count(dashboard) == 1


def test_hidden_panel_choices_are_restored(dashboard):
    dashboard.slider(key="panel_count").set_value(4).run(timeout=30)
    dashboard.selectbox(key="panel_3_type").select("Consumption").run(timeout=30)
    dashboard.selectbox(key="panel_3_aggregation").select("Year").run(timeout=30)
    dashboard.slider(key="panel_count").set_value(1).run(timeout=30)
    dashboard.slider(key="panel_count").set_value(4).run(timeout=30)
    assert not dashboard.exception
    assert dashboard.selectbox(key="panel_3_type").value == "Consumption"
    assert dashboard.selectbox(key="panel_3_aggregation").value == "Year"


@pytest.mark.parametrize(
    "chart_type",
    [
        "Weekday/hour heatmap",
        "Recurring high/low",
        "Unusual usage",
        "Zero-usage runs",
        "Baseload / overnight",
        "Load-duration curve",
    ],
)
def test_all_analysis_views_render(dashboard, chart_type):
    dashboard.selectbox(key="panel_0_type").select(chart_type).run(timeout=30)
    assert not dashboard.exception
    assert dashboard.selectbox(key="panel_0_type").value == chart_type


@pytest.mark.parametrize(
    "mode", ["Custom date ranges", "Weekdays vs weekends", "Previous equal-length period"]
)
def test_comparison_modes_render(dashboard, mode):
    dashboard.selectbox(key="panel_1_comparison_mode").select(mode).run(timeout=30)
    assert not dashboard.exception


@pytest.mark.parametrize("shift", ["Day", "Week", "Month", "Year"])
def test_shifted_comparison_uses_selected_dates_and_calendar_offset(dashboard, shift):
    from electricity_analysis.analysis import shifted_period

    start, end = date(2025, 1, 10), date(2025, 1, 12)
    dashboard.date_input(key="start_date").set_value(start)
    dashboard.date_input(key="end_date").set_value(end)
    dashboard.selectbox(key="panel_1_shift").select(shift).run(timeout=30)
    assert not dashboard.exception
    earlier_start, earlier_end, _ = shifted_period(start, end, shift)
    descriptions = [element.value for element in dashboard.markdown]
    assert any(
        f"{start:%d/%m/%Y} to {end:%d/%m/%Y}" in text and "Selected interval" in text
        for text in descriptions
    )
    assert any(
        f"{earlier_start:%d/%m/%Y} to {earlier_end:%d/%m/%Y}" in text and "Earlier interval" in text
        for text in descriptions
    )
    figure = json.loads(dashboard.get("plotly_chart")[0].proto.spec)
    selected = [trace for trace in figure["data"] if trace["name"].endswith(", Selected")]
    earlier = [trace for trace in figure["data"] if trace["name"].endswith(", Earlier")]
    assert len(selected) == len(earlier) == 2
    assert all(trace["line"]["dash"] == "solid" for trace in selected)
    assert all(trace["line"]["dash"] == "dash" for trace in earlier)


@pytest.mark.parametrize(
    ("resolution", "points"), [("15 min", 288), ("Hour", 72), ("Day", 3), ("Month", 1)]
)
def test_comparison_resolution_is_independent_of_shift(dashboard, resolution, points):
    dashboard.date_input(key="start_date").set_value(date(2025, 1, 10))
    dashboard.date_input(key="end_date").set_value(date(2025, 1, 12))
    dashboard.selectbox(key="panel_1_shift").select("Week")
    dashboard.selectbox(key="panel_1_resolution").select(resolution).run(timeout=30)
    assert not dashboard.exception
    figure = json.loads(dashboard.get("plotly_chart")[0].proto.spec)
    assert len(figure["data"][0]["x"]) == points
    assert dashboard.selectbox(key="panel_1_shift").value == "Week"
    assert dashboard.selectbox(key="panel_0_aggregation").value == "Day"


def test_invalid_date_order_is_reported(dashboard):
    dashboard.date_input(key="start_date").set_value(date(2025, 2, 1))
    dashboard.date_input(key="end_date").set_value(date(2025, 1, 1))
    dashboard.run(timeout=30)
    assert not dashboard.exception
    assert any("must not precede" in error.value for error in dashboard.error)


def test_zero_price_and_combined_mode(dashboard):
    next(item for item in dashboard.checkbox if item.label == "Estimate energy charges").check()
    dashboard.run(timeout=30)
    next(item for item in dashboard.number_input if item.label == "Flat price per kWh").set_value(0)
    next(item for item in dashboard.checkbox if item.label == "Combine selected meters").check()
    dashboard.run(timeout=30)
    assert not dashboard.exception
    assert len(dashboard.metric) == 5
    assert dashboard.metric[-1].value == "0.00"
    assert any("double-count" in warning.value for warning in dashboard.warning)


def test_rejected_import_keeps_previous_dataset(dashboard, csv_content):
    previous_count = len(dashboard.session_state["dataset"].readings)
    bad = electricity_page.ROOT / "Assets" / "bad.csv"
    bad.write_bytes(csv_content([("A", "consumption", "01/01/2025", "00:00", 99)]))
    dashboard.run(timeout=30)
    local_files = next(item for item in dashboard.multiselect if item.label == "Local CSV files")
    local_files.set_value([electricity_page.ROOT / "Assets" / "sample.csv", bad])
    next(item for item in dashboard.button if item.label == "Load / merge files").click()
    dashboard.run(timeout=30)
    assert not dashboard.exception
    assert any("Conflicting" in error.value for error in dashboard.error)
    assert any("previously loaded valid dataset" in warning.value for warning in dashboard.warning)
    assert len(dashboard.session_state["dataset"].readings) == previous_count
