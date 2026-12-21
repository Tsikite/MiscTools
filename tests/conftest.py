import csv
import io

import pandas as pd
import pytest

from electricity_analysis.data import HEADERS, load_dataset


@pytest.fixture
def csv_content():
    def build(rows, headers=None):
        output = io.StringIO(newline="")
        writer = csv.writer(output)
        writer.writerow(list(HEADERS) if headers is None else headers)
        writer.writerows(rows)
        return output.getvalue().encode("utf-8-sig")

    return build


@pytest.fixture
def dataset_for(csv_content):
    def build(start="2025-01-01", days=2, meters=None, missing=None, overrides=None):
        meters = {"A": 1.0} if meters is None else meters
        missing = set() if missing is None else missing
        overrides = {} if overrides is None else overrides
        rows = []
        for meter, value in meters.items():
            for timestamp in pd.date_range(start, periods=96 * days, freq="15min"):
                identity = (meter, timestamp)
                if identity not in missing:
                    rows.append(
                        (
                            meter,
                            "consumption",
                            timestamp.strftime("%d/%m/%Y"),
                            timestamp.strftime("%H:%M"),
                            overrides.get(identity, value),
                        )
                    )
        return load_dataset([("synthetic.csv", csv_content(rows))])

    return build
