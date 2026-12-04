"""Report GNSS position, receiver accuracy and orientation from MCAP or JSON Lines."""
import argparse
from collections import Counter
import csv
import json
import math
from pathlib import Path
from statistics import mean, median, stdev

from .mcap_inputs import _field, iter_payloads, message_timestamp
from .sync_analysis import summarize

SIGMAS = ("east_sigma_m", "north_sigma_m", "up_sigma_m")
ORIENTATION = ("roll_rad", "pitch_rad", "yaw_rad")
POSITION = ("latitude_deg", "longitude_deg")
ECEF = ("ecef_x_m", "ecef_y_m", "ecef_z_m")
REPORTED_ECEF = ("reported_ecef_x_m", "reported_ecef_y_m", "reported_ecef_z_m")
SEMIMAJOR_M = 6378137.0
FLATTENING = 1 / 298.257223563


def ecef(latitude_deg, longitude_deg, ellipsoid_height_m):
    """Convert WGS84 geodetic coordinates to Earth-centred Earth-fixed XYZ."""
    latitude, longitude = map(math.radians, (latitude_deg, longitude_deg))
    sin_latitude = math.sin(latitude)
    eccentricity_squared = FLATTENING * (2 - FLATTENING)
    prime_vertical = SEMIMAJOR_M / math.sqrt(1 - eccentricity_squared * sin_latitude ** 2)
    radius_xy = (prime_vertical + ellipsoid_height_m) * math.cos(latitude)
    return (radius_xy * math.cos(longitude), radius_xy * math.sin(longitude),
            (prime_vertical * (1 - eccentricity_squared) + ellipsoid_height_m) * sin_latitude)


def _first(payload, *paths):
    for path in paths:
        value = _field(payload, path)
        if value is not None:
            return value
    return None


def _finite(value):
    if isinstance(value, (int, float, str)) and not isinstance(value, bool):
        try:
            number = float(value)
            if math.isfinite(number):
                return number
        except (ValueError, OverflowError):
            pass
    return None


def _fix(payload, timestamp):
    values = {
        key: _finite(_first(payload, f"{prefix}.{key}", key))
        for prefix, keys in (
            ("lat_lon_ht", POSITION),
            ("position_error", (*SIGMAS, "hdop")),
            ("orientation", ORIENTATION),
            ("enu", ("east_m", "north_m", "up_m")),
        )
        for key in keys
    }
    for key, limit in zip(POSITION, (90, 180)):
        if values[key] is not None and abs(values[key]) > limit:
            values[key] = None
    for key in (*SIGMAS, "hdop"):
        if values[key] is not None and values[key] < 0:
            values[key] = None
    latitude, longitude = (values[key] for key in POSITION)
    height = _finite(_first(payload, "ellipsoid_height_m", "lat_lon_ht.height_m", "height_m"))
    fix_type = _first(payload, "position_type_info.position_fix_type", "position_fix_type")
    valid = _field(payload, "is_valid")
    direct = tuple(_finite(_first(payload, f"ecef.{axis}_m", f"ecef_{axis}_m")) for axis in "xyz")
    computed = ecef(latitude, longitude, height) if None not in (latitude, longitude, height) else (None,) * 3
    return {
        "timestamp_ns": timestamp,
        "is_valid": valid if isinstance(valid, bool) else None,
        "position_fix_type": fix_type if type(fix_type) in (str, int) else None,
        **values,
        "ellipsoid_height_m": height,
        **dict(zip(REPORTED_ECEF, direct)),
        **dict(zip(ECEF, computed)),
        "ecef_disagreement_m": math.dist(direct, computed) if None not in (*direct, *computed) else None,
    }


def read_fixes(source, topic, time_field):
    if source.suffix.lower() == ".jsonl":
        with source.open(encoding="utf-8") as stream:
            records = ((f"{source}:{index}", None, json.loads(line)) for index, line in enumerate(stream, 1)
                       if line.strip())
            yield from _normalize(records, time_field)
    else:
        records = ((f"{path} ({channel})", message, payload)
                   for path, channel, message, payload in iter_payloads([source], [topic]))
        yield from _normalize(records, time_field)


def _normalize(records, time_field):
    for label, message, payload in records:
        if not isinstance(payload, dict) and not hasattr(payload, "DESCRIPTOR"):
            raise ValueError(f"{label} needs a JSON object or an embedded Protobuf message")
        try:
            timestamp = message_timestamp(payload, message, time_field)
        except ValueError as exc:
            raise ValueError(f"{label} lacks a valid {time_field!r}: {exc}") from exc
        yield _fix(payload, timestamp)


