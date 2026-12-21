"""Streamlit dashboard for electricity interval data."""

from __future__ import annotations

import hashlib
import os
from datetime import date
from importlib.resources import files
from pathlib import Path

import pandas as pd
import streamlit as st

from electricity_analysis import analysis as calc
from electricity_analysis import charts
from electricity_analysis.data import DataError, Dataset, load_dataset
from electricity_analysis.visible_total import show_consumption_chart

ROOT = Path(__file__).resolve().parents[1]
HOSTED_IMPORT_LIMIT_MIB = 10
PANEL_TYPES = [
    "Consumption",
    "Period comparison",
    "Weekday/hour heatmap",
    "Recurring high/low",
    "Unusual usage",
    "Zero-usage runs",
    "Baseload / overnight",
    "Load-duration curve",
]


@st.cache_data(show_spinner=False, max_entries=2, scope="session")
def cached_intervals(
    token: str, meters: tuple[str, ...], kind: str, combined: bool, _dataset: Dataset
) -> pd.DataFrame:
    # The token hashes every source byte, avoiding sampled DataFrame cache hashes.
    return calc.intervals(_dataset, list(meters), kind, combined=combined)


def csv_download(table: pd.DataFrame, label: str, name: str, key: str) -> None:
    st.download_button(
        label,
        data=table.to_csv(index=False).encode("utf-8-sig"),
        file_name=name,
        mime="text/csv",
        key=key,
        on_click="ignore",
    )


def panel_choice(label: str, options: list[str], key: str, default: str | None = None) -> str:
    choices = st.session_state.setdefault("panel_choices", {})
    initial = choices.get(key, default if default is not None else options[0])
    if initial not in options:
        initial = options[0]
    value = st.selectbox(label, options, index=options.index(initial), key=key)
    choices[key] = value
    return value


def import_controls() -> tuple[Dataset, str]:
    hosted = os.getenv("APP_HOSTED") == "1"
    st.sidebar.header("Data sources")
    local_files = [] if hosted else sorted((ROOT / "Assets").glob("*.csv"))
    load_sample = st.sidebar.button("Load sample data")
    with st.sidebar.form("import_files"):
        selected = []
        if not hosted:
            selected = st.multiselect(
                "Local CSV files",
                options=local_files,
                default=local_files[:1],
                format_func=lambda path: path.name,
            )
        uploads = st.file_uploader("Upload CSV files", type="csv", accept_multiple_files=True)
        if hosted:
            st.caption(
                f"{HOSTED_IMPORT_LIMIT_MIB} MiB per import. "
                "Uploads are processed on this server for your session."
            )
        submitted = st.form_submit_button("Load / merge files")
    if load_sample or submitted or (selected and "dataset" not in st.session_state):
        try:
            if load_sample:
                sample = files("electricity_analysis").joinpath("sample_readings.csv")
                sources = [(sample.name, sample.read_bytes())]
            else:
                upload_size = sum(item.size for item in uploads)
                if hosted and upload_size > HOSTED_IMPORT_LIMIT_MIB * 2**20:
                    raise DataError(f"Uploads exceed {HOSTED_IMPORT_LIMIT_MIB} MiB combined.")
                sources = [(path.name, path.read_bytes()) for path in selected]
                sources.extend((item.name, item.getvalue()) for item in uploads)
            with st.spinner("Validating readings and coverage..."):
                dataset = load_dataset(sources)
            digest = hashlib.sha256()
            for name, content in sources:
                digest.update(name.encode("utf-8"))
                digest.update(len(content).to_bytes(8, "big"))
                digest.update(content)
            st.session_state["dataset"] = dataset
            st.session_state["dataset_token"] = digest.hexdigest()
            st.session_state.pop("import_error", None)
            for key in ["start_date", "end_date"]:
                st.session_state.pop(key, None)
        except (DataError, OSError) as exc:
            st.session_state["import_error"] = str(exc)
    if "import_error" in st.session_state:
        st.sidebar.error(st.session_state["import_error"])
        if "dataset" in st.session_state:
            st.warning(
                "Import rejected. Showing the previously loaded valid dataset, not the new files."
            )
    if "dataset" not in st.session_state:
        st.info("Choose Load sample data, or select CSVs and choose Load / merge files.")
        st.stop()
    dataset = st.session_state["dataset"]
    st.sidebar.caption(
        f"Active: {len(dataset.readings):,} readings in {len(dataset.sources)} file(s). "
        f"{dataset.duplicate_count:,} exact duplicate(s) removed."
    )
    with st.sidebar.expander("Active source files"):
        for source in dataset.sources:
            st.text(source)
    return dataset, st.session_state["dataset_token"]


