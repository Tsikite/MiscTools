from datetime import date

import numpy as np
import pandas as pd
import pytest

from electricity_analysis.analysis import aggregate, intervals, shifted_period
from electricity_analysis.charts import comparison


@pytest.mark.parametrize("resolution", ["15 min", "Hour", "Day", "Month"])
def test_comparison_aligns_dates_but_preserves_original_dates_on_hover(dataset_for, resolution):
    frame = intervals(dataset_for(days=35), ["A"], "consumption")
    start, end = date(2025, 1, 29), date(2025, 2, 2)
    earlier_start, earlier_end, _ = shifted_period(start, end, "Week")
    table = pd.concat(
        [
            aggregate(frame, start, end, resolution).assign(period="Selected"),
            aggregate(frame, earlier_start, earlier_end, resolution).assign(period="Earlier"),
        ],
        ignore_index=True,
    )
    figure = comparison(table, resolution)
    selected, earlier = figure.data
    assert selected.line.dash == "solid"
    assert earlier.line.dash == "dash"
    assert selected.marker.symbol == "circle"
    assert earlier.marker.symbol == "diamond-open"
    assert selected.line.color == earlier.line.color
    np.testing.assert_array_equal(earlier.x, selected.x[: len(earlier.x)])
    assert (
        pd.Timestamp(earlier.customdata[0][1])
        == table.loc[table["period"].eq("Earlier"), "bucket_start"].iloc[0]
    )
    assert figure.layout.xaxis.title.text == f"Selected timeline ({resolution.lower()} resolution)"
    assert "Actual bucket" in earlier.hovertemplate


def test_comparison_does_not_turn_unavailable_earlier_energy_into_zero(dataset_for):
    frame = intervals(dataset_for(days=2), ["A"], "consumption")
    table = pd.concat(
        [
            aggregate(frame, date(2025, 1, 1), date(2025, 1, 2)).assign(period="Selected"),
            aggregate(frame, date(2024, 12, 25), date(2024, 12, 26)).assign(period="Earlier"),
        ],
        ignore_index=True,
    )
    figure = comparison(table, "Day")
    assert np.isnan(figure.data[1].y).all()
    assert not figure.data[1].connectgaps


def test_single_month_point_has_month_label_not_submillisecond_ticks(dataset_for):
    frame = intervals(dataset_for(days=2), ["A"], "consumption")
    table = pd.concat(
        [
            aggregate(frame, date(2025, 1, 1), date(2025, 1, 2), "Month").assign(period="Selected"),
            aggregate(frame, date(2024, 12, 1), date(2024, 12, 2), "Month").assign(
                period="Earlier"
            ),
        ],
        ignore_index=True,
    )
    figure = comparison(table, "Month")
    assert figure.layout.xaxis.tickformat == "%b %Y"
    assert len(figure.layout.xaxis.tickvals) == 1
    assert (
        pd.Timestamp(figure.layout.xaxis.range[1]) - pd.Timestamp(figure.layout.xaxis.range[0])
    ).days == 31