def _statistics(values):
    valid = [value for value in values if value is not None]
    return {"count": len(valid), "mean": mean(valid) if valid else None,
            "median": median(valid) if valid else None, "stddev": stdev(valid) if len(valid) > 1 else None,
            "minimum": min(valid, default=None), "maximum": max(valid, default=None)}


def _horizontal_distance(first, second):
    """Great-circle distance using a mean Earth radius."""
    lat0, lon0, lat1, lon1 = map(math.radians, (first["latitude_deg"], first["longitude_deg"],
                                             second["latitude_deg"], second["longitude_deg"]))
    haversine = math.sin((lat1 - lat0) / 2) ** 2 + math.cos(lat0) * math.cos(lat1) * math.sin((lon1 - lon0) / 2) ** 2
    return 2 * 6371008.8 * math.asin(math.sqrt(min(1.0, haversine)))


def complete(row, fields):
    return all(row[name] is not None for name in fields)


def _summary(rows, high, threshold):
    tech = Counter(str(row["position_fix_type"]) if row["position_fix_type"] is not None else "unknown" for row in rows)
    valid_pairs = ((a, b) for a, b in zip(rows, rows[1:]) if all(r["is_valid"] is True and complete(r, POSITION)
                                                               for r in (a, b)))
    return {
        "samples": len(rows),
        "valid_samples": sum(r["is_valid"] is True for r in rows),
        "invalid_samples": sum(r["is_valid"] is False for r in rows),
        "unknown_validity": sum(r["is_valid"] is None for r in rows),
        "usable_coordinates": sum(complete(r, POSITION) for r in rows),
        "computed_ecef_samples": sum(complete(r, ECEF) for r in rows),
        "orientation_samples": sum(complete(r, ORIENTATION) for r in rows),
        "fix_types": dict(sorted(tech.items())),
        "high_position_error_samples": len(high),
        "position_error_threshold_m": threshold,
        "horizontal_track_m": sum(_horizontal_distance(a, b) for a, b in valid_pairs),
        "timing": summarize([r["timestamp_ns"] for r in rows], 1_000_000_000),
        "quality": {key: _statistics(r[key] for r in rows) for key in (*SIGMAS, "hdop", "ecef_disagreement_m")},
    }


def _write_csv(path, rows, fields):
    with path.open("w", newline="", encoding="utf-8") as stream:
        writer = csv.DictWriter(stream, fieldnames=fields)
        writer.writeheader()
        writer.writerows(rows)


def generate_report(rows, output, threshold=0.4, tables_only=False, orientation_enu=False):
    if not rows:
        raise ValueError("no GNSS records found")
    if not math.isfinite(threshold) or threshold < 0:
        raise ValueError("position error threshold must be finite and nonnegative")
    high = [row for row in rows if any(row[key] is not None and row[key] > threshold for key in SIGMAS)]
    report = _summary(rows, high, threshold)
    output.mkdir(parents=True, exist_ok=True)
    _write_csv(output / "gnss_data.csv", rows, list(rows[0]))
    _write_csv(output / "gnss_high_error.csv", high, list(rows[0]))
    report["artifacts"] = ["gnss_data.csv", "gnss_high_error.csv"]
    if not tables_only:
        from .gnss_plots import write_figures
        report["artifacts"].extend(write_figures(rows, output, orientation_enu))
    (output / "gnss_summary.json").write_text(json.dumps(report, indent=2, allow_nan=False) + "\n", encoding="utf-8")
    return report


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("-i", "--input", required=True, type=Path, help="MCAP file, MCAP directory or JSONL")
    parser.add_argument("-o", "--output", type=Path, help="report directory (default: input's directory)")
    parser.add_argument("-t", "--topic", default="rec_gnss")
    parser.add_argument("--time-field", default="timestamp", help="payload field or @log_time/@publish_time")
    parser.add_argument("--position-error-threshold-m", type=float, default=0.4)
    parser.add_argument("--tables-only", action="store_true", help="write CSV and JSON without charts")
    parser.add_argument("--orientation-enu", action="store_true", help="plot body axes with the documented ENU convention")
    args = parser.parse_args(argv)
    try:
        report = generate_report(list(read_fixes(args.input, args.topic, args.time_field)),
                                 args.output or args.input.parent, args.position_error_threshold_m,
                                 args.tables_only, args.orientation_enu)
        print(json.dumps(report, indent=2, allow_nan=False))
    except (OSError, ValueError, ImportError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
