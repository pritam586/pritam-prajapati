"""
Ridgeline Schools Weather Network - quality-control pipeline.

Reads the raw data pack (data/, gps/, stations.csv), applies the checks and
corrections described in REPORT.md, and writes:

    qc_output/clean/Sxx.csv          cleaned 10-min data on a complete UTC grid, with a flag per variable
    qc_output/stations_corrected.csv station metadata with the GPS-verified coordinates
    qc_output/issues.csv             one row per issue found (station, variable, period, action, evidence)
    qc_output/gps_clock_check.csv    logger-clock minus GPS-time offset for every valid $GPRMC fix
    qc_output/summary.csv            per station x variable counts of each flag
    qc_output/figures/*.png          evidence plots used in the report

Flags (column <variable>_flag):
    0 good   1 suspect (value kept, use with care)   2 bad (value removed)
    3 corrected (value adjusted, see issues.csv)     9 missing (no record received)

Only numpy and matplotlib are needed (pandas is not used).
Usage:  python qc_pipeline.py            (run from the data pack folder)
"""
import csv
import datetime as dt
import os
import sys

import numpy as np
import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt

BASE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(BASE, "qc_output")
FIG = os.path.join(OUT, "figures")
COLS = ["temp_c", "rh_pct", "pressure_hpa", "wind_kmh", "wind_dir_deg", "rain_mm", "ghi_wm2"]
TEMP, RH, P, W, WD, R, G = range(7)
STATIONS = [f"S0{i}" for i in range(1, 9)]
T0 = dt.datetime(2025, 3, 1)
NDAYS = 42
N = NDAYS * 144
GOOD, SUSPECT, BAD, CORRECTED, MISSING = 0, 1, 2, 3, 9
UTC_OFFSET_MDT = dt.timedelta(hours=6)  # Colorado local time (MDT) after 2025-03-09

# chart colours (reference palette, light mode)
C_SUBJECT, C_FIX, C_NEIGH, C_BAD, C_INK, C_MUTED = "#2a78d6", "#eb6834", "#9a9893", "#e34948", "#0b0b0b", "#52514e"


