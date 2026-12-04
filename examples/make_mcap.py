"""Write synthetic camera and GNSS Protobuf messages with an embedded MCAP schema."""
import argparse
from pathlib import Path

from google.protobuf import descriptor_pb2, descriptor_pool, message_factory, timestamp_pb2
from mcap_protobuf.writer import Writer


def make_recording(path):
    descriptor = descriptor_pb2.FileDescriptorProto(
        name="example_sensor_timing.proto", package="example", syntax="proto3",
        dependency=[timestamp_pb2.DESCRIPTOR.name])
    record = descriptor.message_type.add(name="SensorTiming")
    record.field.add(name="timestamp", number=1, type=11, type_name=".google.protobuf.Timestamp")
    record.field.add(name="is_valid", number=2, type=8)
    pool = descriptor_pool.Default()
    message = message_factory.GetMessageClass(pool.Add(descriptor).message_types_by_name["SensorTiming"])

    with path.open("wb") as output, Writer(output) as writer:
        for topic, stamps in (
            ("cameras/front", [(0, True), (100_000_000, True), (210_000_000, True)]),
            ("cameras/rear", [(2_000_000, True), (102_000_000, True)]),
            ("gnss", [(0, True), (100_000_000, False), (200_000_000, True)]),
        ):
            for nanos, state in stamps:
                item = message(timestamp=timestamp_pb2.Timestamp(seconds=1_700_000_000, nanos=nanos), is_valid=state)
                writer.write_message(topic, item, log_time=1_700_000_000_000_000_000 + nanos)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("path", type=Path)
    make_recording(parser.parse_args().path)
