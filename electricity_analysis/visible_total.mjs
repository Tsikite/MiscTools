export function axisMilliseconds(value) {
    if (typeof value === "number" && Number.isFinite(value)) return value;
    if (typeof value !== "string") throw new Error("Unrecognized chart time range.");
    const text = value.trim().replace(" ", "T");
    // Plotly's naive date-axis coordinates are recorded wall time, not browser-local DST time.
    const time = Date.parse(
        text.endsWith("Z") ? text : text.includes("T") ? `${text}Z` : `${text}T00:00:00Z`
    );
    if (!Number.isFinite(time)) throw new Error("Unrecognized chart time range.");
    return time;
}

function lowerBound(values, target) {
    let left = 0;
    let right = values.length;
    while (left < right) {
        const middle = Math.floor((left + right) / 2);
        if (values[middle] < target) left = middle + 1;
        else right = middle;
    }
    return left;
}

export function prepareSeries(series) {
    return series.map((item) => {
        if (item.timestamps.length !== item.energy_kwh.length) {
            throw new Error("Reading times and energy values do not match.");
        }
        const sums = [0];
        const counts = [0];
        item.energy_kwh.forEach((value, index) => {
            if (value !== null && (typeof value !== "number" || !Number.isFinite(value))) {
                throw new Error("Invalid energy in visible-range calculation.");
            }
            if (!Number.isFinite(item.timestamps[index]) ||
                (index > 0 && item.timestamps[index] <= item.timestamps[index - 1])) {
                throw new Error("Reading times must be finite and strictly ordered.");
            }
            sums.push(sums[index] + (value === null ? 0 : value));
            counts.push(counts[index] + (value === null ? 0 : 1));
        });
        return { ...item, sums, counts };
    });
}

export function visibleTotals(series, start, end, visibleNames) {
    const rows = series.filter((item) => visibleNames.has(item.name)).map((item) => {
        const first = lowerBound(item.timestamps, start);
        const stop = end > start ? lowerBound(item.timestamps, end) : first;
        const count = item.counts[stop] - item.counts[first];
        const expected = item.cadence_ms === null ? null : Math.max(
            0, Math.ceil(end / item.cadence_ms) - Math.ceil(start / item.cadence_ms)
        );
        return {
            name: item.name,
            kwh: count > 0 ? item.sums[stop] - item.sums[first] : null,
            readings: count,
            expected,
            incomplete: expected === null || count < expected,
        };
    });
    const observed = rows.filter((item) => item.kwh !== null);
    return {
        rows,
        kwh: observed.length ? observed.reduce((sum, item) => sum + item.kwh, 0) : null,
        incomplete: rows.some((item) => item.incomplete),
    };
}

export function movingAverage(timestamps, values, window, start = -Infinity, end = Infinity) {
    if (timestamps.length !== values.length) throw new Error("Fit times and values do not match.");
    if (!Number.isInteger(window) || window < 1) {
        throw new Error("Moving-average window must be a positive integer number of buckets.");
    }
    timestamps.forEach((time, index) => {
        if (!Number.isFinite(time) || (index > 0 && time <= timestamps[index - 1])) {
            throw new Error("Trend times must be finite and strictly ordered.");
        }
        if (values[index] !== null && !Number.isFinite(values[index])) {
            throw new Error("Invalid value in moving-average trend.");
        }
    });
    const first = lowerBound(timestamps, start);
    const stop = end > start ? lowerBound(timestamps, end) : first;
    const x = timestamps.slice(first, stop);
    const input = values.slice(first, stop);
    const y = Array(input.length).fill(null);
    const before = Math.floor(window / 2);
    const after = Math.ceil(window / 2);
    let segment = 0;
    while (segment < input.length) {
        if (input[segment] === null) { segment++; continue; }
        let last = segment;
        const sums = [0];
        while (last < input.length && input[last] !== null) {
            sums.push(sums[sums.length - 1] + input[last++]);
        }
        for (let index = segment; index < last; index++) {
            const left = Math.max(segment, index - before);
            const right = Math.min(last, index + after);
            y[index] = (sums[right - segment] - sums[left - segment]) / (right - left);
        }
        segment = last;
    }
    return { x, y };
}

export function consumptionTraces(payload) {
    if (!payload.fit) return [...payload.figure.data];
    // SVG supports explicit z-order; omit dense raw markers to keep hourly views responsive.
    const traces = payload.figure.data.map(trace => ({
        ...trace, type: "scatter", zorder: 0, opacity: 0.55,
        mode: trace.type === "scattergl" ? "lines" : trace.mode,
    }));
    const colors = ["#850044", "#002D72", "#005522", "#650080", "#004955", "#772200"];
    payload.fit_series.forEach((series, index) => {
        const color = colors[index % colors.length];
        traces.push({
            type: "scatter", zorder: 1, mode: "lines", x: [], y: [],
            name: `${series.name} - ${payload.fit_window}-point moving average (${payload.fit_bucket_window} buckets)`,
            showlegend: false,
            line: { color, dash: "solid", width: 4 },
            marker: { color, size: 3 },
            connectgaps: false,
            meta: { movingAverage: true },
            hovertemplate: `${payload.fit_window} smoothing points = ${payload.fit_bucket_window} aggregation buckets<br>${payload.figure.layout.yaxis.title.text}: %{y:.3f}<extra>%{fullData.name}</extra>`,
        });
    });
    return traces;
}

