"""Headless GNSS plots and a Folium route map."""
from collections import defaultdict
import math

import numpy as np

from .gnss_analysis import ECEF, ORIENTATION, POSITION, REPORTED_ECEF, SIGMAS, complete


def _figures():
    try:
        from matplotlib.backends.backend_agg import FigureCanvasAgg
        from matplotlib.figure import Figure
    except ImportError as exc:
        raise ValueError("GNSS charts require the optional 'gnss' extra") from exc
    figure = Figure(figsize=(10, 6), layout="constrained")
    FigureCanvasAgg(figure)
    return figure


def _grouped(rows):
    groups = defaultdict(list)
    for row in rows:
        fix = row["position_fix_type"]
        groups[("Unknown fix" if fix is None else str(fix), row["is_valid"])].append(row)
    return groups


def _scatter(axis, groups, x, y, scale=1.0):
    state_name = {True: "valid", False: "invalid", None: "unknown validity"}
    markers = {True: ".", False: "x", None: "+"}
    for index, ((fix, valid), rows) in enumerate(groups.items()):
        pairs = [(row[x], row[y] * scale) for row in rows if complete(row, (x, y))]
        if pairs:
            xx, yy = zip(*pairs)
            axis.scatter(xx, yy, s=12, marker=markers[valid], color=f"C{index % 10}",
                         label=f"{fix} ({state_name[valid]})")
    if axis.collections:
        axis.legend(loc="best", fontsize="small")
    axis.grid(alpha=0.25)


def _series(figure, groups, fields, titles, scale=1.0):
    axes = figure.subplots(len(fields), 1, sharex=True, squeeze=False)[:, 0]
    for axis, field, title in zip(axes, fields, titles):
        _scatter(axis, groups, "elapsed_s", field, scale)
        axis.set_ylabel(title)
    axes[-1].set_xlabel("Elapsed time (s)")


def _write_position(rows, groups, output):
    figure = _figures()
    axes = figure.subplot_mosaic([["track", "lat"], ["track", "lon"], ["track", "height"]])
    _scatter(axes["track"], groups, "longitude_deg", "latitude_deg")
    axes["track"].set(xlabel="Longitude (°)", ylabel="Latitude (°)", title="Position path")
    for axis, field, label in zip(("lat", "lon", "height"), (*POSITION, "ellipsoid_height_m"),
                                  ("Latitude (°)", "Longitude (°)", "Ellipsoid h (m)")):
        _scatter(axes[axis], groups, "elapsed_s", field)
        axes[axis].set_ylabel(label)
    axes["height"].set_xlabel("Elapsed time (s)")
    figure.savefig(output / "gnss_position.png")
    try:
        import folium
    except ImportError as exc:
        raise ValueError("the GNSS route map requires the optional 'gnss' extra") from exc
    track = [[r[name] for name in POSITION] for r in rows if complete(r, POSITION)]
    route = folium.Map(location=track[0], zoom_start=14)
    if len(track) > 1:
        folium.PolyLine(track, color="#356a9f", tooltip="Reported coordinates").add_to(route)
        route.fit_bounds(track)
    folium.Marker(track[0], tooltip="Start", icon=folium.Icon(color="green")).add_to(route)
    folium.Marker(track[-1], tooltip="End", icon=folium.Icon(color="red")).add_to(route)
    route.save(output / "gnss_path.html")


def _write_accuracy(groups, output):
    figure = _figures()
    axes = figure.subplots(4, 1, sharex=True)
    for axis, key, label in zip(axes, (*SIGMAS, "hdop"),
                                 ("East 1σ (cm)", "North 1σ (cm)", "Up 1σ (cm)", "HDOP")):
        _scatter(axis, groups, "elapsed_s", key, 1 if key == "hdop" else 100)
        axis.set_ylabel(label)
    axes[-1].set_xlabel("Elapsed time (s)")
    figure.savefig(output / "gnss_accuracy.png")


