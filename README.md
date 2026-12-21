# MiscTools

A Streamlit site for small, independent tools. The home page at `/` links to
Electricity Analysis at `/electricity`, which compares periods and plots
electricity readings from Hebrew utility CSV exports.

## Run on Windows

Python 3.11 or newer is required. From the project directory in PowerShell:

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -e .
.\run_app.ps1
```

Open [the local site](http://127.0.0.1:8501) and choose **Electricity Analysis**.
For subsequent runs, use `run_app.ps1` or `run_app.bat`. Stop the app with Ctrl+C.
To install the test and lint tools, use `pip install -e ".[dev]"` in the virtual
environment. Install dependencies before offline use.

The local server binds to localhost and has Streamlit usage telemetry disabled.

## Deploy on Render

Push the deployment changes to [MiscTools on GitHub](https://github.com/Tsikite/MiscTools).
In the Render dashboard, create a [Blueprint](https://render.com/docs/infrastructure-as-code)
from that repository. Root-level `render.yaml` defines a single Python web
service that installs the project from `pyproject.toml`, runs Streamlit on
Render's `PORT`, and checks `/_stcore/health`. The `.python-version` file selects
Python 3.13. Open the service URL and visit `/electricity` to load the sample and
check the deployment.

The Blueprint uses Render's [Free plan](https://render.com/docs/free) for a
small initial deployment. The service has a public URL, and the Free plan can
take time to wake after inactivity.

On Render, the electricity tool accepts up to 10 MiB of CSVs per import.
Uploads and derived data are processed on the server and kept in memory for
the session. They are lost when the session or service ends. The hosted app
uses uploads or the bundled synthetic sample. The local `Assets` directory
is available only when running in local mode.

## Add a tool

Create a Streamlit script under `tool_pages/` and register it with `st.Page`
in `app.py` using a unique `url_path` such as `unit-converter`. Add a home
page link using `st.page_link` and keep the tool's processing and data access
in its own module or package. Prefix custom session-state keys with the tool
name, and use session-scoped caches for user data. Put distributable sample
data in the tool's package and include it in `pyproject.toml`. For any future
tool that needs durable writes, use external storage because Render's default
filesystem is ephemeral.

## Explore your data

1. Choose **Load sample data** to try the tool, or upload exports and click
   **Load / merge files**. When running locally, you can also select CSVs from
   `Assets`. The first local CSV loads automatically when you open the tool.
2. Select meters, reading type, and inclusive start/end dates in the sidebar.
   The default is separate meter series, not a sum.
3. Choose one to four **Chart panels**. Each panel has its own analysis and
   aggregation controls; shared filters update all panels.
4. Hover for details, zoom, toggle legend entries, and reset axes with Plotly.
   Consumption graphs show live per-meter and overall kWh totals for the visible
   time interval, updating with zoom/pan and legend visibility. Use the chart's
   camera button to download a PNG.
5. Expand an analysis table to download its CSV. The selection-summary section
   also exports the underlying individual source readings.

Uploaded files stay in the app session. In local mode, place files in `Assets`
to make them available after restarting.
Additional imports are merged with the currently selected local files and
uploaded files, not with hidden historical uploads.

**Combining meters is opt-in.** Only combine meters you know measure independent
supplies. Similar readings do not establish whether meters overlap. Combined
energy excludes any timestamp missing a selected contributor; incomplete
contributions are not treated as zero. The source-readings download still
preserves each meter individually.

## Supported input

The file must be comma-separated UTF-8 (a BOM is accepted), with these headers
in any order:

| Export header | Meaning |
|---|---|
| קוד ומספר מונה | Meter identifier, retained as text |
| סוג מונה | צריכה / consumption or ייצור / production |
| תאריך | Day/month/year, for example `04/11/2025` |
| מועד תחילת הפעימה | Local interval start, for example `0:15` |
| צריכה/ייצור בקוט"ש | Interval energy in kWh, not a cumulative meter register |

Energy must be finite and nonnegative. Blank values, invalid dates, unknown
types, malformed rows, and unsupported schemas are rejected with source/row
details. The app does not silently discard invalid readings.

The reading identity is **meter + reading type + timestamp**. Exact duplicates
are removed and counted. Conflicting values reject the whole new import;
the previous valid dataset remains visible with an explicit warning. Identical
values on different meters are never deduplicated. Consumption and production
are kept separate; the app does not infer net consumption.

Dates retain their recorded local clock time. Timezone offsets and daylight-saving
corrections are not guessed. Repeated local timestamps are handled as duplicate
or conflicting readings, not automatically assigned different UTC offsets.

Cadence is inferred only when at least four readings establish a consistent
midnight-aligned grid: a unique modal interval, at least half the adjacent
differences at that interval, other gaps exact multiples, and an interval that
divides a day. Ambiguous series still support observed-energy analysis, but not
guessed demand or completeness. Combined mode requires matching validated cadences.

## Analyses and definitions

| Tool | Interpretation |
|---|---|
| Consumption | Sum of observed interval kWh by calendar hour, day, week, month, or year, plus live visible-range energy totals. |
| Period comparison | Selected start/end dates versus the same dates shifted back by one day, week, month, or year. Resolution is independently hour, day, or month. |
| Weekdays/weekends | Average kWh per **complete** eligible day, alongside totals and sample counts. |
| Weekday/hour heatmap | Mean observed interval energy or mean interval-average demand per weekday/hour; hover shows the number of readings. |
| Recurring high/low | Repeated weekday/clock slots meeting per-series percentile and recurrence criteria. |
| Unusual usage | Heuristic deviations from the same series' weekday/clock-slot median and median absolute deviation (MAD). |
| Zero-usage runs | Consecutive observed zero intervals; gaps break runs. This does not prove an outage. |
| Baseload / overnight | Low percentile of interval-average demand and energy within a configurable overnight window. No appliance identification is implied. |
| Load-duration curve | Interval-average demand sorted from high to low, plotted against observed duration. Also lists the highest-demand intervals. |
| Energy-charge estimate | Observed kWh multiplied by a manually entered flat price, with a user-supplied currency label. |

Defaults: **Sunday-start weeks** and **Friday/Saturday weekends**, configurable
in the sidebar. Date filters include the whole end date. Months and years use
calendar boundaries, not fixed 30/365-day windows. Prior-year leap-day endpoints
are clamped to 28 February with an explanatory notice.

### Period comparison

Set **Start date** and **End date** under **Shared filters**, then select
**Shift both dates back by** in a Period comparison panel. This subtracts exactly
one day, seven days, one calendar month, or one calendar year from **both** dates.
It does not subtract the length of your selected interval.

For example, **1-3 November 2026** with **Month** compares against
**1-3 October 2026**. Choose **Resolution: 15 min** for 288 quarter-hour points,
**Hour** for 72 hourly points per interval,
**Day** for three daily points, or **Month** for one partial-calendar-month point.

The selected interval is **solid** and the earlier interval is **dashed**, with
the same color for each meter. Earlier points are aligned onto the selected
timeline so the patterns overlay; hover shows each point's original calendar
date. Both complete date ranges are printed above the graph.

Month resolution uses calendar-month buckets, which may be partial at the
selection boundaries. Month/year shifts clamp nonexistent endpoint dates to
the earlier month's last day and show a notice. If this changes the number of
days, use complete-day averages in the summary instead of raw totals alone.
Missing earlier data stays blank, not zero.

Custom ranges, previous equal-length periods, and weekday/weekend comparisons
remain available under **Other comparison options**.

Choose **15 min** or **Hour** in a consumption panel's Aggregation control for
quarter-hour or hourly kWh. Fifteen-minute aggregation requires source intervals
that divide 15 minutes; hourly aggregation requires intervals that divide one
hour. Longer or incompatible readings are not split or interpolated.

Enable **Show moving-average trend** to add a thick, contrasting foreground trend
for each visible meter, with the original traces dimmed behind it. Dense views
use lines rather than point markers while trends are enabled to stay responsive.
The centered window defaults to **5 smoothing points** and is adjustable from
1 to 31, including even values. **Each smoothing point spans four aggregation
buckets**, so 4 points at 15 min aggregation average 16 quarter-hour buckets
(4 hours), while 3 points at Day aggregation average 12 daily buckets (12 days).
The UI shows the effective bucket count and duration. Smaller windows track
changes more closely; larger windows smooth more. At the visible range's edges
or next to missing buckets, the window uses fewer buckets; missing buckets remain
gaps and smoothing does not cross them. Trends update with zoom, aggregation, and legend visibility
without changing the original readings or kWh totals. These are descriptive
moving averages, not forecasts.

The total below each consumption graph follows its visible **horizontal** time
interval and excludes hidden legend entries. It sums original readings whose
start times lie within that interval (start inclusive, end exclusive), not
coarse day/month/year buckets. Partial readings are not prorated. Vertical zoom
does not exclude readings. Resetting axes restores the full sidebar date range.
This also applies while displaying estimated charges: the live total stays in
kWh. Missing coverage is labelled as an observed subtotal; no visible readings
means N/A, while observed zero use remains zero. CSV downloads still follow the
sidebar dates, not the chart's temporary zoom.

**Coverage matters.** Missing consumption stays unknown, not zero. Empty buckets
are blank and break chart lines. Calendar coverage compares available complete
intervals with the full calendar bucket; selection coverage uses only selected
dates. Partial first/last weeks, months, or years are marked even when selected
dates are complete. Daily averages use complete days only and include observed
zero-use days. If no day is complete, the average is unavailable. Totals are
never extrapolated to fill missing periods.

Period changes are selected minus earlier (or weekdays minus weekends).
Percentage changes are unavailable if the earlier baseline is zero or missing.
For unequal period lengths or weekday/weekend comparisons, use the
daily average and complete-day counts rather than raw totals alone.

**kWh is not kW.** A 1 kWh reading over 15 minutes represents **4 kW average
demand during that interval**, not a 4 kW instantaneous peak. Demand calculations
use the validated cadence. Load-duration charts may thin display points, while
calculations and CSV downloads retain full resolution.

Recurring patterns default to upper/lower 90th/10th percentiles, at least three
qualifying days, and 30% recurrence. The denominator is distinct observed days
for that weekday/clock slot, not every calendar day. Qualifying high values must
also exceed the median; low values must be below it, so constant usage does not
become both a recurring high and low. Each reported window is one reading interval.

Unusual-usage detection defaults to at least four same-weekday/time-slot
observations and an absolute robust score above four:
`abs(value - median) / (1.4826 * MAD)`. If MAD is zero, a nonzero departure
(above floating-point tolerance) is flagged explicitly as departure from a
constant baseline, not assigned an artificial score. Baselines use the selected
date range. Flags are exploratory, not diagnoses or fault guarantees.

Flat-rate charges exclude standing charges, taxes, and time-of-use billing.
No rate is assumed; enter one to enable estimates. A zero rate is valid.

## Development

```powershell
.\.venv\Scripts\python.exe -m pytest -q
.\.venv\Scripts\python.exe -m ruff check .
.\.venv\Scripts\python.exe -m ruff format --check .
node --test tests\test_visible_total.mjs
```

The analysis and parsing modules can be tested independently of Streamlit.
Tests use synthetic data, not private exports. Node.js is only needed to run the
small browser-calculation test suite, not to run the Python app. Raw CSVs, environments, and
caches are ignored by Git; do not force-add personal meter data.

Not included: forecasting, weather/holiday integrations, appliance identification,
cumulative register imports, generic CSV mapping, time-of-use tariffs, cloud
hosting, upload persistence, or linked brush selections across panels.
