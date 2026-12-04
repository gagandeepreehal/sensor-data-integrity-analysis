"""Read timing fields from self-describing JSON or Protobuf MCAP files."""
import json
import re


def _field(payload, path):
    for part in path.split("."):
        if isinstance(payload, dict):
            payload = payload.get(part)
        else:
            if not hasattr(payload, part):
                return None
            if hasattr(payload, "HasField"):
                try:
                    if not payload.HasField(part):
                        return None
                except ValueError:
                    pass
            payload = getattr(payload, part)
    return payload


def _integer(value):
    if type(value) is int:
        return value
    if isinstance(value, str) and re.fullmatch(r"-?[0-9]+", value):
        return int(value)
    raise ValueError("expected an integer nanosecond time or seconds/nanos timestamp")


def _timestamp(value):
    seconds = _field(value, "seconds")
    if seconds is not None:
        raw_nanos = _field(value, "nanos")
        nanos = 0 if raw_nanos is None else _integer(raw_nanos)
        if not 0 <= nanos < 1_000_000_000:
            raise ValueError("nanos must be in the range zero to 999999999")
        return _integer(seconds) * 1_000_000_000 + nanos
    return _integer(value)


def _files(paths):
    for path in paths:
        if path.is_dir():
            def key(entry):
                return [int(term) if term.isdecimal() else term for term in re.split(r"([0-9]+)", entry.name)]

            files = sorted(path.glob("*.mcap"), key=key)
            if not files:
                raise ValueError(f"no MCAP files in {path}")
            yield from files
        else:
            yield path


def iter_payloads(paths, topics, decode_topics=None):
    """Yield capture-order messages and optional JSON or embedded Protobuf payloads."""
    try:
        from mcap.reader import make_reader
        from mcap_protobuf.decoder import DecoderFactory
    except ImportError as exc:
        raise ValueError("MCAP input requires the optional 'mcap' extra") from exc

    for path in _files(paths):
        factory = DecoderFactory()
        with path.open("rb") as stream:
            for schema, channel, message in make_reader(stream).iter_messages(topics=topics, log_time_order=False):
                payload = None
                if decode_topics is None or channel.topic in decode_topics:
                    if channel.message_encoding == "json":
                        payload = json.loads(message.data)
                    elif channel.message_encoding == "protobuf":
                        decode = factory.decoder_for(channel.message_encoding, schema)
                        if decode:
                            payload = decode(message.data)
                yield path, channel.topic, message, payload


def message_timestamp(payload, message, field):
    if field == "@log_time" and message is not None:
        return message.log_time
    if field == "@publish_time" and message is not None:
        return message.publish_time
    return _timestamp(_field(payload, field))


def load_mcap(paths, camera_topics, gnss_topic, time_field, valid_field):
    topic_names = {topic: name for name, topic in camera_topics}
    cameras = {name: [] for name, _ in camera_topics}
    if len(cameras) != len(camera_topics) or len(topic_names) != len(camera_topics) or gnss_topic in topic_names:
        raise ValueError("camera names and MCAP topics must be unique")
    gnss = []
    topics = list(topic_names)
    if gnss_topic:
        topics.append(gnss_topic)

    required_payloads = {gnss_topic} if time_field.startswith("@") else None
    for path, topic, message, payload in iter_payloads(paths, topics, required_payloads):
        try:
            timestamp = message_timestamp(payload, message, time_field)
        except ValueError as exc:
            raise ValueError(f"{path} topic {topic!r} lacks a valid {time_field!r}: {exc}") from exc
        if topic == gnss_topic:
            valid = _field(payload, valid_field)
            gnss.append((timestamp, valid if type(valid) is bool else None))
        else:
            cameras[topic_names[topic]].append(timestamp)
    missing = [topic for topic, name in topic_names.items() if not cameras[name]]
    if gnss_topic and not gnss:
        missing.append(gnss_topic)
    if missing:
        raise ValueError("no messages found for topics " + ", ".join(missing))
    return cameras, gnss
