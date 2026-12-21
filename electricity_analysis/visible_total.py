"""A local consumption chart with live totals, without Python reruns on zoom."""

from __future__ import annotations

import json
from datetime import date
from importlib.resources import files
from typing import TypedDict

import pandas as pd
import plotly.graph_objects as go
import streamlit.components.v2 as components
from plotly.offline import get_plotlyjs

from electricity_analysis.analysis import date_bounds, select_range


class SeriesData(TypedDict):
    name: str
    timestamps: list[int]
    energy_kwh: list[float | None]
    cadence_ms: float | None


class TotalData(TypedDict):
    chart_key: str
    start_ms: int
    end_ms: int
    series: list[SeriesData]


def total_data(frame: pd.DataFrame, start: date, end: date, chart_key: str) -> TotalData:
    left, stop = date_bounds(start, end)
    selected = select_range(frame, start, end)
    series: list[SeriesData] = []
    for label, full_group in frame.groupby("series", sort=True):
        group = selected.loc[selected["series"].eq(label)].sort_values("timestamp")
        cadence = full_group["cadence_minutes"].iloc[0]
        series.append(
            {
                "name": label,
                "timestamps": group["timestamp"].astype("datetime64[ms]").astype("int64").tolist(),
                "energy_kwh": [
                    float(value) if pd.notna(value) else None for value in group["energy_kwh"]
                ],
                "cadence_ms": float(cadence) * 60_000 if pd.notna(cadence) else None,
            }
        )
    return {
        "chart_key": chart_key,
        "start_ms": left.value // 1_000_000,
        "end_ms": stop.value // 1_000_000,
        "series": series,
    }


_component = components.component(
    "consumption_chart",
    html="""
        <div class="consumption-view">
        <div class="consumption-plot-host"></div>
        <section class="visible-total" aria-live="polite">
            <div class="label">Total observed energy (sum of visible meters)</div>
            <strong class="total">Waiting for the chart...</strong>
            <div class="range"></div>
            <div class="meters"></div>
            <small>
                Uses original readings with start times inside the interval (end exclusive),
                regardless of graph aggregation or vertical zoom.
                Hidden legend entries are excluded.
            </small>
            <div class="warning" hidden></div>
        </section>
        </div>
    """,
    css="""
        .consumption-view { width: 100%; min-width: 0; }
        .consumption-view .visible-total {
            padding: 12px 14px; border: 1px solid var(--st-border-color, #d5d9df);
            border-radius: 8px; overflow-wrap: anywhere;
            font-family: var(--st-font, sans-serif); color: var(--st-text-color, #25313b);
        }
        .consumption-view .label, .consumption-view .range, .consumption-view small {
            font-size: 0.8rem;
        }
        .consumption-view .total { display: block; font-size: 1.4rem; margin: 4px 0; }
        .consumption-view .meters { margin: 8px 0; font-size: 0.85rem; }
        .consumption-view .warning { margin-top: 8px; font-size: 0.85rem; color: #a34a15; }
    """,
    # Load the installed UMD bundle as a private module, without a CDN or global Plotly override.
    js=(
        "const localPlotly = {exports: {}};\n(function(module) {\n"
        + get_plotlyjs()
        + "\n})(localPlotly);\nconst Plotly = localPlotly.exports;\n"
        + files("electricity_analysis").joinpath("visible_total.mjs").read_text(encoding="utf-8")
    ),
    isolate_styles=False,
)


def show_consumption_chart(
    figure: go.Figure,
    frame: pd.DataFrame,
    start: date,
    end: date,
    chart_key: str,
    config: dict[str, object],
    fit: bool = False,
    fit_window: int = 5,
) -> None:
    _component(
        data={
            "totals": total_data(frame, start, end, chart_key),
            "figure": json.loads(figure.to_json()),
            "config": config,
            "fit": fit,
            "fit_window": fit_window,
            "fit_bucket_window": fit_window * 4,
            "fit_series": [
                {
                    "name": trace.name,
                    "timestamps": pd.to_datetime(trace.x)
                    .astype("datetime64[ms]")
                    .astype("int64")
                    .tolist(),
                    "values": [float(value) if pd.notna(value) else None for value in trace.y],
                }
                for trace in figure.data
            ]
            if fit
            else [],
        },
        key=f"{chart_key}_visible_total",
        width="stretch",
        height="content",
    )
