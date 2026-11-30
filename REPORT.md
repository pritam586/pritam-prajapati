# Ridgeline Schools Weather Network: data-quality audit (1 Mar – 11 Apr 2025)

## Summary

I checked all 8 stations (6 weeks of 10-minute data, about 48,400 records) against the GPS logs, the
station sheet, the volunteers' maintenance log and the neighbouring stations. I found **11 real
problems at 7 of the 8 stations**. Only S01 is clean. Three of the problems are not in the
maintenance log at all.

| # | Station | Variable | Problem | Action in cleaned data |
|---|---|---|---|---|
| 1 | S06 | timestamps | Logger clock restarted on **local time (UTC−6)** after the 24 Mar battery swap | +6 h added to 2,639 rows (GPS-confirmed) |
| 2 | S02 | pressure | **+6.6 hPa step** at 21 Mar 17:20 UTC from the uncalibrated spare board | Offset removed (3,064 rows) |
| 3 | S07 | wind speed | New anemometer reports **m/s into the km/h channel** (reads 3.6× too low) | ×3.6 from 26 Mar 15:40 UTC (2,354 rows) |
| 4 | S05 | humidity | Sensor **stuck at 100–105 %** for 3.6 days (7–11 Mar) | Set to bad (523 rows) |
| 5 | S04 | rain | Funnel **blocked**: 0 mm through the 29 Mar–1 Apr storm, then a false 33.4 mm in 30 min when cleaned | Set to bad, 24 Mar → 2 Apr 16:30 (1,396 rows) |
| 6 | S04 | temperature, RH | **Daytime warm bias** after the repaint (+0.4 °C before → +2.2 °C after, +3.7 °C in the last week) | Flagged suspect (not corrected) |
| 7 | S08 | all | **36 h data gap**, 16–18 Mar (SIM data ran out) | 214 missing rows inserted, flag 9 |
| 8 | S08 | all | **5 Apr re-sent** and appended to the end of the file (the "same day twice") | 144 exact duplicates dropped |
| 9 | S03 | temperature | **Stuck at 6.5 °C for 80 h** (18–21 Mar). *Not in the log.* | Set to bad (481 rows) |
| 10 | S03 | temperature | 4 **sensor error codes** (−40 °C and 85 °C). *Not in the log.* | Set to bad |
| 11 | S05 | metadata | Install-sheet **latitude typo**: 39.57 should be 39.754, a 20 km error. *Not in the log.* | Corrected in `stations_corrected.csv` |

The log entries for S01 (snow on the solar panel, snowed in) and the S03 routine checks show no effect
in the data. The solar panel powers the station; it is not the radiation sensor.

![Flag overview](qc_output/figures/08_flag_overview.png)

---

## Method

1. **Structure.** Every file was checked for row count, 10-minute spacing, duplicate and backward
   timestamps, blanks and non-numeric values.
2. **Clock.** Each valid `$GPRMC` fix (checksum OK, status `A`) was used to compare the logger
   timestamp with GPS time. Positions and altitudes from `$GPRMC`/`$GPGGA` were checked against `stations.csv`.
3. **Range and consistency checks.** Physical limits, sensor error codes, flat-lines of 3 h or more,
   RH ≤ 100 %, and rain in multiples of the 0.2 mm bucket.
4. **Neighbour comparison.** Each station was compared with nearby stations:
   - pressure reduced to sea level;
   - temperature adjusted for elevation at 6.5 °C/km;
   - wind as a ratio to neighbours;
   - rain as cumulative totals;
   - solar timing as the diurnal centroid of GHI.
5. **Maintenance log.** Every entry was checked against the data, and every anomaly was checked
   against the log.

Each fix is applied only where the evidence is strong and the size of the error can be measured: a
clock offset confirmed by GPS, a constant pressure offset, or a known unit factor. Where the size of
the error can't be recovered (blocked gauge, stuck sensor, radiation bias), values are flagged
instead of being made up.

---

## Findings in detail

