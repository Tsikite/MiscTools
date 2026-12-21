"""Local Plotly figures; chart data is always derived from full-resolution readings."""

from __future__ import annotations

import numpy as np
import pandas as pd
import plotly.express as px
import plotly.graph_objects as go
from plotly.subplots import make_subplots

from electricity_analysis.analysis import WEEKDAYS

COLORS = ["#167D8D", "#D77832", "#7258A6", "#52833E", "#BE5474", "#4468AE"]


def style(figure: go.Figure, title: str, height: int = 360) -> go.Figure:
    figure.update_layout(
        title={"text": title, "font": {"size": 17}},
        template="plotly_white",
        font={"family": "Arial, sans-serif"},
        height=height,
        margin={"l": 35, "r": 20, "t": 65, "b": 45},
        legend={"orientation": "h", "y": -0.22, "title": None},
    )
    return figure


def consumption(table: pd.DataFrame, y: str = "observed_kwh", unit: str = "kWh") -> go.Figure:
    figure = px.line(
        table,
        x="bucket_start",
        y=y,
        color="series",
        markers=True,
        color_discrete_sequence=COLORS,
        custom_data=["coverage_pct", "partial_period", "bucket_end_exclusive"],
        labels={"bucket_start": "Calendar period start", y: unit, "series": "Meter"},
    )
    figure.update_traces(
        connectgaps=False,
        hovertemplate=(
            "%{x}<br>%{y:,.3f} " + unit + "<br>Calendar coverage: %{customdata[0]:.1f}%"
            "<br>Partial period: %{customdata[1]}<extra>%{fullData.name}</extra>"
        ),
    )
    title = "Observed interval energy" if y == "observed_kwh" else "Estimated energy charge"
    return style(figure, f"{title} ({unit})")


def comparison(table: pd.DataFrame, resolution: str) -> go.Figure:
    data = table.copy()
    data = data.sort_values(["series", "period", "bucket_start"])
    data["position"] = data.groupby(["series", "period"]).cumcount() + 1
    anchor = data.loc[data["period"].eq("Selected"), "bucket_start"].min()
    aligned_dates = pd.date_range(
        anchor,
        periods=int(data["position"].max()),
        freq={"15 min": "15min", "Hour": "h", "Day": "D", "Month": "MS"}[resolution],
    )
    data["aligned_date"] = data["position"].map(dict(enumerate(aligned_dates, 1)))
    figure = px.line(
        data,
        x="aligned_date",
        y="observed_kwh",
        color="series",
        line_dash="period",
        line_dash_map={"Selected": "solid", "Earlier": "dash"},
        symbol="period",
        symbol_map={"Selected": "circle", "Earlier": "diamond-open"},
        category_orders={"period": ["Selected", "Earlier"]},
        markers=True,
        color_discrete_sequence=COLORS,
        custom_data=[
            "period",
            "bucket_start",
            "bucket_end_exclusive",
            "selection_coverage_pct",
            "partial_period",
        ],
        labels={
            "aligned_date": f"Selected timeline ({resolution.lower()} resolution)",
            "observed_kwh": "kWh",
            "series": "Meter",
            "period": "Interval",
        },
    )
    figure.update_traces(
        connectgaps=False,
        hovertemplate=(
            "%{customdata[0]} interval<br>Actual bucket: %{customdata[1]}"
            "<br>%{y:,.3f} kWh<br>Selected-date coverage: %{customdata[3]:.1f}%"
            "<br>Partial calendar period: %{customdata[4]}"
            "<extra>%{fullData.name}</extra>"
        ),
    )
    legend_space = 20 * len(figure.data)
    figure = style(figure, "Selected interval vs earlier interval", height=400 + legend_space)
    figure.update_layout(
        margin={"b": 90 + legend_space},
        legend={"y": -0.32, "yanchor": "top"},
    )
    figure.update_xaxes(
        tickformat={
            "15 min": "%d %b<br>%H:%M",
            "Hour": "%d %b<br>%H:%M",
            "Day": "%d %b %Y",
            "Month": "%b %Y",
        }[resolution]
    )
    if len(aligned_dates) == 1:
        offset = {
            "15 min": pd.Timedelta(minutes=15),
            "Hour": pd.Timedelta(hours=1),
            "Day": pd.Timedelta(days=1),
            "Month": pd.DateOffset(months=1),
        }[resolution]
        padding = (anchor + offset - anchor) / 2
        figure.update_xaxes(range=[anchor - padding, anchor + padding], tickvals=[anchor])
    elif resolution == "Month":
        indices = np.unique(
            np.linspace(0, len(aligned_dates) - 1, min(6, len(aligned_dates))).astype(int)
        )
        figure.update_xaxes(tickvals=aligned_dates[indices])
    return figure


def day_type_comparison(table: pd.DataFrame) -> go.Figure:
    figure = px.bar(
        table,
        x="series",
        y="avg_complete_day_kwh",
        color="day_type",
        barmode="group",
        color_discrete_sequence=COLORS,
        hover_data=["complete_days", "coverage_pct", "observed_kwh"],
        labels={"series": "Meter", "avg_complete_day_kwh": "kWh / complete day"},
    )
    return style(figure, "Weekdays versus weekends (normalized)")


