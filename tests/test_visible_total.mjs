import assert from "node:assert/strict";
import { resolve } from "node:path";
import test from "node:test";
import { pathToFileURL } from "node:url";

const { axisMilliseconds, prepareSeries, visibleTotals, movingAverage, consumptionTraces } = await import(
    pathToFileURL(resolve("electricity_analysis", "visible_total.mjs")).href
);
test("trends render in front of SVG and WebGL sources with distinct contrasting styles", () => {
    const sources = [
        { type: "scattergl", name: "A", mode: "lines+markers", line: { color: "#167D8D" } },
        { type: "scatter", name: "B", mode: "lines+markers", line: { color: "#D77832" } },
    ];
    const payload = {
        figure: { data: sources, layout: { yaxis: { title: { text: "kWh" } } } },
        fit: true, fit_window: 5, fit_bucket_window: 20,
        fit_series: [{ name: "A" }, { name: "B" }],
    };
    const traces = consumptionTraces(payload);
    const raw = traces.slice(0, 2);
    const trends = traces.slice(2);
    assert(traces.every(trace => trace.type === "scatter"));
    assert(trends.every(trend => raw.every(trace => trend.zorder > trace.zorder)));
    assert(trends.every(trend => raw.every(trace => trend.line.color !== trace.line.color)));
    assert.notEqual(trends[0].line.color, trends[1].line.color);
    assert(raw.every(trace => trace.opacity < 1));
    assert.equal(raw[0].mode, "lines");
    assert.equal(raw[1].mode, sources[1].mode);
    assert.equal(sources[0].type, "scattergl");
    assert.equal(sources[0].opacity, undefined);
    assert.deepEqual(consumptionTraces({ ...payload, fit: false }), sources);
});
test("centered moving average follows local changes with adjustable smoothing", () => {
    const x = [0, 1, 2, 3, 4, 5, 6];
    const y = [0, 0, 9, 0, 0, 0, 9];
    assert.deepEqual(movingAverage(x, y, 3), { x, y: [0, 3, 3, 3, 0, 3, 4.5] });
    assert.deepEqual(movingAverage(x, y, 5), { x, y: [3, 2.25, 1.8, 1.8, 3.6, 2.25, 3] });
});
test("scaled windows average 16 quarter-hour buckets or 12 daily buckets", () => {
    for (const [minutes, window, expected] of [[15, 16, 261.5], [1440, 12, 252.16666666666666]]) {
        const x = Array.from({ length: 32 }, (_, i) => i * minutes * 60_000);
        const y = x.map((_, i) => i * i);
        const fit = movingAverage(x, y, window);
        assert.equal(fit.y[16], expected);
        assert(fit.y.every(Number.isFinite));
    }
});
test("smoothing preserves gaps without averaging across them", () => {
    assert.deepEqual(movingAverage([0, 1, 2, 3, 4], [0, 6, null, 30, 0], 4),
        { x: [0, 1, 2, 3, 4], y: [3, 3, null, 15, 15] });
    assert.deepEqual(movingAverage([0, 1], [null, null], 3),
        { x: [0, 1], y: [null, null] });
});
test("zoomed smoothing excludes outside points and handles short or empty ranges", () => {
    assert.deepEqual(movingAverage([0, 1, 2, 3], [100, 0, 6, 100], 4, 1, 3),
        { x: [1, 2], y: [3, 3] });
    assert.deepEqual(movingAverage([0], [0], 5), { x: [0], y: [0] });
    assert.deepEqual(movingAverage([0], [0], 5, 1, 2), { x: [], y: [] });
});
test("invalid smoothing inputs report errors", () => {
    assert.throws(() => movingAverage([0], [], 3), /do not match/);
    for (const window of [0, -1, 1.5, NaN]) {
        assert.throws(() => movingAverage([0], [1], window), /positive integer/);
    }
    assert.throws(() => movingAverage([0, 0], [1, 2], 3), /strictly ordered/);
    assert.throws(() => movingAverage([0], [NaN], 3), /Invalid value/);
});
const start = Date.UTC(2025, 0, 1);
const quarter = 15 * 60_000;
function series(name, energy, cadence = quarter) {
    return {
        name, energy_kwh: energy, timestamps: energy.map((_, i) => start + i * quarter),
        cadence_ms: cadence,
    };
}