def show_result(
    figure,
    table: pd.DataFrame,
    prefix: str,
    *,
    consumption_frame: pd.DataFrame | None = None,
    start: date | None = None,
    end: date | None = None,
    fit: bool = False,
    fit_window: int = 5,
) -> None:
    if figure is not None:
        config: dict[str, object] = {
            "displaylogo": False,
            "displayModeBar": True,
            "toImageButtonOptions": {
                "format": "png",
                "filename": f"electricity_{prefix}",
                "scale": 2,
            },
            "modeBarButtonsToRemove": ["sendDataToCloud"],
            "responsive": True,
        }
        if consumption_frame is not None and start is not None and end is not None:
            show_consumption_chart(
                figure,
                consumption_frame,
                start,
                end,
                f"{prefix}_chart",
                config,
                fit=fit,
                fit_window=fit_window,
            )
        else:
            st.plotly_chart(figure, width="stretch", key=f"{prefix}_chart", config=config)
        st.caption(
            "Hover, zoom, toggle legend entries, or use the camera button to download a PNG."
        )
    with st.expander("Analysis data and CSV download"):
        st.dataframe(table, hide_index=True, width="stretch")
        csv_download(table, "Download analysis CSV", f"{prefix}.csv", f"{prefix}_csv")


def comparison_panel(
    prefix: str,
    frame: pd.DataFrame,
    start: date,
    end: date,
    week_start: int,
    weekend_days: set[int],
) -> None:
    st.caption("Set Start date and End date in Shared filters on the left.")
    with st.expander("Other comparison options"):
        mode = panel_choice(
            "Comparison mode",
            [
                "Shift selected interval",
                "Custom date ranges",
                "Weekdays vs weekends",
                "Previous equal-length period",
            ],
            key=f"{prefix}_comparison_mode",
        )
    if mode == "Weekdays vs weekends":
        if not weekend_days or len(weekend_days) == 7:
            st.info("Choose at least one weekend day and one weekday in calendar settings.")
            return
        a = calc.period_summary(frame, start, end, set(range(7)) - weekend_days)
        b = calc.period_summary(frame, start, end, weekend_days)
        a_label, b_label = "Weekdays", "Weekends"
        table = pd.concat(
            [a.assign(day_type=a_label), b.assign(day_type=b_label)], ignore_index=True
        )
        figure = charts.day_type_comparison(table)
        comparison = calc.compare_summaries(a, b)
    else:
        if mode == "Shift selected interval":
            shift = panel_choice(
                "Shift both dates back by",
                calc.SHIFT_PERIODS,
                key=f"{prefix}_shift",
                default="Week",
            )
            ref_start, ref_end, note = calc.shifted_period(start, end, shift)
            st.caption(f"Subtracting one {shift.lower()} from both selected dates.")
            if note:
                st.info(note)
        elif mode == "Custom date ranges":
            default_start, default_end, _ = calc.reference_period(start, end, "Previous period")
            ref_start = st.date_input(
                "Reference start date", default_start, key=f"{prefix}_ref_start"
            )
            ref_end = st.date_input("Reference end date", default_end, key=f"{prefix}_ref_end")
        else:
            ref_start, ref_end, _ = calc.reference_period(start, end, "Previous period")
        if ref_end < ref_start:
            st.warning("Reference end date must not precede its start date.")
            return
        a_label = f"Selected: {start:%d/%m/%Y} to {end:%d/%m/%Y}"
        b_label = f"Earlier: {ref_start:%d/%m/%Y} to {ref_end:%d/%m/%Y}"
        st.markdown(f"**Selected interval (solid):** {start:%d/%m/%Y} to {end:%d/%m/%Y}")
        st.markdown(f"**Earlier interval (dashed):** {ref_start:%d/%m/%Y} to {ref_end:%d/%m/%Y}")
        frequency = panel_choice(
            "Resolution",
            calc.COMPARISON_RESOLUTIONS,
            key=f"{prefix}_resolution",
            default="Day",
        )
        bucket_label = (
            "15-minute interval" if frequency == "15 min" else f"calendar {frequency.lower()}"
        )
        st.caption(
            f"Each point is the observed kWh in one {bucket_label}. "
            "The earlier points are aligned onto the selected timeline; "
            "hover shows their actual dates. Each meter has a solid selected line "
            "and a dashed earlier line."
        )
        if (end - start).days != (ref_end - ref_start).days:
            st.info(
                f"Calendar shifting gives {(end - start).days + 1} selected days and "
                f"{(ref_end - ref_start).days + 1} earlier days. "
                "Use the complete-day averages in the summary to compare unequal lengths."
            )
        a = calc.period_summary(frame, start, end)
        b = calc.period_summary(frame, ref_start, ref_end)
        comparison = calc.compare_summaries(a, b)
        try:
            table = pd.concat(
                [
                    calc.aggregate(frame, start, end, frequency, week_start).assign(
                        period="Selected", period_start=start, period_end=end
                    ),
                    calc.aggregate(frame, ref_start, ref_end, frequency, week_start).assign(
                        period="Earlier", period_start=ref_start, period_end=ref_end
                    ),
                ],
                ignore_index=True,
            )
        except DataError as exc:
            st.warning(str(exc))
            return
        if table["partial_period"].any():
            st.caption(
                "Partial calendar months and missing readings are flagged on hover. "
                "Totals are not extrapolated; absent values are blank, not zero."
            )
        figure = charts.comparison(table, frequency)
    comparison["period_a"] = a_label
    comparison["period_b"] = b_label
    st.caption(
        "Changes are selected minus earlier (or weekdays minus weekends). "
        "Compare daily averages for unequal lengths. "
        "Daily averages use complete days only; a zero or absent baseline has no percentage change."
    )
    if b["observed_days"].eq(0).any():
        st.info(
            "The earlier interval has no readings for some meters. Unavailable values are blank."
        )
    with st.expander("Comparison summary"):
        st.dataframe(comparison, hide_index=True, width="stretch")
        csv_download(
            comparison,
            "Download comparison summary",
            f"{prefix}_comparison.csv",
            f"{prefix}_comparison_csv",
        )
    show_result(figure, table, prefix)


