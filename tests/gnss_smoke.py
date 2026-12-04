import csv
import json
import math

import numpy as np
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory

from mcap.writer import Writer

from sensor_analysis.gnss_analysis import ecef
from sensor_analysis.gnss_plots import _attitude_axes

ROOT = Path(__file__).resolve().parents[1]
source = ROOT / "examples/gnss-fixes.jsonl"
assert ecef(0, 0, 0) == (6378137.0, 0.0, 0.0)
reference = dict(latitude_deg=0, longitude_deg=0, roll_rad=0, pitch_rad=0, yaw_rad=0)
np.testing.assert_allclose(_attitude_axes(reference), [[0, 0, 1], [1, 0, 0], [0, 1, 0]])
with TemporaryDirectory() as temp:
    base = Path(temp)
    command = [sys.executable, "-m", "sensor_analysis.gnss_analysis"]
    env = {**os.environ, "MPLCONFIGDIR": str(base / "matplotlib")}
    output = base / "report"
    report = json.loads(subprocess.check_output(
        [*command, "-i", str(source), "-o", str(output), "--orientation-enu"], env=env))
    assert report["samples"] == 4 and report["valid_samples"] == 3
    assert report["usable_coordinates"] == 4 and report["computed_ecef_samples"] == 3
    assert report["high_position_error_samples"] == 1
    assert report["fix_types"] == {"Float": 1, "RTK fixed": 2, "unknown": 1}
    assert math.isclose(report["quality"]["east_sigma_m"]["median"], 0.04)
    with (output / "gnss_high_error.csv").open() as stream:
        row, = csv.DictReader(stream)
        assert row["timestamp_ns"] == "1700000000200000000"
        assert row["east_sigma_m"] == "0.5"
    for name in ("position", "accuracy", "ecef", "orientation", "orientation_vectors"):
        assert (output / f"gnss_{name}.png").read_bytes().startswith(b"\x89PNG\r\n\x1a\n")
    html = (output / "gnss_path.html").read_text()
    assert "37.77" in html and "Start" in html and "End" in html

    mcap = base / "gnss.mcap"
    with mcap.open("wb") as output_file:
        writer = Writer(output_file)
        writer.start()
        topic = writer.register_channel("rec_gnss", "json", schema_id=0)
        for index, line in enumerate(source.read_bytes().splitlines()):
            writer.add_message(topic, index, line, index)
        writer.finish()
    from_mcap = json.loads(subprocess.check_output(
        [*command, "-i", str(mcap), "-o", str(base / "mcap"), "--tables-only"], env=env))
    assert from_mcap["quality"] == report["quality"]
    assert from_mcap["high_position_error_samples"] == report["high_position_error_samples"]
print("GNSS JSON Lines and schema-driven MCAP report checks passed")
