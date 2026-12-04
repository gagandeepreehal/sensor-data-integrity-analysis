import csv
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory

from mcap.writer import Writer


ROOT = Path(__file__).resolve().parents[1]
with TemporaryDirectory() as temp:
    path = Path(temp)
    capture, csv_output, plot = (path / name for name in ("capture.mcap", "timing.csv", "timing.png"))
    subprocess.run([sys.executable, str(ROOT / "examples/make_mcap.py"), str(capture)], check=True)
    report = json.loads(subprocess.check_output([
        sys.executable, "-m", "sensor_analysis", "--input-mcap-path", str(path),
        "--camera-topic", "front", "cameras/front", "--camera-topic", "rear", "cameras/rear",
        "--gnss-topic", "gnss", "--reference", "front", "--gap-ms", "105",
        "--events-csv", str(csv_output), "--plot", str(plot),
    ], env={**os.environ, "MPLCONFIGDIR": str(path / "matplotlib")}))
    assert report["camera_streams"]["front"]["large_gaps"] == 1
    assert report["camera_alignment"]["rear"]["median_absolute_offset_ns"] == 2_000_000
    assert report["gnss"]["valid_samples"] == 2
    with csv_output.open() as stream:
        assert list(csv.DictReader(stream)) == [{
            "stream": "front", "event": "gap", "sample_index": "2",
            "previous_ns": "1700000000100000000", "timestamp_ns": "1700000000210000000",
            "delta_ns": "110000000",
        }]
    assert plot.read_bytes().startswith(b"\x89PNG\r\n\x1a\n")
print("Embedded Protobuf MCAP input, exact timestamp, threshold CSV and plot checks passed")

with TemporaryDirectory() as temp:
    capture = Path(temp) / "json-times.mcap"
    with capture.open("wb") as stream:
        writer = Writer(stream)
        writer.start()
        channel = writer.register_channel("front", "json", schema_id=0)
        for envelope, timestamp in ((10, 20), (20, 10)):
            writer.add_message(channel, envelope, json.dumps({"sensor": {"ns": timestamp}}).encode(), envelope)
        writer.finish()
    command = [sys.executable, "-m", "sensor_analysis", "-i", str(capture), "--camera-topic", "front", "front"]
    payload = json.loads(subprocess.check_output([*command, "--time-field", "sensor.ns"]))
    envelope = json.loads(subprocess.check_output([*command, "--time-field", "@log_time"]))
    assert payload["camera_streams"]["front"]["backward_timestamps"] == 1
    assert envelope["camera_streams"]["front"]["median_period_ns"] == 10
print("JSON MCAP payload and envelope clock checks passed")