test("zoomed hour sums original readings with an exclusive right boundary", () => {
    const data = prepareSeries([series("A", [1, 2, 3, 4, 100])]);
    const result = visibleTotals(data, start, start + 4 * quarter, new Set(["A"]));
    assert.equal(result.kwh, 10);
    assert.equal(result.rows[0].readings, 4);
    assert.equal(result.rows[0].expected, 4);
    assert.equal(result.incomplete, false);
    assert.equal(visibleTotals(data, start + quarter, start + 3 * quarter, new Set(["A"])).kwh, 5);
});

test("legend visibility excludes hidden meters and handles all hidden", () => {
    const data = prepareSeries([series("A", [1, 1]), series("B", [2, 2])]);
    assert.equal(visibleTotals(data, start, start + 2 * quarter, new Set(["A", "B"])).kwh, 6);
    assert.equal(visibleTotals(data, start, start + 2 * quarter, new Set(["B"])).kwh, 4);
    const none = visibleTotals(data, start, start + 2 * quarter, new Set());
    assert.equal(none.kwh, null);
    assert.deepEqual(none.rows, []);
});

test("observed zero is not confused with missing or outside-range energy", () => {
    const data = prepareSeries([series("A", [0, null, 2])]);
    assert.equal(visibleTotals(data, start, start + quarter, new Set(["A"])).kwh, 0);
    const missing = visibleTotals(data, start + quarter, start + 2 * quarter, new Set(["A"]));
    assert.equal(missing.kwh, null);
    assert.equal(missing.incomplete, true);
    assert.equal(visibleTotals(data, start - 2 * quarter, start, new Set(["A"])).kwh, null);
});

test("subtotal warns for absent series, incomplete contributors, and unknown cadence", () => {
    const data = prepareSeries([series("A", [1, null]), series("B", [])]);
    const result = visibleTotals(data, start, start + 2 * quarter, new Set(["A", "B"]));
    assert.equal(result.kwh, 1);
    assert.equal(result.incomplete, true);
    assert.equal(result.rows[1].kwh, null);
    const unknown = prepareSeries([series("C", [1, 2], null)]);
    assert.equal(visibleTotals(unknown, start, start + 2 * quarter, new Set(["C"])).incomplete, true);
});

test("panning and resetting use the requested window without proration", () => {
    const data = prepareSeries([series("A", [1, 2, 3, 4])]);
    assert.equal(visibleTotals(data, start + quarter / 2, start + 2 * quarter, new Set(["A"])).kwh, 2);
    assert.equal(visibleTotals(data, start + 2 * quarter, start + 4 * quarter, new Set(["A"])).kwh, 7);
    assert.equal(visibleTotals(data, start, start + 4 * quarter, new Set(["A"])).kwh, 10);
});

test("recorded wall times are parsed consistently across browser timezones and DST", () => {
    const expected = Date.UTC(2025, 2, 28, 2, 15, 0, 125);
    for (const zone of ["UTC", "Asia/Jerusalem", "America/New_York"]) {
        process.env.TZ = zone;
        assert.equal(axisMilliseconds("2025-03-28 02:15:00.125"), expected);
        assert.equal(axisMilliseconds("2025-03-28T02:15:00.125Z"), expected);
        assert.equal(axisMilliseconds("2025-01-01"), start);
    }
    assert.throws(() => axisMilliseconds("invalid date"), /Unrecognized/);
});

test("invalid inputs fail explicitly rather than producing a success-shaped total", () => {
    assert.throws(() => prepareSeries([series("A", [NaN])]), /Invalid energy/);
    assert.throws(
        () => prepareSeries([{ ...series("A", [1, 2]), timestamps: [start, start] }]),
        /strictly ordered/
    );
});