def render_panel(
    index: int,
    frame: pd.DataFrame,
    selected: pd.DataFrame,
    start: date,
    end: date,
    week_start: int,
    weekend_days: set[int],
    price: float | None,
    currency: str,
) -> None:
    prefix = f"panel_{index}"
    st.subheader(f"Chart {index + 1}")
    chart_type = panel_choice(
        "Analysis", PANEL_TYPES, key=f"{prefix}_type", default=PANEL_TYPES[index]
    )
    if chart_type == "Period comparison":
        comparison_panel(prefix, frame, start, end, week_start, weekend_days)
        return
    figure = None
    if chart_type == "Consumption":
        frequency = panel_choice(
            "Aggregation", calc.FREQUENCIES, key=f"{prefix}_aggregation", default="Day"
        )
        try:
            table = calc.aggregate(frame, start, end, frequency, week_start)
        except DataError as exc:
            st.warning(str(exc))
            return
        metric_options = ["Energy (kWh)"]
        if price is not None:
            table["estimated_energy_charge"] = calc.estimate_cost(table["observed_kwh"], price)
            table["currency"] = currency
            metric_options.append("Estimated energy charge")
        metric = panel_choice("Display", metric_options, key=f"{prefix}_metric")
        fit = st.checkbox("Show moving-average trend", value=False, key=f"{prefix}_fit")
        fit_window = 5
        if fit:
            fit_window = st.slider(
                "Smoothing window (points)",
                min_value=1,
                max_value=31,
                value=5,
                step=1,
                key=f"{prefix}_fit_window",
                help="Each smoothing point spans four aggregation buckets. "
                "Smaller windows track local changes; larger windows smooth more.",
            )
            window_buckets = fit_window * 4
            window_value = fit_window if frequency == "15 min" else window_buckets
            window_unit = {
                "15 min": "hour",
                "Hour": "hour",
                "Day": "day",
                "Week": "week",
                "Month": "month",
                "Year": "year",
            }[frequency]
            window_duration = f"{window_value} {window_unit}{'' if window_value == 1 else 's'}"
            st.caption(
                f"{fit_window} smoothing points = {window_buckets} aggregation buckets "
                f"({window_duration}). Each point spans four buckets. "
                "The moving average is centered, separately for each meter. "
                "Uses fewer buckets at edges and never "
                "smooths across missing buckets. Recalculates on zoom; this is not a forecast."
            )
        figure = charts.consumption(
            table,
            "observed_kwh" if metric == "Energy (kWh)" else "estimated_energy_charge",
            "kWh" if metric == "Energy (kWh)" else currency,
        )
        if table["partial_period"].any():
            st.caption("Partial/missing calendar periods are flagged; coverage is shown on hover.")
    elif chart_type == "Weekday/hour heatmap":
        metric = panel_choice(
            "Heatmap metric",
            ["Average demand (kW)", "Mean interval energy (kWh)"],
            key=f"{prefix}_heatmap_metric",
        )
        table = calc.hourly_profile(selected)
        column = "mean_average_kw" if metric == "Average demand (kW)" else "mean_interval_kwh"
        if table[column].notna().any():
            figure = charts.heatmap(table, column, week_start)
        else:
            st.info("Demand needs a validated interval cadence. Switch to interval energy.")
        st.caption("Cell means use observed intervals only; missing cells are not zero.")
    elif chart_type == "Recurring high/low":
        high = st.slider("High percentile", 60, 99, 90, key=f"{prefix}_high")
        low = st.slider("Low percentile", 1, 40, 10, key=f"{prefix}_low")
        minimum_days = st.number_input(
            "Minimum qualifying days",
            min_value=1,
            max_value=10000,
            value=3,
            key=f"{prefix}_min_days",
        )
        fraction = st.slider("Minimum recurrence (%)", 1, 100, 30, key=f"{prefix}_recurrence")
        table = calc.recurring_slots(selected, high / 100, low / 100, minimum_days, fraction / 100)
        if table.empty:
            st.info("No recurring high/low intervals meet these thresholds.")
        else:
            figure = charts.recurring(table, week_start)
        st.caption(
            "Thresholds are per meter. Recurrence counts distinct observed days for each "
            "weekday/clock slot; constant usage is not classified as a peak."
        )
    elif chart_type == "Unusual usage":
        sensitivity = st.slider(
            "Robust-score threshold", 2.0, 10.0, 4.0, 0.5, key=f"{prefix}_sensitivity"
        )
        samples = st.number_input(
            "Minimum seasonal observations",
            min_value=4,
            max_value=52,
            value=4,
            key=f"{prefix}_samples",
        )
        table = calc.anomalies(selected, sensitivity, samples)
        if table.empty:
            st.info("No unusual intervals, or insufficient same-weekday/time-slot history.")
        else:
            figure = charts.anomaly_points(table)
        st.caption(
            "Heuristic flags, not proven faults. Baseline: selected-period weekday/clock-slot "
            "median and MAD. Departures from a constant baseline are flagged separately."
        )
    elif chart_type == "Zero-usage runs":
        minimum = st.number_input(
            "Minimum run length (minutes)",
            min_value=1,
            max_value=10080,
            value=30,
            key=f"{prefix}_zero_minutes",
        )
        table = calc.zero_runs(selected, minimum)
        if table.empty:
            st.info("No qualifying zero-usage runs with a validated cadence.")
        else:
            figure = charts.zero_timeline(table)
        st.caption("Missing intervals break runs. Zero consumption does not prove a power outage.")
    elif chart_type == "Baseload / overnight":
        percentile = st.slider("Baseload percentile", 1, 30, 10, key=f"{prefix}_base_percentile")
        night_start = st.number_input(
            "Overnight start hour", min_value=0, max_value=23, value=22, key=f"{prefix}_night_start"
        )
        night_end = st.number_input(
            "Overnight end hour (exclusive)",
            min_value=0,
            max_value=23,
            value=6,
            key=f"{prefix}_night_end",
        )
        if night_start == night_end:
            st.warning("Overnight start and end hours must differ.")
            return
        table = calc.baseload_overnight(selected, night_start, night_end, percentile / 100)
        figure = charts.overnight(table)
        st.dataframe(
            table[["series", "baseload_kw", "overnight_share_pct"]],
            hide_index=True,
            width="stretch",
        )
        st.caption(
            "Baseload is a low percentile of observed interval-average kW, "
            "not an appliance estimate."
        )
    else:
        table = calc.load_duration(selected)
        if table.empty:
            st.info("Average demand needs a validated interval cadence.")
        else:
            figure = charts.duration(table)
            with st.expander("Largest observed demand intervals"):
                top = selected.sort_values("average_kw", ascending=False).groupby("series").head(20)
                st.dataframe(
                    top[["series", "timestamp", "energy_kwh", "average_kw"]],
                    hide_index=True,
                    width="stretch",
                )
                csv_download(
                    top,
                    "Download highest demand intervals",
                    f"{prefix}_top_demand.csv",
                    f"{prefix}_top_csv",
                )
        st.caption("Interval-average kW, not instantaneous power. Missing intervals are excluded.")
    if chart_type == "Consumption":
        show_result(
            figure,
            table,
            prefix,
            consumption_frame=frame,
            start=start,
            end=end,
            fit=fit,
            fit_window=fit_window,
        )
    else:
        show_result(figure, table, prefix)


