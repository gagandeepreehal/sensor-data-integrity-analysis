# Sensor data integrity analysis

Audit camera cadence, clock regressions, large gaps, nearest camera-to-camera offsets and valid GNSS coverage for a single recording. Read a local MCAP file or INDUS-AD Parquet tables and get a JSON report. Anomaly CSV and timing plots are optional.

```sh
python -m pip install '.[indus]'
sensor-data-integrity-analysis --demo
sensor-data-integrity-analysis --recording-id RECORDING_ID \
  --camera-table FRONT_PARQUET --camera-table REAR_PARQUET \
  --gnss-table GNSS_PARQUET --reference cam_front --tolerance-ms 50
```

Supply local Parquet files from the INDUS-AD camera-frame and GNSS tables for the same recording. Each table option may be repeated. Camera rows use `camera_time_offset_ns` where available and otherwise `recording_offset_ns`. GNSS rows use `time_offset_ns` from the published `fields_json` payload or the structured row, falling back to the structured recording offset. The GNSS channel is `gnss`. Pass the same clock basis when calling the generic Python `report` function with your own data.

Camera frames are ordered by frame/packet index, so the timing checks can detect clock regressions. The matching statistics use the closest candidate to each reference sample, so multiple reference frames can match one candidate. Reported offsets are diagnostics on the published time fields. The tool reads no video and emits no coordinates.

[INDUS-AD devkit documentation](https://github.com/gagandeepreehal/indus-ad-devkit/blob/main/docs/indus-ad.md)

## MCAP timing analysis

This workflow uses the timestamp and cadence analysis from the original
Python synchronization utility. Install the MCAP and plot extras and run the
included synthetic capture.

```sh
python -m pip install '.[mcap,plot]'
python examples/make_mcap.py example.mcap
sensor-data-integrity-analysis --input-mcap-path example.mcap \
  --camera-topic front cameras/front --camera-topic rear cameras/rear \
  --gnss-topic gnss --reference front --gap-ms 105 \
  --events-csv events.csv --plot timing.png
```

Map each camera name to its MCAP topic with `--camera-topic`. Repeat
`--input-mcap-path` for separate camera and GNSS captures or pass a directory
of numbered chunks. Messages are checked in file and capture order so clock
regressions remain visible. Both JSON and embedded Protobuf schemas are
supported. Camera and GNSS timestamps must already share a clock basis.

`--time-field` selects a dotted payload field and defaults to `timestamp`.
The field can contain integer nanoseconds or a seconds/nanos object. Use
`--time-field rec_timestamp` for matching recorder timestamps if both
streams contain them. Select `@log_time` or `@publish_time` to use the
corresponding MCAP envelope clock. Set `--valid-field` for a GNSS validity
field other than `is_valid`. If a validity field is unavailable, the
report counts those rows as unknown.

`--events-csv` lists exact timestamps and signed intervals for the gaps,
duplicates and regressions. `--plot` saves consecutive intervals and matched
offset distributions as PNG, SVG or PDF. Both flags also work on the demo
and Parquet inputs. The GNSS timing summary covers cadence, validity and
temporal alignment. The GNSS report below reads a GNSS stream directly.

Run `python tests/smoke.py` for Parquet and `python tests/mcap_smoke.py`
for embedded-Protobuf MCAP, the anomaly CSV and the headless plot.

## GNSS position, accuracy and orientation

Use the original GNSS analysis workflow with embedded Protobuf or JSON MCAP
messages, or supply one fix per line in a local JSONL file. The included
example needs no recording or download.

```sh
python -m pip install '.[gnss,mcap]'
sensor-gnss-analysis -i examples/gnss-fixes.jsonl -o gnss-report --orientation-enu
sensor-gnss-analysis -i recording.mcap -t rec_gnss -o gnss-report
```

`python -m sensor_analysis.gnss_analysis` is an equivalent entry point.
`--topic` selects the MCAP channel, and `--time-field` selects its clock as in
the timing tool. Use `--tables-only` to write the CSVs and summary without
installing the chart and map dependencies.

A fix accepts the original nested fields and flattened equivalents.
The example covers both forms.

| Data | Input fields |
|---|---|
| Clock and status | `timestamp` as nanoseconds or `{seconds,nanos}`, `is_valid`, `position_type_info.position_fix_type` or `position_fix_type` |
| Geodetic position | `lat_lon_ht.latitude_deg`, `lat_lon_ht.longitude_deg`, `lat_lon_ht.height_m` or flat `latitude_deg`, `longitude_deg`, `ellipsoid_height_m` |
| Reported 1σ and HDOP | `position_error` or flat `east_sigma_m`, `north_sigma_m`, `up_sigma_m`, `hdop` |
| Orientation | `orientation` or flat `roll_rad`, `pitch_rad`, `yaw_rad` |
| Additional position | Optional `enu.east_m`, `enu.north_m`, `enu.up_m`, `ecef.x_m`, `ecef.y_m`, `ecef.z_m` |

The report writes a full `gnss_data.csv`, `gnss_summary.json`, and
`gnss_high_error.csv` for fixes where a reported 1σ exceeds 0.4 m by
default. Use `--position-error-threshold-m` to select another threshold.
Receiver sigmas and HDOP are quality indicators. They do not measure
error against a reference trajectory.

When fields are available, the report saves a position plot, 1σ and HDOP
plots grouped by fix type and validity, a roll/pitch/yaw plot, and
Earth-centred Earth-fixed position comparison. WGS84 ECEF conversion uses
ellipsoid height. Missing heights leave computed ECEF blank. Open
`gnss_path.html` for a pan-and-zoom route and start/end markers. It includes
all usable reported coordinates and loads map tiles over the internet.

`--orientation-enu` adds a 3D plot of body axes at the GNSS positions.
Enable it when the signal defines a body-to-ENU rotation
`Rz(yaw) @ Ry(pitch) @ Rx(roll)`. At zero angles, body X, Y and Z point
East, North and Up. Choose the ordinary angle plot for other conventions.

Run `python tests/gnss_smoke.py` after installing `.[gnss,mcap]` to
verify the sample and the MCAP GNSS path.

## License

Project-owned code is available under the [MIT License](LICENSE).