### 1. S06: logger clock on local time after the battery swap (24 Mar)
The logger timestamps jump from `2025-03-24 16:00` back to `10:10` and run 6 hours behind from then
on. The file therefore ends at 17:50 instead of 23:50, and it has 36 duplicate timestamps. GPS
shows the logger clock exactly **−6.00 h** from GPS time after the reboot and 0 s before. The
volunteer saw "the right time on the screen" because the screen showed local time (MDT = UTC−6).
**Fix:** +6 h for every row after the jump. After the fix the record is continuous, with no gap or
overlap, and the solar-noon timing matches the other stations.

![S06 clock](qc_output/figures/01_S06_clock_offset.png)

### 2. S02: pressure step after the board swap (21 Mar)
Pressure jumps **+6.5 hPa between 17:10 and 17:20 UTC** (11:10–11:20 local, which matches "around
11 am"). Compared with 5 neighbours, the step is 6.4–7.1 hPa (median 6.6). Before the swap S02
agreed with its neighbours to within 0.3 hPa. The original board was fine; the replacement is the
problem. **Fix:** subtract 6.6 hPa from 17:20 onwards (flag 3). The sensor still needs a proper
calibration.

![S02 pressure](qc_output/figures/02_S02_pressure_step.png)

### 3. S07: new anemometer reports m/s (26 Mar)
Before the swap S07 read 1.06× its neighbours; afterwards it reads 0.29×. The ratio between the two
is **0.275, almost exactly 1/3.6 = 0.278**: the new sensor outputs m/s into a channel labelled km/h.
The drop happens at 15:40 UTC (09:40 local). **Fix:** ×3.6 from that time. Wind direction is not
affected.

![S07 wind](qc_output/figures/03_S07_wind_units.png)

### 4. S05: humidity stuck at saturation (7–11 Mar)
After the damp spell on 7 Mar, RH reached 100 % at 09:00 and stayed there for 3.6 days, slowly
creeping up to **105 %** while neighbours were at 35–65 % and the sky was sunny. That is what the
children noticed. It recovered abruptly at 00:10 on 11 Mar (104 % → 7 %). This is typical of a
wetted or condensed RH sensor. All 451 readings above 100 % are in this episode. **Action:** bad.
Check the sensor and filter cap.

![S05 RH](qc_output/figures/04_S05_rh_saturated.png)

### 5. S04: blocked rain gauge (to 2 Apr)
S04 logged zero rain from 24 Mar, including the 29 Mar–1 Apr storm, when the median of the other
stations was **31.2 mm**. When the funnel was cleaned it released **33.4 mm in 30 minutes**
(16:10–16:30 UTC = about 10 am local, matching the log). That is roughly the rain that had been held
back. **Action:** rain from 24 Mar to 2 Apr 16:30 set to bad. Neither the zeros nor the burst are
real. The start date is the last plausible reading (0.2 mm on 23 Mar); the blockage may have built
up gradually.

![S04 rain](qc_output/figures/05_S04_rain_blocked.png)

### 6. S04: warm bias after repainting (from 15 Mar)
On sunny daytime readings (GHI > 300 W/m²), S04 averaged +0.41 °C warmer than its neighbours before
the repaint. Afterwards the gap was +2.16 °C, growing to +3–5 °C by April as the sun got stronger.
The night-time difference didn't change. A bias that appears only in sunshine is a radiation error:
paint on the shield's louvres reduces ventilation, or the new paint absorbs more heat. RH from the
same shield will read low by day. **Action:** suspect (flag 1). The bias isn't constant, so it isn't
corrected. Inspect the shield and replace it if the vents are painted over.

![S04 temperature](qc_output/figures/06_S04_temp_bias.png)

### 7–8. S08: data gap and repeated day
- **Gap:** no records and no GPS sentences from 16 Mar 14:00 to 18 Mar 01:30 UTC (214 intervals).
  This matches the SIM data plan running out. The data were not back-filled, so they are lost.
- **Repeated day:** the 144 rows after `2025-04-11 23:50` are an exact copy of 5 April, re-sent and
  appended. That is the "website showed the same day twice" note. The duplicates are dropped.

### 9–10. S03: stuck temperature sensor and error codes (not in the log)
- Temperature was **frozen at exactly 6.5 °C from 18 Mar 06:00 to 21 Mar 14:00** (80 h) while
  neighbours swung between −6 and +16 °C.
- Four isolated readings of **−40 °C and 85 °C** (5, 12 Mar and 2, 8 Apr) are the standard
  "no reading" codes of digital temperature sensors.

The volunteer's "all good" checks would not catch either fault. Both are set to bad. The connector
and cable should be checked.

![S03 temperature](qc_output/figures/07_S03_temp_faults.png)

### 11. S05: wrong latitude on the install sheet (not in the log)
GPS places S05 at **39.7540 N**, but the sheet says **39.57**, 20 km south. The digits look
transposed (39.**75** → 39.**57**). The other 7 stations agree with GPS to within 10 m in position
and 1 m in elevation. The corrected value is in `stations_corrected.csv`.

### Checked and fine
- **Clocks:** S01–S05, S07 and S08 are within 2 s of GPS for the whole period.
- **GPS sentences:** 55 of about 9,300 fail the checksum and 156 RMC sentences have no fix (`V`).
  These are scattered single sentences and were ignored. S02 has the most (30), which may point to a
  noisy serial link.
- **Rain:** every value is a multiple of 0.2 mm.
- **Other variables:** no other stuck values or out-of-range readings. Pressure at every station is
  consistent with its elevation.
- **S01** (snow on the solar panel, snowed in) and **S03** (spider webs, routine checks): no data
  impact.

---

## Recommendations for the volunteers
1. **S02:** calibrate the replacement pressure board, or refit the original, which was reading correctly.
2. **S07:** set the new anemometer's output scaling in the logger (×3.6), or record its units.
3. **S06:** after any reboot, check the logger is on **UTC**, not local time. The screen alone is not
   enough; let GPS set the clock.
4. **S04:** inspect the radiation shield for paint in the vents. Fit a mesh guard on the rain funnel.
5. **S03:** check the temperature probe cable and connector (stuck value plus error codes).
6. **S05:** check the RH sensor's filter cap for water or condensation. Fix the install sheet's latitude.
7. **S08:** put the SIM on auto top-up, and make sure the logger re-sends missed data after an outage.
8. **Network:** run `qc_pipeline.py` weekly. Every problem here would have been caught within a day.

---

## How to run

Requires Python 3.9+ with numpy and matplotlib. Pandas is not used. From the data pack folder:

```
pip install -r requirements.txt
python qc_pipeline.py
```

The run takes about 10 seconds. It rebuilds everything in `qc_output/` from the raw `data/`, `gps/`
and `stations.csv`, and prints the list of issues found. The output is deterministic: a fresh run
reproduces the same files byte for byte.

## Files produced

| File | Contents |
|---|---|
| `qc_pipeline.py` | Reproducible pipeline (Python 3 + numpy + matplotlib). Run `python qc_pipeline.py` |
| `qc_output/clean/Sxx.csv` | Cleaned data on a complete UTC 10-minute grid (6,048 rows each), one `_flag` column per variable plus `time_corrected` |
| `qc_output/issues.csv` | One row per issue: station, variable, period, action, rows affected, evidence |
| `qc_output/summary.csv` | Count of each flag per station × variable |
| `qc_output/stations_corrected.csv` | Station sheet with GPS position/altitude and the S05 fix |
| `qc_output/gps_clock_check.csv` | Logger-minus-GPS offset for every valid fix |
| `qc_output/figures/` | Evidence plots used above |

**Flag codes:** `0` good · `1` suspect (kept, use with care) · `2` bad (value removed) ·
`3` corrected · `9` missing.

**Assumptions:**
- Local time is MDT (UTC−6) after 9 Mar 2025.
- The neighbour comparisons assume that stations a few tens of km apart share the same weather
  pattern, which holds well for the variables checked here.
- The S04 temperature bias and the S04 blockage start date are estimates; the other fixes are
  measured directly.