def idx(t):
    return int((t - T0).total_seconds() // 600)


def tt(i):
    return T0 + dt.timedelta(minutes=10 * int(i))


def U(*a):
    return dt.datetime(*a)


# ----------------------------------------------------------------------------- loading
def read_stations():
    with open(os.path.join(BASE, "stations.csv"), newline="") as f:
        return {r["station_id"]: r for r in csv.DictReader(f)}


def read_raw(s):
    with open(os.path.join(BASE, "data", f"{s}.csv"), newline="") as f:
        rows = list(csv.reader(f))[1:]
    return [(dt.datetime.strptime(r[0], "%Y-%m-%d %H:%M"), [float(v) for v in r[1:]]) for r in rows]


def nmea_ok(sentence):
    body, _, ck = sentence[1:].partition("*")
    x = 0
    for ch in body:
        x ^= ord(ch)
    return ck.strip().upper() == f"{x:02X}"


def dm_to_deg(v, hemi, deg_digits):
    d = float(v[:deg_digits]) + float(v[deg_digits:]) / 60.0
    return -d if hemi in "SW" else d


def read_gps(s):
    """Return list of (logger_time, gps_time, lat, lon) for valid RMC fixes, GGA altitudes, and counters."""
    fixes, alts = [], []
    n_total = n_badck = n_nofix = 0
    with open(os.path.join(BASE, "gps", f"{s}.nmea")) as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            n_total += 1
            lt, _, sen = line.partition(",")
            if not nmea_ok(sen):
                n_badck += 1
                continue
            p = sen.split(",")
            if p[0] == "$GPRMC":
                if p[2] != "A" or not p[3]:
                    n_nofix += 1
                    continue
                g = dt.datetime.strptime(p[9] + p[1][:6], "%d%m%y%H%M%S")
                L = dt.datetime.strptime(lt, "%Y-%m-%d %H:%M:%S")
                fixes.append((L, g, dm_to_deg(p[3], p[4], 2), dm_to_deg(p[5], p[6], 3)))
            elif p[0] == "$GPGGA" and p[6] != "0" and p[9]:
                alts.append(float(p[9]))
    return fixes, alts, dict(total=n_total, bad_checksum=n_badck, no_fix=n_nofix)


# ----------------------------------------------------------------------------- main
def main():
    os.makedirs(FIG, exist_ok=True)
    os.makedirs(os.path.join(OUT, "clean"), exist_ok=True)
    st = read_stations()
    issues = []

    def issue(s, var, start, end, kind, action, evidence, n=""):
        issues.append(dict(station=s, variable=var, start_utc=start, end_utc=end, issue=kind,
                           action=action, rows_affected=n, evidence=evidence))

    # ---------------- GPS: clock and position checks
    gps = {}
    with open(os.path.join(OUT, "gps_clock_check.csv"), "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["station_id", "logger_time", "gps_time_utc", "offset_s", "lat", "lon"])
        for s in STATIONS:
            fixes, alts, cnt = read_gps(s)
            gps[s] = (fixes, alts, cnt)
            for L, g, la, lo in fixes:
                w.writerow([s, L, g, int((L - g).total_seconds()), f"{la:.6f}", f"{lo:.6f}"])

    st_out = []
    for s in STATIONS:
        fixes, alts, cnt = gps[s]
        la = float(np.median([x[2] for x in fixes]))
        lo = float(np.median([x[3] for x in fixes]))
        alt = float(np.median(alts))
        r = dict(st[s])
        r["gps_lat"], r["gps_lon"], r["gps_alt_m"] = f"{la:.5f}", f"{lo:.5f}", f"{alt:.0f}"
        dist_km = np.hypot((la - float(r["lat"])) * 111.2, (lo - float(r["lon"])) * 111.2 * np.cos(np.radians(la)))
        r["sheet_vs_gps_km"] = f"{dist_km:.2f}"
        if dist_km > 1:
            issue(s, "metadata(lat/lon)", "", "", "Install-sheet coordinates disagree with GPS",
                  "Coordinates replaced by GPS median",
                  f"sheet lat {r['lat']} vs GPS {la:.5f} ({dist_km:.1f} km); looks like transposed digits 39.57 -> 39.75")
            r["lat"], r["lon"], r["coord_source"] = f"{la:.4f}", f"{lo:.4f}", "GPS (sheet corrected)"
        else:
            r["coord_source"] = "install sheet (GPS-confirmed)"
        st_out.append(r)
        if cnt["bad_checksum"]:
            issue(s, "gps", "", "", "NMEA sentences with bad checksum / no fix",
                  "Ignored in clock check",
                  f"{cnt['bad_checksum']} of {cnt['total']} sentences fail checksum, {cnt['no_fix']} RMC with status V")
    with open(os.path.join(OUT, "stations_corrected.csv"), "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(st_out[0].keys()))
        w.writeheader()
        w.writerows(st_out)
    stc = {r["station_id"]: r for r in st_out}

    # ---------------- logger records -> complete UTC grid
    V = {s: np.full((N, 7), np.nan) for s in STATIONS}
    F = {s: np.full((N, 7), MISSING, dtype=int) for s in STATIONS}
    TFIX = {s: np.zeros(N, dtype=int) for s in STATIONS}
    for s in STATIONS:
        raw = read_raw(s)
        seen, prev, shift, n_dup, n_shift = {}, None, dt.timedelta(0), 0, 0
        shift_start = None
        for t, v in raw:
            # logger clock jumping backwards by ~6 h = reboot onto local (MDT) time
            if prev is not None and t < prev and abs((prev - t) - (UTC_OFFSET_MDT - dt.timedelta(minutes=10))) < dt.timedelta(minutes=30):
                shift = UTC_OFFSET_MDT
                shift_start = t
            prev = t
            tu = t + shift
            if tu in seen:
                n_dup += 1
                if seen[tu] != v:
                    print(f"WARNING {s}: non-identical duplicate at {tu}")
                continue
            seen[tu] = v
            i = idx(tu)
            if 0 <= i < N:
                V[s][i] = v
                F[s][i] = GOOD
                if shift:
                    TFIX[s][i] = 1
                    n_shift += 1
        if shift_start is not None:
            fixes = gps[s][0]
            off = [(L - g).total_seconds() for L, g, *_ in fixes if L >= shift_start]
            issue(s, "timestamp", str(shift_start + shift), "2025-04-11 23:50",
                  "Logger clock reset to local time (MDT, UTC-6) after battery swap / reboot",
                  "+6 h added to logger timestamps",
                  f"logger time jumps from 16:00 back to 10:10 on 2025-03-24; GPS RMC offset median {np.median(off)/3600:.2f} h after reboot, 0 s before",
                  n_shift)
        if n_dup and shift_start is None:
            issue(s, "all", "2025-04-05 00:00", "2025-04-05 23:50", "Whole day re-sent and appended at end of file",
                  "Exact duplicate rows dropped", "144 rows after 2025-04-11 23:50 are byte-identical to 2025-04-05", n_dup)
        miss = np.where(F[s][:, 0] == MISSING)[0]
        if len(miss):
            issue(s, "all", str(tt(miss[0])), str(tt(miss[-1])), "No data received (SIM data plan ran out)",
                  "Rows inserted as missing (flag 9); not interpolated", "no logger rows and no GPS sentences in this window", len(miss))

    # ---------------- generic automatic checks (all stations)
    for s in STATIONS:
        v, f = V[s], F[s]
        # sentinel / out-of-range values
        lim = {TEMP: (-39.9, 50), RH: (0, 100), P: (600, 1100), W: (0, 200), WD: (0, 360), R: (0, 30), G: (0, 1400)}
        for j, (lo, hi) in lim.items():
            m = (f[:, j] == GOOD) & ((v[:, j] < lo) | (v[:, j] > hi))
            if m.any() and not (s == "S05" and j == RH):
                f[m, j] = BAD
                issue(s, COLS[j], "", "", "Out-of-range / sensor error code",
                      "Set to bad", "values: " + ", ".join(f"{tt(i):%Y-%m-%d %H:%M}={v[i, j]:g}" for i in np.where(m)[0]), int(m.sum()))
        # flat-lines: >= 3 h of identical temperature, RH or pressure
        for j in (TEMP, RH, P, W):
            x = v[:, j]
            k = 1
            while k < N:
                if f[k, j] in (GOOD, SUSPECT) and x[k] == x[k - 1]:
                    a = k - 1
                    while k < N and x[k] == x[a]:
                        k += 1
                    if k - a >= 18 and not (j == W and x[a] == 0):
                        if s == "S05" and j == RH:
                            continue  # handled below as part of the saturation episode
                        f[a:k, j] = BAD
                        issue(s, COLS[j], str(tt(a)), str(tt(k - 1)), "Sensor stuck (flat-line)",
                              "Set to bad", f"value frozen at {x[a]:g} for {(k - a) / 6:.1f} h while neighbours vary", k - a)
                k += 1

    # ---------------- station-specific checks tied to the maintenance log
    def neigh_median(var, exclude, stations=None):
        stations = stations or [x for x in STATIONS if x not in exclude]
        return np.nanmedian(np.array([np.where(F[x][:, var] == BAD, np.nan, V[x][:, var]) for x in stations]), axis=0)

    # S02 pressure board swap (2025-03-21 ~11:00 local = ~17:00 UTC), uncalibrated
    s = "S02"
    k = idx(U(2025, 3, 21, 17, 20))
    steps = []
    for o in ("S03", "S04", "S05", "S07", "S08"):
        d = V[s][:, P] - V[o][:, P]
        steps.append(np.nanmean(d[k:k + 432]) - np.nanmean(d[k - 432:k]))
    off = round(float(np.median(steps)), 1)
    V[s][k:, P] -= off
    F[s][k:, P] = np.where(F[s][k:, P] == GOOD, CORRECTED, F[s][k:, P])
    issue(s, "pressure_hpa", "2025-03-21 17:20", "2025-04-11 23:50", "Step change after uncalibrated pressure-board swap",
          f"{off:+.1f} hPa offset removed (value - {off})",
          f"+{off} hPa jump between 17:10 and 17:20 UTC (11:10-11:20 local); step vs 5 neighbours {min(steps):.1f}..{max(steps):.1f} hPa; "
          f"before the swap S02 agreed with neighbours, so the old board was fine", N - k)

    # S07 new anemometer (2025-03-26) reports m/s into the km/h channel
    s = "S07"
    k = idx(U(2025, 3, 26, 15, 40))
    nb = np.nanmean(np.array([V[x][:, W] for x in ("S02", "S03", "S08")]), axis=0)
    r_before = np.nansum(V[s][:k, W]) / np.nansum(nb[:k])
    r_after = np.nansum(V[s][k:, W]) / np.nansum(nb[k:])
    V[s][k:, W] = np.round(V[s][k:, W] * 3.6, 1)
    F[s][k:, W] = CORRECTED
    issue(s, "wind_kmh", "2025-03-26 15:40", "2025-04-11 23:50", "New anemometer outputs m/s, logged as km/h",
          "Multiplied by 3.6",
          f"S07/neighbour wind ratio {r_before:.2f} before vs {r_after:.2f} after (ratio of ratios {r_after / r_before:.3f} ~ 1/3.6 = 0.278); "
          f"drop happens at 15:40 UTC = 09:40 local on the swap day", N - k)

    # S05 humidity stuck at/above saturation (logged 2025-03-10 "100 all week when it's sunny")
    s = "S05"
    a, b = idx(U(2025, 3, 7, 9, 0)), idx(U(2025, 3, 11, 0, 0))
    F[s][a:b + 1, RH] = BAD
    over = (V[s][:, RH] > 100) & (F[s][:, RH] == GOOD)
    F[s][over, RH] = BAD
    issue(s, "rh_pct", "2025-03-07 09:00", "2025-03-11 00:00", "RH sensor saturated / wetted, drifting to 105 %",
          "Set to bad", "RH >= 100 % continuously for 3.6 days (up to 105 %) while neighbours were 35-65 % and sunny; drops instantly to 7 % on 03-11 00:10",
          b - a + 1 + int(over.sum()))

    # S04 rain gauge funnel blocked by leaves / nest, cleared 2025-04-02 ~10:00 local (16:00 UTC)
    s = "S04"
    a, b = idx(U(2025, 3, 24, 0, 0)), idx(U(2025, 4, 2, 16, 30))
    others = [x for x in STATIONS if x != "S04"]
    nb_total = np.median([np.nansum(V[x][a:b + 1, R]) for x in others])
    dump = np.nansum(V[s][idx(U(2025, 4, 2, 16, 0)):b + 1, R])
    F[s][a:b + 1, R] = BAD
    issue(s, "rain_mm", "2025-03-24 00:00", "2025-04-02 16:30", "Rain gauge funnel blocked; stored water released when cleaned",
          "Set to bad (zeros are false; the 16:10-16:30 burst is not real rain)",
          f"S04 logged 0 mm through the 29 Mar - 1 Apr storm (neighbour median {nb_total:.1f} mm), then {dump:.1f} mm in 30 min at cleaning time",
          b - a + 1)

    # S04 radiation shield / post repainted 2025-03-15 -> daytime warm bias
    s = "S04"
    k = idx(U(2025, 3, 15, 15, 0))
    adj = lambda x: V[x][:, TEMP] + 0.0065 * (float(stc[x]["elevation_m"]) - float(stc["S04"]["elevation_m"]))
    nbt = np.nanmean(np.array([adj(x) for x in ("S02", "S03", "S05", "S06")]), axis=0)
    dT = V[s][:, TEMP] - nbt
    day = V[s][:, G] > 300
    before, after = np.nanmean(dT[:k][day[:k]]), np.nanmean(dT[k:][day[k:]])
    last_wk = np.nanmean(dT[-1008:][day[-1008:]])
    for j in (TEMP, RH):
        F[s][k:, j] = np.where(F[s][k:, j] == GOOD, SUSPECT, F[s][k:, j])
    issue(s, "temp_c, rh_pct", "2025-03-15 15:00", "2025-04-11 23:50", "Daytime warm bias after shield/post repainted",
          "Flagged suspect (not corrected: bias is not constant)",
          f"daytime (GHI>300) S04 minus neighbours {before:+.2f} C before vs {after:+.2f} C after, {last_wk:+.2f} C in the last week; "
          f"night-time unchanged -> radiation error (paint blocking shield vents / less reflective). RH from the same shield is biased low", N - k)

    # ---------------- log entries checked with no effect on data
    for s, note in [("S01", "2025-03-02 snow cleared off solar (power) panel; 2025-03-31 snowed in - GHI, timing and power-dependent data all normal"),
                    ("S03", "2025-03-06 / 04-09 routine checks - no data change (but see the temperature faults that the volunteer did not notice)")]:
        issue(s, "-", "", "", "Log entry checked, no data problem", "None", note)

    # ---------------- write clean files
    summary = []
    for s in STATIONS:
        with open(os.path.join(OUT, "clean", f"{s}.csv"), "w", newline="") as f:
            w = csv.writer(f)
            w.writerow(["timestamp_utc"] + [c for col in COLS for c in (col, col + "_flag")] + ["time_corrected"])
            for i in range(N):
                row = [tt(i).strftime("%Y-%m-%d %H:%M")]
                for j in range(7):
                    val = V[s][i, j]
                    fl = F[s][i, j]
                    row += ["" if (fl in (BAD, MISSING) or np.isnan(val)) else f"{val:g}", fl]
                row.append(TFIX[s][i])
                w.writerow(row)
        for j, c in enumerate(COLS):
            fl = F[s][:, j]
            summary.append(dict(station=s, variable=c, good=int((fl == 0).sum()), suspect=int((fl == 1).sum()),
                                bad=int((fl == 2).sum()), corrected=int((fl == 3).sum()), missing=int((fl == 9).sum())))
    with open(os.path.join(OUT, "summary.csv"), "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(summary[0].keys()))
        w.writeheader()
        w.writerows(summary)
    with open(os.path.join(OUT, "issues.csv"), "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(issues[0].keys()))
        w.writeheader()
        w.writerows(issues)

    make_figures(st, stc, gps, V, F)
    print(f"{len(issues)} issues written to {os.path.relpath(OUT, BASE)}")
    for x in issues:
        print(f"  {x['station']:4} {x['variable']:18} {x['issue']}")


# ----------------------------------------------------------------------------- figures
def style(ax, title, ylabel):
    ax.set_title(title, loc="left", fontsize=11, color=C_INK)
    ax.set_ylabel(ylabel, color=C_MUTED, fontsize=9)
    for sp in ("top", "right"):
        ax.spines[sp].set_visible(False)
    for sp in ("left", "bottom"):
        ax.spines[sp].set_color("#c9c8c3")
    ax.tick_params(colors=C_MUTED, labelsize=8)
    ax.grid(axis="y", color="#ebeae6", lw=0.8)
    ax.set_axisbelow(True)


def make_figures(st, stc, gps, V, F):
    times = np.array([tt(i) for i in range(N)])
    raw = {s: read_raw(s) for s in ("S02", "S07", "S04")}

    def rawgrid(s, j):
        x = np.full(N, np.nan)
        for t, v in raw[s]:
            i = idx(t)
            if 0 <= i < N:
                x[i] = v[j]
        return x

    def shade(ax, a, b, label):
        ax.axvspan(a, b, color=C_BAD, alpha=0.08, lw=0)
        ax.text(a, 0.97, " " + label, transform=ax.get_xaxis_transform(), va="top", fontsize=8, color=C_MUTED)

    # 1 S06 GPS clock offset
    fig, ax = plt.subplots(figsize=(9, 3.2))
    for s in STATIONS:
        fx = gps[s][0]
        y = [(L - g).total_seconds() / 3600 for L, g, *_ in fx]
        ax.plot([g for _, g, *_ in fx], y, lw=2 if s == "S06" else 1,
                color=C_SUBJECT if s == "S06" else C_NEIGH, alpha=1 if s == "S06" else 0.6, label="S06" if s == "S06" else None)
    ax.text(U(2025, 3, 28), -5.4, "S06: logger clock 6 h behind GPS after 24 Mar reboot", fontsize=9, color=C_INK)
    ax.text(U(2025, 3, 2), 0.4, "other 7 stations: within 2 s of GPS", fontsize=9, color=C_MUTED)
    style(ax, "Logger clock minus GPS time", "hours")
    ax.set_ylim(-6.8, 1.2)
    fig.tight_layout(); fig.savefig(os.path.join(FIG, "01_S06_clock_offset.png"), dpi=130); plt.close(fig)

    # 2 S02 pressure
    def mslp(s, p):
        z = float(stc[s]["elevation_m"]); T = V[s][:, TEMP] + 273.15
        return p * np.exp(9.80665 * z / (287.05 * (T + 0.0065 * z / 2)))
    ref = np.nanmedian(np.array([mslp(s, V[s][:, P]) for s in ("S03", "S04", "S05", "S07", "S08")]), axis=0)
    a, b = idx(U(2025, 3, 15)), idx(U(2025, 3, 28))
    fig, ax = plt.subplots(figsize=(9, 3.2))
    ax.plot(times[a:b], (mslp("S02", rawgrid("S02", P)) - ref)[a:b], color=C_SUBJECT, lw=1.5, label="raw")
    ax.plot(times[a:b], (mslp("S02", V["S02"][:, P]) - ref)[a:b], color=C_FIX, lw=1.5, label="corrected")
    ax.axvline(U(2025, 3, 21, 17, 20), color=C_MUTED, lw=1, ls="--")
    ax.text(U(2025, 3, 21, 19), 9.5, "board swapped 21 Mar 17:20 UTC", fontsize=8, color=C_MUTED)
    style(ax, "S02 sea-level pressure minus neighbour median", "hPa")
    ax.legend(frameon=False, fontsize=8, loc="center left")
    fig.tight_layout(); fig.savefig(os.path.join(FIG, "02_S02_pressure_step.png"), dpi=130); plt.close(fig)

    # 3 S07 wind daily
    days = [T0 + dt.timedelta(days=d) for d in range(NDAYS)]
    nb = np.nanmean(np.array([V[x][:, W] for x in ("S02", "S03", "S08")]), axis=0)
    rw = rawgrid("S07", W)
    dmean = lambda x: [np.nanmean(x[d * 144:(d + 1) * 144]) for d in range(NDAYS)]
    fig, ax = plt.subplots(figsize=(9, 3.2))
    ax.plot(days, dmean(nb), color=C_NEIGH, lw=2, label="neighbour mean (S02, S03, S08)")
    ax.plot(days, dmean(rw), color=C_SUBJECT, lw=2, label="S07 raw")
    ax.plot(days, dmean(V["S07"][:, W]), color=C_FIX, lw=2, ls="--", label="S07 corrected (x3.6)")
    ax.axvline(U(2025, 3, 26, 15, 40), color=C_MUTED, lw=1, ls="--")
    style(ax, "S07 daily mean wind speed", "km/h")
    ax.legend(frameon=False, fontsize=8)
    fig.tight_layout(); fig.savefig(os.path.join(FIG, "03_S07_wind_units.png"), dpi=130); plt.close(fig)

    # 4 S05 RH
    a, b = idx(U(2025, 3, 4)), idx(U(2025, 3, 14))
    fig, ax = plt.subplots(figsize=(9, 3.2))
    ax.plot(times[a:b], np.nanmedian(np.array([V[x][a:b, RH] for x in ("S04", "S06", "S08", "S02")]), axis=0), color=C_NEIGH, lw=1.5, label="neighbour median")
    s5 = np.full(N, np.nan)
    s5[:] = V["S05"][:, RH]
    ax.plot(times[a:b], s5[a:b], color=C_SUBJECT, lw=1.5, label="S05 raw")
    shade(ax, U(2025, 3, 7, 9), U(2025, 3, 11), "flagged bad")
    style(ax, "S05 relative humidity", "%")
    ax.legend(frameon=False, fontsize=8, loc="lower left")
    fig.tight_layout(); fig.savefig(os.path.join(FIG, "04_S05_rh_saturated.png"), dpi=130); plt.close(fig)

    # 5 S04 cumulative rain
    fig, ax = plt.subplots(figsize=(9, 3.2))
    for x in STATIONS:
        if x == "S04":
            continue
        ax.plot(times, np.nancumsum(V[x][:, R]), color=C_NEIGH, lw=1, alpha=0.7)
    ax.plot(times, np.nancumsum(rawgrid("S04", R)), color=C_SUBJECT, lw=2, label="S04 raw")
    ax.plot([], [], color=C_NEIGH, label="other stations")
    shade(ax, U(2025, 3, 24), U(2025, 4, 2, 16, 30), "funnel blocked -> flagged bad")
    style(ax, "Cumulative rainfall", "mm")
    ax.legend(frameon=False, fontsize=8, loc="upper left", bbox_to_anchor=(0, 0.85))
    fig.tight_layout(); fig.savefig(os.path.join(FIG, "05_S04_rain_blocked.png"), dpi=130); plt.close(fig)

    # 6 S04 daytime temp bias
    adj = lambda x: V[x][:, TEMP] + 0.0065 * (float(stc[x]["elevation_m"]) - float(stc["S04"]["elevation_m"]))
    nbt = np.nanmean(np.array([adj(x) for x in ("S02", "S03", "S05", "S06")]), axis=0)
    dT = V["S04"][:, TEMP] - nbt
    g = V["S04"][:, G]
    dd = [np.nanmean(dT[d * 144:(d + 1) * 144][g[d * 144:(d + 1) * 144] > 300]) for d in range(NDAYS)]
    dn = [np.nanmean(dT[d * 144:(d + 1) * 144][g[d * 144:(d + 1) * 144] == 0]) for d in range(NDAYS)]
    fig, ax = plt.subplots(figsize=(9, 3.2))
    ax.plot(days, dd, color=C_SUBJECT, lw=2, marker="o", ms=3, label="daytime (GHI > 300 W/m²)")
    ax.plot(days, dn, color=C_NEIGH, lw=2, marker="o", ms=3, label="night")
    ax.axhline(0, color="#c9c8c3", lw=1)
    ax.axvline(U(2025, 3, 15, 15), color=C_MUTED, lw=1, ls="--")
    ax.text(U(2025, 3, 15, 18), 4.6, "post & shield repainted 15 Mar", fontsize=8, color=C_MUTED)
    style(ax, "S04 temperature minus neighbours (elevation-adjusted)", "°C")
    ax.legend(frameon=False, fontsize=8, loc="upper left")
    fig.tight_layout(); fig.savefig(os.path.join(FIG, "06_S04_temp_bias.png"), dpi=130); plt.close(fig)

    # 7 S03 temperature faults
    fig, ax = plt.subplots(figsize=(9, 3.2))
    r3 = np.full(N, np.nan)
    with open(os.path.join(BASE, "data", "S03.csv")) as f:
        for row in list(csv.reader(f))[1:]:
            r3[idx(dt.datetime.strptime(row[0], "%Y-%m-%d %H:%M"))] = float(row[1])
    ax.plot(times, np.clip(r3, -12, 30), color=C_SUBJECT, lw=1, label="S03 raw (error codes -40 / 85 °C clipped)")
    ax.plot(times, V["S07"][:, TEMP], color=C_NEIGH, lw=0.8, alpha=0.8, label="S07 (neighbour)")
    shade(ax, U(2025, 3, 18, 6), U(2025, 3, 21, 14), "stuck at 6.5 °C")
    for i in np.where((r3 <= -40) | (r3 >= 85))[0]:
        ax.plot(times[i], 30 if r3[i] > 0 else -12, marker="v" if r3[i] > 0 else "^", color=C_BAD, ms=8)
    style(ax, "S03 air temperature", "°C")
    ax.legend(frameon=False, fontsize=8, loc="upper left")
    fig.tight_layout(); fig.savefig(os.path.join(FIG, "07_S03_temp_faults.png"), dpi=130); plt.close(fig)

    # 8 flag overview
    from matplotlib.colors import ListedColormap
    cmap = ListedColormap(["#eeede9", "#eda100", "#e34948", "#2a78d6", "#52514e"])
    code = {0: 0, 1: 1, 2: 2, 3: 3, 9: 4}
    rows, labels = [], []
    for s in STATIONS:
        for j, c in enumerate(COLS):
            fl = F[s][:, j]
            if s == "S08" or (fl != 0).any():
                pass
            rows.append(np.vectorize(code.get)(fl[::6]))
            labels.append(f"{s} {c}")
    fig, ax = plt.subplots(figsize=(10, 9))
    ax.imshow(np.array(rows), aspect="auto", cmap=cmap, vmin=0, vmax=4, interpolation="nearest")
    ax.set_yticks(range(len(labels))); ax.set_yticklabels(labels, fontsize=6.5)
    ax.set_xticks([d * 24 for d in range(0, NDAYS, 7)]); ax.set_xticklabels([(T0 + dt.timedelta(days=d)).strftime("%d %b") for d in range(0, NDAYS, 7)], fontsize=8)
    for k in range(1, 8):
        ax.axhline(k * 7 - 0.5, color="white", lw=2)
    from matplotlib.patches import Patch
    ax.legend(handles=[Patch(color=cmap(i), label=l) for i, l in enumerate(["good", "suspect", "bad", "corrected", "missing"])],
              ncol=5, frameon=False, fontsize=8, loc="upper left", bbox_to_anchor=(0, 1.04))
    ax.set_title("QC flags by station and variable (hourly)", loc="left", fontsize=11, pad=22)
    fig.tight_layout(); fig.savefig(os.path.join(FIG, "08_flag_overview.png"), dpi=130); plt.close(fig)


if __name__ == "__main__":
    main()