export default function visibleConsumptionTotal({ data: payload, parentElement }) {
    const data = payload.totals;
    const view = parentElement.querySelector(".consumption-view");
    view.dataset.chartKey = data.chart_key;
    const plot = document.createElement("div");
    plot.className = "consumption-plot";
    parentElement.querySelector(".consumption-plot-host").replaceChildren(plot);
    const total = parentElement.querySelector(".total");
    const range = parentElement.querySelector(".range");
    const meters = parentElement.querySelector(".meters");
    const warning = parentElement.querySelector(".warning");
    const prepared = prepareSeries(data.series);
    const format = (value) => value === null ? "N/A" : value.toLocaleString(
        "en-US", { minimumFractionDigits: 2, maximumFractionDigits: 2 }
    ) + " kWh";
    const clock = (value) => new Date(value).toISOString().replace("T", " ")
        .replace(/Z$/, "").replace(/\.000$/, "");
    let graph = null;
    let failed = false;
    let disposed = false;
    let fitting = false;
    let pendingFit = false;
    const sourceCount = payload.figure.data.length;
    const traces = consumptionTraces(payload);

    function showError(error) {
        if (disposed) return;
        failed = true;
        total.textContent = "Visible total unavailable";
        warning.textContent = error.message;
        warning.hidden = false;
        console.error("Visible consumption total:", error);
    }

    function update() {
        if (!graph || failed || disposed) return;
        try {
            const axis = graph.layout?.xaxis;
            let start = data.start_ms;
            let end = data.end_ms;
            let fitStart = -Infinity;
            let fitEnd = Infinity;
            if (axis?.autorange === false && Array.isArray(axis.range)) {
                const bounds = axis.range.map(axisMilliseconds).sort((a, b) => a - b);
                [fitStart, fitEnd] = bounds;
                start = Math.max(start, bounds[0]);
                end = Math.min(end, bounds[1]);
            }
            const visible = new Set(graph.data.slice(0, sourceCount).filter(
                (trace) => trace.visible !== false && trace.visible !== "legendonly"
            ).map((trace) => trace.name));
            const result = visibleTotals(prepared, start, end, visible);
            total.textContent = format(result.kwh);
            range.textContent = end > start
                ? `${clock(start)} to ${clock(end)} (recorded local time; end exclusive)`
                : "Visible range does not overlap the selected dates.";
            meters.replaceChildren();
            result.rows.forEach((row) => {
                const line = document.createElement("div");
                line.textContent = `${row.name}: ${format(row.kwh)} (${row.readings.toLocaleString()} readings)`;
                meters.appendChild(line);
            });
            warning.hidden = result.rows.length > 0 && !result.incomplete;
            warning.textContent = result.rows.length === 0
                ? "No meter traces are visible. Re-enable a legend entry to show its total."
                : "Observed subtotal only: some readings are missing or coverage is unknown. Missing values are not zero.";
            if (payload.fit && fitting) pendingFit = true;
            if (payload.fit && !fitting) {
                const fits = payload.fit_series.map(
                    series => movingAverage(
                        series.timestamps, series.values, payload.fit_bucket_window, fitStart, fitEnd
                    )
                );
                fitting = true;
                Plotly.restyle(graph, {
                    x: fits.map(fit => fit.x.map(value => new Date(value).toISOString())),
                    y: fits.map(fit => fit.y),
                    mode: fits.map(fit => fit.x.length > 1000 ? "lines" : "lines+markers"),
                    visible: payload.fit_series.map(series => visible.has(series.name)),
                }, fits.map((_, index) => sourceCount + index))
                    .then(() => {
                        fitting = false;
                        if (pendingFit) { pendingFit = false; update(); }
                    })
                    .catch(error => { fitting = false; showError(error); });
            }
        } catch (error) {
            showError(error);
        }
    }

    function restyleUpdate([, indices]) {
        if (indices.some(index => index < sourceCount)) update();
    }

    Plotly.newPlot(plot, traces, payload.figure.layout, payload.config).then((next) => {
        if (disposed) {
            Plotly.purge(next);
            return;
        }
        graph = next;
        graph.on("plotly_relayout", update);
        graph.on("plotly_restyle", restyleUpdate);
        update();
    }).catch(showError);

    let lastWidth = 0;
    const observer = new ResizeObserver(([entry]) => {
        const bounds = plot.getBoundingClientRect();
        if (!disposed && graph && plot.isConnected && bounds.width > 0 && bounds.height > 0 &&
            Math.abs(entry.contentRect.width - lastWidth) > 0.5) {
            lastWidth = entry.contentRect.width;
            Plotly.Plots.resize(graph).catch(showError);
        }
    });
    observer.observe(view);
    return () => {
        disposed = true;
        observer.disconnect();
        if (graph) {
            graph.removeListener("plotly_relayout", update);
            graph.removeListener("plotly_restyle", restyleUpdate);
        }
        Plotly.purge(plot);
        graph = null;
    };
}
