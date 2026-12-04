"""Camera and GNSS timestamp diagnostics."""
from bisect import bisect_left
import csv
from statistics import median


def summarize(values, gap_ns):
    intervals = [b - a for a, b in zip(values, values[1:])]
    positive = [delta for delta in intervals if delta > 0]
    return {
        "samples": len(values),
        "median_period_ns": median(positive) if positive else None,
        "max_gap_ns": max(positive, default=None),
        "large_gaps": sum(delta > gap_ns for delta in intervals),
        "duplicate_timestamps": intervals.count(0),
        "backward_timestamps": sum(delta < 0 for delta in intervals),
    }


def offsets(reference, candidate):
    ordered = sorted(candidate)
    for timestamp in reference:
        index = bisect_left(ordered, timestamp)
        neighbours = ordered[max(0, index - 1):index + 1]
        if neighbours:
            yield min(abs(timestamp - value) for value in neighbours)


def nearest(reference, candidate, tolerance_ns):
    """Compare clocks in the same recording and report unmatched frames."""
    matched = [error for error in offsets(reference, candidate) if error <= tolerance_ns]
    return {
        "reference_samples": len(reference),
        "matched": len(matched),
        "unmatched": len(reference) - len(matched),
        "median_absolute_offset_ns": median(matched) if matched else None,
        "max_absolute_offset_ns": max(matched, default=None),
    }


def report(cameras, gnss, reference, gap_ns, tolerance_ns):
    if not cameras:
        raise ValueError("no camera frames for this recording")
    if reference is None:
        reference = "cam_front" if "cam_front" in cameras else sorted(cameras)[0]
    if reference not in cameras:
        raise ValueError(f"reference camera {reference!r} is missing")
    valid = [timestamp for timestamp, state in gnss if state is True]
    return {
        "reference_camera": reference,
        "gap_threshold_ns": gap_ns,
        "matching_tolerance_ns": tolerance_ns,
        "camera_streams": {name: summarize(times, gap_ns) for name, times in cameras.items()},
        "camera_alignment": {name: nearest(cameras[reference], times, tolerance_ns)
                             for name, times in cameras.items() if name != reference},
        "gnss": {
            **summarize([stamp for stamp, _ in gnss], gap_ns),
            "valid_samples": len(valid),
            "unknown_validity": sum(state is None for _, state in gnss),
            "camera_to_valid_gnss": nearest(cameras[reference], valid, tolerance_ns),
        },
    }


def streams(cameras, gnss):
    yield from cameras.items()
    if gnss:
        yield "gnss", [stamp for stamp, _ in gnss]


def write_events(path, cameras, gnss, gap_ns):
    with path.open("w", newline="") as output:
        writer = csv.writer(output)
        writer.writerow(["stream", "event", "sample_index", "previous_ns", "timestamp_ns", "delta_ns"])
        for stream, values in streams(cameras, gnss):
            for index, (previous, current) in enumerate(zip(values, values[1:]), 1):
                delta = current - previous
                if delta > gap_ns:
                    event = "gap"
                elif delta == 0:
                    event = "duplicate"
                elif delta < 0:
                    event = "regression"
                else:
                    continue
                writer.writerow([stream, event, index, previous, current, delta])


def write_plot(path, cameras, gnss, reference, gap_ns, tolerance_ns):
    try:
        from matplotlib.backends.backend_agg import FigureCanvasAgg
        from matplotlib.figure import Figure
    except ImportError as exc:
        raise ValueError("plots require the optional 'plot' extra") from exc
    figure = Figure(figsize=(9, 6), layout="constrained")
    FigureCanvasAgg(figure)
    interval, alignment = figure.subplots(2)
    for stream, values in streams(cameras, gnss):
        if len(values) > 1:
            interval.plot([(b - a) / 1e6 for a, b in zip(values, values[1:])], label=stream)
    interval.axhline(gap_ns / 1e6, color="#ba6150", linestyle="--", label="gap threshold")
    interval.set(xlabel="Consecutive sample index", ylabel="Period (ms)")
    interval.legend(loc="best")
    aligned = {name: stamps for name, stamps in cameras.items() if name != reference}
    valid = [stamp for stamp, state in gnss if state is True]
    if valid:
        aligned["valid GNSS"] = valid
    for stream, values in aligned.items():
        matched = [error / 1e6 for error in offsets(cameras[reference], values) if error <= tolerance_ns]
        if matched:
            alignment.hist(matched, histtype="step", bins=30, label=stream)
    alignment.axvline(tolerance_ns / 1e6, color="#ba6150", linestyle="--", label="matching tolerance")
    alignment.set(xlabel="Absolute nearest-sample offset (ms)", ylabel="Matched samples")
    alignment.legend(loc="best")
    figure.savefig(path)
