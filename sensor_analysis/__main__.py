"""Report camera timing, alignment and GNSS coverage for one recording."""
import argparse
from collections import defaultdict
import json
import math
from pathlib import Path

from .sync_analysis import nearest as nearest, report, summarize as summarize, write_events, write_plot


def parquet_rows(paths, recording_id, columns):
    import pyarrow.dataset as ds

    for path in paths:
        dataset = ds.dataset(path, format="parquet")
        if "recording_id" not in dataset.schema.names:
            raise ValueError(f"{path} lacks recording_id")
        selected = [name for name in columns if name in dataset.schema.names]
        for batch in dataset.to_batches(
            columns=selected, filter=ds.field("recording_id") == recording_id
        ):
            yield from batch.to_pylist()


def load_indus(camera_paths, gnss_paths, recording_id):
    cameras = defaultdict(list)
    for row in parquet_rows(camera_paths, recording_id, (
        "camera_name", "source_camera_name", "frame_index", "packet_index", "camera_time_offset_ns",
        "recording_offset_ns",
    )):
        name = row.get("camera_name") or row.get("source_camera_name")
        if not name:
            raise ValueError("camera table needs camera_name")
        timestamp = row.get("camera_time_offset_ns")
        if timestamp is None:
            timestamp = row.get("recording_offset_ns")
        if timestamp is None:
            raise ValueError("camera table lacks a supported timing column")
        index = row.get("frame_index")
        if index is None:
            index = row.get("packet_index")
        if index is None:
            raise ValueError("camera table needs frame_index or packet_index")
        cameras[name].append((index, timestamp))

    gnss = []
    for row in parquet_rows(gnss_paths, recording_id, (
        "recording_offset_ns", "time_offset_ns", "sequence", "is_valid", "fields_json", "channel",
    )):
        if row.get("channel") not in (None, "gnss"):
            continue
        fields = json.loads(row["fields_json"]) if row.get("fields_json") else row
        timestamp = fields.get("time_offset_ns")
        if timestamp is None:
            timestamp = row.get("time_offset_ns")
        if timestamp is None:
            timestamp = row.get("recording_offset_ns")
        if timestamp is not None:
            gnss.append((row.get("sequence"), timestamp, fields.get("is_valid", row.get("is_valid"))))
    if gnss and all(row[0] is not None for row in gnss):
        gnss.sort(key=lambda row: row[0])
    return (
        {name: [stamp for _, stamp in sorted(frames, key=lambda frame: frame[0])]
         for name, frames in cameras.items()},
        [(stamp, state) for _, stamp, state in gnss],
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--demo", action="store_true")
    source.add_argument("--camera-table", action="append", type=Path)
    source.add_argument("-i", "--input-mcap-path", action="append", type=Path,
                        help="MCAP file or directory, repeat to combine sections")
    parser.add_argument("--camera-topic", nargs=2, metavar=("NAME", "TOPIC"), action="append", default=[])
    parser.add_argument("--gnss-topic")
    parser.add_argument("--time-field", default="timestamp", help="dotted payload field or @log_time/@publish_time")
    parser.add_argument("--valid-field", default="is_valid", help="GNSS payload validity field")
    parser.add_argument("--events-csv", type=Path, help="write timing gaps, duplicates and regressions")
    parser.add_argument("--plot", type=Path, help="write timing and alignment charts to PNG, SVG or PDF")
    parser.add_argument("--gnss-table", action="append", type=Path, default=[])
    parser.add_argument("--recording-id")
    parser.add_argument("--reference")
    parser.add_argument("--gap-ms", type=float, default=250)
    parser.add_argument("--tolerance-ms", type=float, default=50)
    args = parser.parse_args()
    if not all(map(math.isfinite, (args.gap_ms, args.tolerance_ms))) or args.gap_ms <= 0 or args.tolerance_ms < 0:
        parser.error("gap must be finite and positive and tolerance finite and non-negative")
    gap = round(args.gap_ms * 1e6)
    tolerance = round(args.tolerance_ms * 1e6)
    try:
        if args.demo:
            cameras = {"cam_front": [0, 100_000_000, 200_000_000],
                       "cam_rear": [5_000_000, 105_000_000]}
            gnss = [(0, True), (100_000_000, False), (200_000_000, True)]
        elif args.input_mcap_path:
            from .mcap_inputs import load_mcap
            if not args.camera_topic:
                parser.error("--input-mcap-path needs at least one --camera-topic NAME TOPIC")
            cameras, gnss = load_mcap(args.input_mcap_path, args.camera_topic,
                                      args.gnss_topic, args.time_field, args.valid_field)
        else:
            if not args.recording_id:
                parser.error("--camera-table requires --recording-id")
            cameras, gnss = load_indus(args.camera_table, args.gnss_table, args.recording_id)
        result = report(cameras, gnss, args.reference, gap, tolerance)
        if args.events_csv:
            write_events(args.events_csv, cameras, gnss, gap)
        if args.plot:
            write_plot(args.plot, cameras, gnss, result["reference_camera"], gap, tolerance)
    except (OSError, ValueError, ImportError) as exc:
        parser.error(str(exc))
    print(json.dumps(result, indent=2, allow_nan=False))


if __name__ == "__main__":
    main()