def number(value: float, suffix: str = "") -> str:
    return "N/A" if pd.isna(value) else f"{value:,.2f}{suffix}"


def main() -> None:
    st.set_page_config(page_title="Electricity Analysis", page_icon=":bar_chart:", layout="wide")
    st.title("Electricity Analysis")
    st.caption("Explore interval-energy totals, compare periods, and find usage patterns.")
    dataset, token = import_controls()
    st.sidebar.header("Shared filters")
    kinds = sorted(dataset.readings["reading_type"].unique())
    kind = st.sidebar.selectbox("Reading type", kinds)
    available = sorted(
        dataset.readings.loc[dataset.readings["reading_type"].eq(kind), "meter_id"].unique()
    )
    meters = st.sidebar.multiselect(
        "Meters", available, default=available, key=f"meters_{token[:12]}_{kind}"
    )
    combined = st.sidebar.checkbox("Combine selected meters", value=False)
    if combined:
        st.warning(
            "Combined mode is explicitly enabled. Overlapping supplies can double-count energy. "
            "Only intervals with all selected contributors enter combined energy totals."
        )
    if not meters:
        st.info("Select at least one meter.")
        st.stop()
    try:
        frame = cached_intervals(token, tuple(meters), kind, combined, dataset)
    except DataError as exc:
        st.error(str(exc))
        st.stop()
    minimum_date = frame["timestamp"].min().date()
    maximum_date = frame["timestamp"].max().date()
    for key, default in [("start_date", minimum_date), ("end_date", maximum_date)]:
        existing = st.session_state.get(key, default)
        if existing < minimum_date or existing > maximum_date:
            st.session_state[key] = default
    start = st.sidebar.date_input(
        "Start date",
        minimum_date,
        min_value=minimum_date,
        max_value=maximum_date,
        key="start_date",
        format="DD/MM/YYYY",
    )
    end = st.sidebar.date_input(
        "End date",
        maximum_date,
        min_value=minimum_date,
        max_value=maximum_date,
        key="end_date",
        format="DD/MM/YYYY",
    )
    if end < start:
        st.error("End date must not precede start date.")
        st.stop()
    with st.sidebar.expander("Calendar settings"):
        first_day = st.selectbox("Week starts on", calc.WEEKDAYS, index=6)
        weekend_names = st.multiselect(
            "Weekend days", calc.WEEKDAYS, default=["Friday", "Saturday"]
        )
        st.caption(
            "Recorded local clock time is preserved; no timezone or DST correction is guessed."
        )
    week_start = calc.WEEKDAYS.index(first_day)
    weekend_days = {calc.WEEKDAYS.index(name) for name in weekend_names}
    price, currency = None, "currency units"
    with st.sidebar.expander("Optional energy-charge estimate"):
        enable_price = st.checkbox("Estimate energy charges")
        if enable_price:
            price = st.number_input(
                "Flat price per kWh",
                min_value=0.0,
                value=None,
                step=0.01,
                placeholder="Enter your rate",
                format="%.4f",
            )
            currency = st.text_input("Currency label", value="currency units").strip()
            if not currency:
                st.warning("Enter a currency label to enable charge estimates.")
                price = None
            st.caption("Estimate only: excludes standing charges, taxes, and time-of-use billing.")
    selected = calc.select_range(frame, start, end)
    if selected.empty:
        st.info("There are no readings in this date range.")
        st.stop()
    summary = calc.period_summary(frame, start, end)
    if price is not None:
        summary["estimated_energy_charge"] = calc.estimate_cost(summary["observed_kwh"], price)
        summary["currency"] = currency
    for row in summary.itertuples(index=False):
        st.subheader(row.series)
        columns = st.columns(5 if price is not None else 4)
        columns[0].metric("Observed energy (kWh)", number(row.observed_kwh))
        columns[1].metric(
            "kWh / complete day",
            number(row.avg_complete_day_kwh),
            help=(
                f"Based on {row.complete_days} complete day(s) "
                f"out of {row.eligible_days} eligible days."
            ),
        )
        peak = selected.loc[selected["series"].eq(row.series), "average_kw"].max()
        columns[2].metric("Highest interval-average kW", number(peak))
        columns[3].metric("Selected-date coverage", number(row.coverage_pct, "%"))
        if price is not None:
            columns[4].metric(f"Estimated charge ({currency})", number(row.estimated_energy_charge))
    if summary["coverage_pct"].isna().any() or summary["coverage_pct"].lt(100).any():
        st.warning(
            "Some selected series have incomplete or unknown coverage. "
            "Missing readings are not zero; "
            "daily averages use complete days only. See data quality below."
        )
    if pd.Timestamp(end) >= pd.Timestamp.today().normalize():
        st.info(
            "The selection includes today or a later date; "
            "the current calendar period may be incomplete."
        )
    with st.expander("Selection summary and filtered-source downloads"):
        st.dataframe(summary, hide_index=True, width="stretch")
        csv_download(summary, "Download selection summary", "selection_summary.csv", "summary_csv")
        raw = calc.select_range(
            dataset.readings.loc[
                dataset.readings["meter_id"].isin(meters)
                & dataset.readings["reading_type"].eq(kind)
            ],
            start,
            end,
        )
        csv_download(raw, "Download filtered source readings", "filtered_readings.csv", "raw_csv")
        st.caption(
            "Source export preserves individual meter readings, even when combined mode is enabled."
        )
    st.divider()
    count = st.slider("Chart panels", 1, 4, 2, key="panel_count")
    containers = st.columns(2 if count > 1 else 1)
    for index in range(count):
        with containers[index % len(containers)], st.container(border=True):
            render_panel(
                index, frame, selected, start, end, week_start, weekend_days, price, currency
            )
    st.divider()
    with st.expander("Data quality and interpretation"):
        quality = dataset.quality.loc[
            dataset.quality["meter_id"].isin(meters) & dataset.quality["reading_type"].eq(kind)
        ]
        st.dataframe(quality, hide_index=True, width="stretch")
        st.caption(
            "This table describes full imported source coverage. "
            "Top metrics describe selected dates. "
            "Cadence is inferred only for a consistent clock grid; "
            "ambiguous cadence disables demand "
            "and completeness claims. Equal values on different meters are never deduplicated. "
            "Consumption and production are separate; no netting is inferred."
        )
