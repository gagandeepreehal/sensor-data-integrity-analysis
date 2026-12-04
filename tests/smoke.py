import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import pyarrow as pa
import pyarrow.parquet as pq

with TemporaryDirectory() as temp:
    front, rear, gnss = [Path(temp, name + ".parquet") for name in ("front", "rear", "gnss")]
    pq.write_table(pa.Table.from_pylist([
        {"recording_id": "demo", "source_camera_name": "cam_front",
         "frame_index": None, "packet_index": i, "camera_time_offset_ns": stamp}
        for i, stamp in enumerate([0, 100_000_000, 200_000_000])
    ]), front)
    pq.write_table(pa.Table.from_pylist([
        {"recording_id": "demo", "camera_name": "cam_rear",
         "frame_index": i, "recording_offset_ns": stamp}
        for i, stamp in enumerate([4_000_000, 104_000_000])
    ]), rear)
    pq.write_table(pa.Table.from_pylist([
        {"recording_id": "demo", "channel": "gnss", "sequence": i,
         "time_offset_ns": stamp if i else None,
         "fields_json": json.dumps({"is_valid": state, **({"time_offset_ns": stamp} if not i else {})})}
        for i, (stamp, state) in enumerate([(1_000_000, True), (101_000_000, False)])
    ]), gnss)
    report = json.loads(subprocess.check_output([
        sys.executable, "-m", "sensor_analysis", "--recording-id", "demo",
        "--camera-table", str(front), "--camera-table", str(rear),
        "--gnss-table", str(gnss),
    ]))
assert report["camera_alignment"]["cam_rear"]["unmatched"] == 1
assert report["camera_alignment"]["cam_rear"]["median_absolute_offset_ns"] == 4_000_000
assert report["gnss"]["valid_samples"] == 1
assert report["gnss"]["camera_to_valid_gnss"]["matched"] == 1
print("INDUS-AD Parquet camera and GNSS CLI integration passed")