def _write_ecef(rows, output):
    figure = _figures()
    axes = figure.subplots(3, 1, sharex=True)
    for axis, computed, reported, letter in zip(axes, ECEF, REPORTED_ECEF, "XYZ"):
        for key, name, style in ((computed, "WGS84 conversion", "."), (reported, "Receiver", "x")):
            pairs = [(r["elapsed_s"], r[key]) for r in rows if r[key] is not None]
            if pairs:
                time, values = zip(*pairs)
                axis.plot(time, values, marker=style, linestyle="none", label=name)
        axis.set_ylabel(f"ECEF {letter} (m)")
        if axis.lines:
            axis.legend(loc="best")
    axes[-1].set_xlabel("Elapsed time (s)")
    figure.savefig(output / "gnss_ecef.png")


def _attitude_axes(row):
    roll, pitch, yaw = (row[name] for name in ORIENTATION)
    sr, cr, sp, cp, sy, cy = (function(angle) for angle in (roll, pitch, yaw)
                               for function in (math.sin, math.cos))
    rotation = np.array([[cy * cp, cy * sp * sr - sy * cr, cy * sp * cr + sy * sr],
                         [sy * cp, sy * sp * sr + cy * cr, sy * sp * cr - cy * sr],
                         [-sp, cp * sr, cp * cr]])
    latitude, longitude = (math.radians(row[name]) for name in POSITION)
    slat, clat = math.sin(latitude), math.cos(latitude)
    slon, clon = math.sin(longitude), math.cos(longitude)
    enu_to_ecef = np.array([[-slon, -slat * clon, clat * clon],
                            [clon, -slat * slon, clat * slon],
                            [0, clat, slat]])
    return enu_to_ecef @ rotation


def _write_axes(rows, output):
    rows = rows[::max(1, math.ceil(len(rows) / 80))]
    origins = np.array([[row[name] for name in ECEF] for row in rows])
    origins -= origins[0].copy()
    directions = np.array([_attitude_axes(row) for row in rows])
    length = max(1., np.ptp(origins, axis=0).max() * 0.1)
    figure = _figures()
    axis = figure.add_subplot(projection="3d")
    for index, label in enumerate(("Body x", "Body y", "Body z")):
        axis.quiver(*origins.T, *directions[:, :, index].T, length=length, color=f"C{index}", label=label)
    axis.set(xlabel="ECEF ΔX (m)", ylabel="ECEF ΔY (m)", zlabel="ECEF ΔZ (m)",
             title="Body axes at GNSS fixes")
    axis.legend(loc="best")
    figure.savefig(output / "gnss_orientation_vectors.png")


def write_figures(rows, output, orientation_enu=False):
    first = rows[0]["timestamp_ns"]
    records = [{**row, "elapsed_s": (row["timestamp_ns"] - first) / 1e9} for row in rows]
    groups = _grouped(records)
    outputs = []
    if any(complete(row, POSITION) for row in records):
        _write_position(records, groups, output)
        outputs.extend(("gnss_position.png", "gnss_path.html"))
    if any(row[key] is not None for row in records for key in (*SIGMAS, "hdop")):
        _write_accuracy(groups, output)
        outputs.append("gnss_accuracy.png")
    if any(complete(row, fields) for row in records for fields in (ECEF, REPORTED_ECEF)):
        _write_ecef(records, output)
        outputs.append("gnss_ecef.png")
    if any(row[key] is not None for row in records for key in ORIENTATION):
        figure = _figures()
        _series(figure, groups, ORIENTATION, ("Roll (°)", "Pitch (°)", "Yaw (°)"), 180 / math.pi)
        figure.savefig(output / "gnss_orientation.png")
        outputs.append("gnss_orientation.png")
    axes = [row for row in records if complete(row, (*POSITION, *ECEF, *ORIENTATION))]
    if orientation_enu and axes:
        _write_axes(axes, output)
        outputs.append("gnss_orientation_vectors.png")
    return outputs