def heatmap(table: pd.DataFrame, metric: str, week_start: int) -> go.Figure:
    labels = sorted(table["series"].unique())
    figure = make_subplots(rows=len(labels), cols=1, subplot_titles=labels)
    weekdays = list(range(week_start, 7)) + list(range(week_start))
    unit = "Average demand (kW)" if metric == "mean_average_kw" else "Mean interval energy (kWh)"
    for row, label in enumerate(labels, 1):
        data = table.loc[table["series"].eq(label)]
        values = data.pivot(index="weekday_number", columns="hour", values=metric)
        samples = data.pivot(index="weekday_number", columns="hour", values="samples")
        values = values.reindex(index=weekdays, columns=range(24))
        samples = samples.reindex(index=weekdays, columns=range(24))
        figure.add_trace(
            go.Heatmap(
                x=list(range(24)),
                y=[WEEKDAYS[d] for d in weekdays],
                z=values.to_numpy(),
                customdata=samples.to_numpy(),
                coloraxis="coloraxis",
                hovertemplate=(
                    "%{y}, hour %{x}<br>%{z:.3f}<br>Observed intervals: %{customdata}"
                    "<extra>" + label + "</extra>"
                ),
                hoverongaps=False,
            ),
            row=row,
            col=1,
        )
    figure.update_layout(coloraxis={"colorscale": "YlOrRd", "colorbar": {"title": unit}})
    figure.update_xaxes(title_text="Hour of recorded local time", dtick=3)
    figure.update_yaxes(autorange="reversed")
    return style(figure, unit, max(360, 240 * len(labels)))


def recurring(table: pd.DataFrame, week_start: int) -> go.Figure:
    order = WEEKDAYS[week_start:] + WEEKDAYS[:week_start]
    figure = px.scatter(
        table,
        x="clock_minutes",
        y="weekday",
        color="pattern",
        size="recurrence_pct",
        facet_row="series",
        size_max=17,
        category_orders={"weekday": order},
        color_discrete_map={"High": "#C45B32", "Low": "#167D8D"},
        hover_data=[
            "time",
            "qualifying_days",
            "eligible_days",
            "window_minutes",
            "typical_interval_kwh",
            "threshold_kwh",
            "recurrence_pct",
        ],
        labels={"clock_minutes": "Local interval start", "weekday": "", "pattern": "Usage"},
    )
    figure.update_xaxes(
        tickvals=[0, 360, 720, 1080, 1380],
        ticktext=["00:00", "06:00", "12:00", "18:00", "23:00"],
        range=[-15, 1440],
    )
    figure.update_yaxes(autorange="reversed")
    return style(
        figure, "Recurring high / low intervals", max(360, table["series"].nunique() * 260)
    )


def anomaly_points(table: pd.DataFrame) -> go.Figure:
    figure = px.scatter(
        table,
        x="timestamp",
        y="energy_kwh",
        color="series",
        symbol="direction",
        color_discrete_sequence=COLORS,
        hover_data=["baseline_kwh", "baseline_samples", "robust_score", "reason"],
        labels={"timestamp": "Recorded local time", "energy_kwh": "Interval energy (kWh)"},
    )
    return style(figure, "Unusual intervals (heuristic flags)")


def zero_timeline(table: pd.DataFrame) -> go.Figure:
    figure = px.timeline(
        table,
        x_start="start",
        x_end="end_exclusive",
        y="series",
        color="duration_minutes",
        color_continuous_scale="Teal",
        hover_data=["intervals", "duration_minutes"],
        labels={"series": "Meter", "duration_minutes": "Minutes"},
    )
    return style(figure, "Observed zero-usage runs")


def overnight(table: pd.DataFrame) -> go.Figure:
    data = table[["series", "overnight_kwh", "observed_kwh"]].copy()
    data["Outside overnight window"] = data["observed_kwh"] - data["overnight_kwh"]
    data = data.rename(columns={"overnight_kwh": "Overnight"}).melt(
        id_vars="series",
        value_vars=["Overnight", "Outside overnight window"],
        var_name="Window",
        value_name="kWh",
    )
    figure = px.bar(
        data,
        x="series",
        y="kWh",
        color="Window",
        color_discrete_sequence=COLORS,
        labels={"series": "Meter"},
    )
    return style(figure, "Observed overnight energy share")


def duration(table: pd.DataFrame) -> go.Figure:
    samples = []
    for _, group in table.groupby("series", sort=True):
        indices = np.unique(np.linspace(0, len(group) - 1, min(2000, len(group))).astype(int))
        samples.append(group.iloc[indices])
    figure = px.line(
        pd.concat(samples, ignore_index=True),
        x="exceedance_pct",
        y="average_kw",
        color="series",
        color_discrete_sequence=COLORS,
        hover_data=["observed_hours"],
        labels={
            "exceedance_pct": "Observed duration at or above demand (%)",
            "average_kw": "Interval-average demand (kW)",
        },
    )
    return style(figure, "Load-duration curve")
