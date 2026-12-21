import pandas as pd
import pytest

from electricity_analysis.data import DataError, infer_cadence, load_dataset, parse_csv


def test_hebrew_bom_day_first_and_sorting(csv_content):
    content = csv_content(
        [
            ("A", "צריכה", "04/11/2025", "0:15", "1.25"),
            ("A", "צריכה", "04/11/2025", "0:00", "0"),
        ]
    )
    result = load_dataset([("sample.csv", content)])
    assert result.readings["timestamp"].tolist() == [
        pd.Timestamp("2025-11-04 00:00"),
        pd.Timestamp("2025-11-04 00:15"),
    ]
    assert result.readings["energy_kwh"].tolist() == [0, 1.25]
    assert result.readings["reading_type"].unique().tolist() == ["consumption"]
    assert result.quality.iloc[0]["zero_readings"] == 1
    assert pd.isna(result.quality.iloc[0]["cadence_minutes"])


@pytest.mark.parametrize(
    ("day", "time", "energy", "kind", "message"),
    [
        ("31/02/2025", "0:00", "1", "consumption", "date or time"),
        ("01/01/2025", "24:00", "1", "consumption", "date or time"),
        ("2025-01-01", "0:00", "1", "consumption", "date or time"),
        ("01/01/2025", "0:00", "nan", "consumption", "finite"),
        ("01/01/2025", "0:00", "inf", "consumption", "finite"),
        ("01/01/2025", "0:00", "-1", "consumption", "Negative"),
        ("01/01/2025", "0:00", "1", "other", "reading type"),
    ],
)
def test_invalid_rows_report_source(csv_content, day, time, energy, kind, message):
    with pytest.raises(DataError, match=message) as error:
        parse_csv(csv_content([("A", kind, day, time, energy)]), "bad.csv")
    assert "bad.csv: row 2" in str(error.value)


def test_invalid_schema_and_empty_file(csv_content):
    with pytest.raises(DataError, match="unsupported columns"):
        parse_csv(csv_content([], ["unrecognized"]), "bad.csv")
    with pytest.raises(DataError, match="empty"):
        parse_csv(b"", "bad.csv")
    with pytest.raises(DataError, match="no readings"):
        parse_csv(csv_content([]), "bad.csv")
    with pytest.raises(DataError, match="UTF-8"):
        parse_csv(b"\xff\xff", "bad.csv")


def test_wrong_width_is_not_silently_discarded(csv_content):
    with pytest.raises(DataError, match="row 2.*columns"):
        parse_csv(csv_content([("A", "consumption")]), "bad.csv")


def test_duplicate_merge_preserves_distinct_meters_and_types(csv_content):
    rows = [
        ("A", "צריכה", "01/01/2025", "0:00", 1),
        ("B", "צריכה", "01/01/2025", "0:00", 1),
        ("A", "ייצור", "01/01/2025", "0:00", 1),
    ]
    result = load_dataset([("one.csv", csv_content(rows)), ("two.csv", csv_content(rows))])
    assert result.duplicate_count == 3
    assert len(result.readings) == 3
    assert set(result.readings["reading_type"]) == {"consumption", "production"}


def test_conflicting_import_rejected_with_both_sources(csv_content):
    one = csv_content([("A", "consumption", "01/01/2025", "0:00", 1)])
    two = csv_content([("A", "consumption", "01/01/2025", "0:00", 2)])
    with pytest.raises(DataError, match="Conflicting") as error:
        load_dataset([("one.csv", one), ("two.csv", two)])
    assert "one.csv: row 2" in str(error.value)
    assert "two.csv: row 2" in str(error.value)


def test_gaps_have_known_cadence_but_reduced_coverage(dataset_for):
    result = dataset_for(missing={("A", pd.Timestamp("2025-01-01 01:00"))})
    row = result.quality.iloc[0]
    assert row["cadence_minutes"] == 15
    assert row["missing_internal_intervals"] == 1
    assert row["complete_days"] == 1
    assert row["cadence_status"] == "gaps"
    assert row["coverage_pct"] == pytest.approx(191 / 192 * 100)


def test_irregular_clock_grid_does_not_guess_demand():
    times = pd.Series(
        pd.to_datetime(
            [
                "2025-01-01 00:00",
                "2025-01-01 00:15",
                "2025-01-01 00:31",
                "2025-01-01 00:45",
                "2025-01-01 01:00",
            ]
        )
    )
    assert infer_cadence(times) is None


def test_no_files_is_actionable():
    with pytest.raises(DataError, match="at least one"):
        load_dataset([])
