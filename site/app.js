import * as Plot from "https://cdn.jsdelivr.net/npm/@observablehq/plot@0.6.16/+esm";

const DATASETS = [
  "meta", "monthly_price", "daily_price", "hourly_profile", "duration_curve", "spikes",
  "spikes_by_year", "current_mix", "fuel_mix_by_price_band", "renewables_trend",
  "data_quality", "coverage",
];
const SEASONS = ["Winter", "Spring", "Summer", "Fall"];
const BANDS = ["Top 5% price hours", "Other hours"];
const TZ = "America/Edmonton";
// One geometry for every chart so plot areas line up across cards.
const CHART_H = 260;
const LABEL_COL = 140; // left margin of horizontal bar charts (fuel names)

const root = document.querySelector(".viz-root");
const $ = (id) => document.getElementById(id);
const css = (name) => getComputedStyle(root).getPropertyValue(name).trim();
const series = (i) => css(`--series-${i}`);

// ---------- formatting ----------
const nf0 = new Intl.NumberFormat("en-CA", { maximumFractionDigits: 0 });
const nf2 = new Intl.NumberFormat("en-CA", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
const price = (v) => (v == null ? "–" : `$${nf2.format(v)}`);
const priceAxis = (v) => `$${nf0.format(v)}`;
const mw = (v) => (v == null ? "–" : `${nf0.format(v)} MW`);
const pct = (v, d = 0) => (v == null ? "–" : `${(v * 100).toFixed(d)}%`);
const monthFmt = new Intl.DateTimeFormat("en-CA", { month: "short", year: "numeric", timeZone: "UTC" });
const dayFmt = new Intl.DateTimeFormat("en-CA", { month: "short", day: "numeric", year: "numeric", timeZone: "UTC" });
const localFmt = new Intl.DateTimeFormat("en-CA", {
  month: "short", day: "numeric", year: "numeric", hour: "numeric", minute: "2-digit", timeZone: TZ,
  timeZoneName: "short",
});
// Dates from the warehouse: "2024-03-01T00:00:00.000Z", "2024-03-01" or local NTZ "2024-03-01T14:00:00.000".
const ymd = (s) => {
  const [y, m, d] = s.slice(0, 10).split("-").map(Number);
  return new Date(Date.UTC(y, m - 1, d));
};
const localLabel = (s) => s.slice(0, 16).replace("T", " ");

// ---------- shared chart pieces ----------
function base(el, extra = {}) {
  return {
    width: Math.max(300, el.clientWidth),
    height: CHART_H,
    marginTop: 24,
    marginRight: 16,
    marginBottom: 32,
    marginLeft: 56,
    style: {
      background: "transparent",
      color: css("--text-secondary"),
      fontFamily: "system-ui, -apple-system, 'Segoe UI', sans-serif",
      fontSize: "12px",
      overflow: "visible",
    },
    ...extra,
  };
}
const grid = () => Plot.gridY({ stroke: css("--grid"), strokeOpacity: 1 });
const baseline = () => Plot.ruleY([0], { stroke: css("--axis") });
const tipStyle = () => ({ fill: css("--surface-1"), stroke: css("--axis") });

function render(el, plot) {
  el.replaceChildren(plot);
  return plot;
}
function empty(el, message) {
  el.innerHTML = `<div class="empty">${message}</div>`;
}
function legend(entries) {
  const div = document.createElement("div");
  div.className = "legend";
  for (const [label, color] of entries) {
    const item = document.createElement("span");
    item.innerHTML = `<span class="key" style="background:${color}"></span>${label}`;
    div.append(item);
  }
  return div;
}

/** Table view: every chart's numbers are available as text, not only as color. */
function table(id, rows, cols) {
  const head = cols.map((c) => `<th class="${c.num ? "num" : ""}">${c.label}</th>`).join("");
  const body = rows
    .map((r) => `<tr>${cols.map((c) => `<td class="${c.num ? "num" : ""}">${(c.fmt || String)(r[c.key])}</td>`).join("")}</tr>`)
    .join("");
  $(id).innerHTML = `<table><thead><tr>${head}</tr></thead><tbody>${body}</tbody></table>`;
}

// Columns get a 4px rounded data-end and a square base: a rounded bar plus a square
// half-height bar over its base.
const barInset = (width, n, max = 24) => Math.max(0, ((width - 70) / n) * 0.8 / 2 - max / 2);

// ---------- charts ----------
function monthly(D) {
  const el = $("chart-monthly");
  const data = D.monthly_price.map((d) => ({ ...d, date: ymd(d.month) }));
  const peak = data.reduce((a, b) => (b.avg_price > a.avg_price ? b : a));
  const c = series(1);
  render(el, Plot.plot(base(el, {
    y: { label: "$/MWh", tickFormat: priceAxis, nice: true },
    x: { label: null, type: "utc" },
    marks: [
      grid(),
      Plot.areaY(data, { x: "date", y: "avg_price", fill: c, fillOpacity: 0.1 }),
      Plot.lineY(data, { x: "date", y: "avg_price", stroke: c, strokeWidth: 2, strokeLinejoin: "round", strokeLinecap: "round" }),
      baseline(),
      Plot.dot([peak], { x: "date", y: "avg_price", r: 4, fill: c, stroke: css("--surface-1"), strokeWidth: 2 }),
      Plot.text([peak], {
        x: "date", y: "avg_price", dx: 8, textAnchor: "start", fill: css("--text-primary"),
        text: (d) => `${monthFmt.format(d.date)}: ${price(d.avg_price)}`,
      }),
      Plot.ruleX(data, Plot.pointerX({ x: "date", stroke: css("--axis") })),
      Plot.dot(data, Plot.pointerX({ x: "date", y: "avg_price", r: 4, fill: c, stroke: css("--surface-1"), strokeWidth: 2 })),
      Plot.tip(data, Plot.pointerX({
        x: "date", y: "avg_price", ...tipStyle(),
        title: (d) => `${monthFmt.format(d.date)}\nAverage ${price(d.avg_price)}\nOn-peak ${price(d.on_peak_avg)}, off-peak ${price(d.off_peak_avg)}\nHighest hour ${price(d.max_price)}`,
      })),
    ],
  })));
  table("table-monthly", [...data].reverse(), [
    { key: "date", label: "Month", fmt: (v) => monthFmt.format(v) },
    { key: "avg_price", label: "Average", fmt: price, num: true },
    { key: "on_peak_avg", label: "On-peak", fmt: price, num: true },
    { key: "off_peak_avg", label: "Off-peak", fmt: price, num: true },
    { key: "max_price", label: "Highest hour", fmt: price, num: true },
  ]);
}

let dayType = "Weekday";
function profile(D) {
  const el = $("chart-profile");
  const data = D.hourly_profile.filter((d) => d.day_type === dayType);
  const colors = SEASONS.map((_, i) => series(i + 1));
  // Seasons converge late in the day, so end labels would detach from their lines:
  // identity comes from the legend (and the tooltip names the season).
  const plot = Plot.plot(base(el, {
    y: { label: "$/MWh", tickFormat: priceAxis, nice: true, zero: true },
    x: { label: "Hour ending", ticks: [1, 6, 12, 18, 24] },
    color: { domain: SEASONS, range: colors },
    marks: [
      grid(),
      Plot.lineY(data, { x: "hour_ending", y: "avg_price", stroke: "season", strokeWidth: 2, strokeLinejoin: "round", strokeLinecap: "round" }),
      baseline(),
      Plot.ruleX(data, Plot.pointerX({ x: "hour_ending", stroke: css("--axis") })),
      Plot.tip(data, Plot.pointer({
        x: "hour_ending", y: "avg_price", ...tipStyle(),
        title: (d) => `${d.season}, HE${String(d.hour_ending).padStart(2, "0")}\nAverage ${price(d.avg_price)}\nMedian ${price(d.median_price)}`,
      })),
    ],
  }));
  el.replaceChildren(legend(SEASONS.map((s, i) => [s, colors[i]])), plot);
  table("table-profile", data, [
    { key: "season", label: "Season" },
    { key: "hour_ending", label: "Hour ending", num: true },
    { key: "avg_price", label: "Average", fmt: price, num: true },
    { key: "median_price", label: "Median", fmt: price, num: true },
  ]);
}

function duration(D) {
  const el = $("chart-duration");
  const years = [...new Set(D.duration_curve.map((d) => d.year))].sort();
  // Chronological, fixed order: a year keeps its color as new years are added (max 8 slots).
  const shown = years.slice(-8);
  const colors = shown.map((_, i) => series(i + 1));
  const data = D.duration_curve.filter((d) => shown.includes(d.year)).map((d) => ({ ...d, yearLabel: String(d.year) }));
  const plot = Plot.plot(base(el, {
    y: { label: "$/MWh", tickFormat: priceAxis, nice: true },
    x: { label: "% of hours", ticks: [0, 25, 50, 75, 100] },
    color: { domain: shown.map(String), range: colors },
    marks: [
      grid(),
      Plot.lineY(data, { x: "pct_of_hours", y: "price_exceeded", stroke: "yearLabel", strokeWidth: 2, strokeLinejoin: "round" }),
      baseline(),
      Plot.tip(data, Plot.pointer({
        x: "pct_of_hours", y: "price_exceeded", ...tipStyle(),
        title: (d) => `${d.year}: price above ${price(d.price_exceeded)}\nin ${d.pct_of_hours}% of hours`,
      })),
    ],
  }));
  el.replaceChildren(legend(shown.map((y, i) => [String(y), colors[i]])), plot);
  const pick = [1, 5, 10, 25, 50, 75, 90];
  table("table-duration", shown.map((y) => {
    const row = { year: y };
    for (const p of pick) row[`p${p}`] = D.duration_curve.find((d) => d.year === y && d.pct_of_hours === p)?.price_exceeded;
    return row;
  }), [{ key: "year", label: "Year" }, ...pick.map((p) => ({ key: `p${p}`, label: `Top ${p}%`, fmt: price, num: true }))]);
}

function spikes(D) {
  const el = $("chart-spikes");
  const data = D.spikes_by_year.map((d) => ({ ...d, yearLabel: String(d.year) }));
  if (D.spikes.length) $("p99").textContent = price(D.spikes[0].p99_threshold);
  const width = Math.max(300, el.clientWidth);
  const inset = barInset(width, data.length);
  const c = series(1);
  render(el, Plot.plot(base(el, {
    y: { label: "Spikes", nice: true },
    x: { label: null, padding: 0.2, type: "band" },
    marks: [
      grid(),
      Plot.barY(data, { x: "yearLabel", y: "episodes", fill: c, rx: 4, insetLeft: inset, insetRight: inset }),
      // square the base of each rounded column
      Plot.barY(data, { x: "yearLabel", y1: 0, y2: (d) => d.episodes / 2, fill: c, insetLeft: inset, insetRight: inset }),
      baseline(),
      Plot.text(data, { x: "yearLabel", y: "episodes", text: (d) => nf0.format(d.episodes), dy: -8, fill: css("--text-primary") }),
      Plot.tip(data, Plot.pointerX({
        x: "yearLabel", y: "episodes", ...tipStyle(),
        title: (d) => `${d.year}: ${d.episodes} spikes, ${d.spike_hours} hours in total`,
      })),
    ],
  })));
  table("table-spikes", D.spikes.slice(0, 10), [
    { key: "episode_start_mpt", label: "Start", fmt: localLabel },
    { key: "duration_hours", label: "Hours", num: true },
    { key: "avg_price", label: "Average", fmt: price, num: true },
    { key: "peak_price", label: "Peak", fmt: price, num: true },
  ]);
}

function currentMix(D) {
  const el = $("chart-mix");
  const data = D.current_mix.filter((d) => d.net_generation_mw != null);
  if (!data.length) return empty(el, "No generation snapshot yet.");
  $("mix-sub").textContent = `Hour starting ${localLabel(data[0].interval_start_mpt)}, MW`;
  const c = series(1);
  const order = [...data].sort((a, b) => b.net_generation_mw - a.net_generation_mw).map((d) => d.fuel_name);
  render(el, Plot.plot(base(el, {
    marginLeft: LABEL_COL,
    marginRight: 56,
    x: { label: "MW", nice: true, grid: false },
    y: { label: null, domain: order, padding: 0.3 },
    marks: [
      Plot.gridX({ stroke: css("--grid"), strokeOpacity: 1 }),
      Plot.barX(data, { y: "fuel_name", x: "net_generation_mw", fill: c, rx: 4 }),
      Plot.barX(data, { y: "fuel_name", x1: 0, x2: (d) => d.net_generation_mw / 2, fill: c }),
      Plot.ruleX([0], { stroke: css("--axis") }),
      Plot.text(data, { y: "fuel_name", x: "net_generation_mw", text: (d) => nf0.format(d.net_generation_mw), dx: 6, textAnchor: "start", fill: css("--text-primary") }),
      Plot.tip(data, Plot.pointerY({
        y: "fuel_name", x: "net_generation_mw", ...tipStyle(),
        title: (d) => `${d.fuel_name}: ${mw(d.net_generation_mw)}\n${pct(d.generation_share, 1)} of generation\nCapability ${mw(d.capability_mw)}`,
      })),
    ],
  })));
  table("table-mix", data, [
    { key: "fuel_name", label: "Fuel" },
    { key: "net_generation_mw", label: "Output", fmt: mw, num: true },
    { key: "capability_mw", label: "Capability", fmt: mw, num: true },
    { key: "generation_share", label: "Share", fmt: (v) => pct(v, 1), num: true },
  ]);
}

function collectingNote(D, what) {
  const fm = D.coverage.find((c) => c.dataset === "fuel_mix");
  const since = fm?.first_mpt ? dayFmt.format(ymd(fm.first_mpt)) : "recently";
  return `Not enough data yet. Generation by fuel has been recorded since ${since}. ${what}`;
}

function priceBand(D) {
  const el = $("chart-band");
  const data = D.fuel_mix_by_price_band;
  const hoursIn = (band) => data.find((d) => d.price_band === band)?.hours ?? 0;
  const [hoursTop, hoursOther] = BANDS.map(hoursIn);
  $("band-sub").textContent =
    `Most expensive 5% vs other hours (${nf0.format(hoursTop)} and ${nf0.format(hoursOther)} hours so far)`;
  if (hoursTop < 5) {
    $("table-band").textContent = "No data yet.";
    return empty(el, collectingNote(D, `High-price hours recorded: ${hoursTop} of 5 needed.`));
  }
  const colors = [series(1), series(2)];
  const fuels = [...new Set(data.map((d) => d.fuel_name))];
  const plot = Plot.plot(base(el, {
    marginLeft: LABEL_COL,
    x: { label: "Share of generation", tickFormat: (v) => pct(v), nice: true },
    // Grouped bars: one row per fuel (fy), one bar per price band inside it (y).
    fy: { label: null, domain: fuels, axis: "left", padding: 0.2 },
    y: { axis: null, domain: BANDS, padding: 0.05 },
    color: { domain: BANDS, range: colors },
    marks: [
      Plot.gridX({ stroke: css("--grid"), strokeOpacity: 1 }),
      Plot.barX(data, { fy: "fuel_name", y: "price_band", x: "avg_generation_share", fill: "price_band", rx: 2 }),
      Plot.ruleX([0], { stroke: css("--axis") }),
      Plot.tip(data, Plot.pointerY({ fy: "fuel_name", y: "price_band", x: "avg_generation_share", ...tipStyle(), title: (d) => `${d.fuel_name}\n${d.price_band}: ${pct(d.avg_generation_share, 1)}` })),
    ],
  }));
  el.replaceChildren(legend(BANDS.map((b, i) => [b, colors[i]])), plot);
  table("table-band", data, [
    { key: "price_band", label: "Hours" }, { key: "fuel_name", label: "Fuel" },
    { key: "avg_generation_share", label: "Share", fmt: (v) => pct(v, 1), num: true },
  ]);
}

function renewables(D) {
  const el = $("chart-renew");
  const data = D.renewables_trend.map((d) => ({ ...d, date: ymd(d.date_mpt) }));
  if (data.length < 7) {
    table("table-renew", data, [
      { key: "date", label: "Day", fmt: (v) => dayFmt.format(v) },
      { key: "renewable_share", label: "Renewable share", fmt: (v) => pct(v, 1), num: true },
    ]);
    return empty(el, collectingNote(D, `Days recorded: ${data.length} of 7 needed.`));
  }
  const keys = [["renewable_share_7d", "7 day average", series(1)], ["renewable_share_30d", "30 day average", series(2)]];
  const long = keys.flatMap(([k, label]) => data.map((d) => ({ date: d.date, value: d[k], label })));
  const plot = Plot.plot(base(el, {
    y: { label: "Share", tickFormat: (v) => pct(v), domain: [0, 1] },
    x: { type: "utc", label: null },
    color: { domain: keys.map((k) => k[1]), range: keys.map((k) => k[2]) },
    marks: [
      grid(),
      Plot.dot(data, { x: "date", y: "renewable_share", r: 2, fill: css("--axis") }),
      Plot.lineY(long, { x: "date", y: "value", stroke: "label", strokeWidth: 2 }),
      baseline(),
      Plot.tip(data, Plot.pointerX({ x: "date", y: "renewable_share", ...tipStyle(),
        title: (d) => `${dayFmt.format(d.date)}\nDay ${pct(d.renewable_share, 1)} (wind ${pct(d.wind_share, 1)}, solar ${pct(d.solar_share, 1)})\n7 day ${pct(d.renewable_share_7d, 1)}, 30 day ${pct(d.renewable_share_30d, 1)}` })),
    ],
  }));
  el.replaceChildren(legend([["Daily", css("--axis")], ...keys.map((k) => [k[1], k[2]])]), plot);
  table("table-renew", [...data].reverse(), [
    { key: "date", label: "Day", fmt: (v) => dayFmt.format(v) },
    { key: "renewable_share", label: "Day", fmt: (v) => pct(v, 1), num: true },
    { key: "renewable_share_7d", label: "7 day", fmt: (v) => pct(v, 1), num: true },
    { key: "renewable_share_30d", label: "30 day", fmt: (v) => pct(v, 1), num: true },
  ]);
}

function dataQuality(D) {
  const rows = D.data_quality;
  const failing = rows.filter((r) => r.failed_records > 0);
  const failed = failing.reduce((s, r) => s + r.failed_records, 0);
  const el = $("dq-status");
  if (!rows.length) { el.textContent = "No pipeline run recorded yet."; return; }
  const day = dayFmt.format(ymd(rows[0].run_date_mpt));
  if (!failing.length) {
    el.className = "status good";
    el.innerHTML = `<span class="icon" aria-hidden="true">✓</span><span><strong>Passed.</strong> ${rows.length} of ${rows.length} checks clean in the run on ${day}.</span>`;
  } else {
    el.className = "status warn";
    const names = failing.map((r) => `<code>${r.expectation}</code>`).join(", ");
    el.innerHTML = `<span class="icon" aria-hidden="true">▲</span><span><strong>Warning.</strong> ${rows.length - failing.length} of ${rows.length} checks clean in the run on ${day}. ${nf0.format(failed)} row${failed === 1 ? "" : "s"} failed ${names}, which only warns, so the rows are kept.</span>`;
  }
  table("table-dq", rows, [
    { key: "table_name", label: "Table" }, { key: "expectation", label: "Check" },
    { key: "passed_records", label: "Passed", fmt: (v) => nf0.format(v), num: true },
    { key: "failed_records", label: "Failed", fmt: (v) => nf0.format(v), num: true },
  ]);
}

function tiles(D) {
  const full = D.daily_price.filter((d) => d.settled_hours >= 23);
  const latest = full.at(-1);
  if (latest) {
    const day = dayFmt.format(ymd(latest.date_mpt));
    $("t-day").textContent = price(latest.avg_price);
    $("t-day-sub").textContent = day;
    // On-peak is Monday to Saturday, so after a Sunday fall back to the last day that has on-peak hours.
    const onPeak = full.findLast((d) => d.on_peak_avg_price != null);
    if (onPeak) {
      $("t-onpeak").textContent = price(onPeak.on_peak_avg_price);
      $("t-onpeak-sub").textContent = dayFmt.format(ymd(onPeak.date_mpt));
    }
    const last30 = full.slice(-30);
    $("t-30d").textContent = price(last30.reduce((s, d) => s + d.avg_price, 0) / last30.length);
    $("t-30d-sub").textContent = `${last30.length} full days`;
  }
  const mix = D.current_mix;
  if (mix.length) {
    const share = (pred) => mix.filter(pred).reduce((s, d) => s + (d.generation_share || 0), 0);
    $("t-renew").textContent = pct(share((d) => d.is_renewable));
    $("t-renew-sub").textContent = `Wind ${pct(share((d) => d.fuel_name === "Wind"))}, solar ${pct(share((d) => d.fuel_name === "Solar"))}`;
    $("t-gen").textContent = mw(mix.reduce((s, d) => s + Math.max(d.net_generation_mw || 0, 0), 0));
    $("t-gen-sub").textContent = `Hour starting ${localLabel(mix[0].interval_start_mpt).slice(11)}`;
  }
  $("updated").textContent = `Updated ${localFmt.format(new Date(D.meta.generated_at_utc))}`;
}

// ---------- boot ----------
let DATA;
function drawAll() {
  for (const fn of [monthly, profile, duration, spikes, currentMix, priceBand, renewables]) {
    try { fn(DATA); } catch (e) { console.error(fn.name, e); empty($(`chart-${{ currentMix: "mix", priceBand: "band", renewables: "renew" }[fn.name] ?? fn.name}`), "This chart could not be drawn."); }
  }
}

async function main() {
  const entries = await Promise.all(
    DATASETS.map(async (n) => [n, await (await fetch(`data/${n}.json`, { cache: "no-cache" })).json()]),
  );
  DATA = Object.fromEntries(entries);
  tiles(DATA);
  dataQuality(DATA);
  drawAll();

  for (const btn of document.querySelectorAll("[data-daytype]")) {
    btn.addEventListener("click", () => {
      dayType = btn.dataset.daytype;
      for (const b of document.querySelectorAll("[data-daytype]")) b.setAttribute("aria-pressed", String(b === btn));
      profile(DATA);
    });
  }
  let t;
  const redraw = () => { clearTimeout(t); t = setTimeout(drawAll, 150); };
  window.addEventListener("resize", redraw);
  window.matchMedia("(prefers-color-scheme: dark)").addEventListener("change", redraw);
}

main().catch((e) => {
  console.error(e);
  $("updated").textContent = "Could not load data.";
});
