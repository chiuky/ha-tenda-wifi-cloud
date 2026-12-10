"""Decode the modem's read-only Internet status replies."""

from ipaddress import ip_address
import re

from google.protobuf import descriptor_pb2, descriptor_pool, message_factory
from google.protobuf.message import DecodeError

from .api import CloudError

_T = descriptor_pb2.FieldDescriptorProto
_SCHEMA = descriptor_pb2.FileDescriptorProto(name="tenda_status.proto", syntax="proto2")
for name, fields in (
    ("LteStatus", (
        (1, "connection_status", _T.TYPE_INT32),
        (2, "sim_number", _T.TYPE_STRING),
        (3, "carrier", _T.TYPE_STRING),
        (4, "mobile_network", _T.TYPE_INT32),
        (5, "signal_quality", _T.TYPE_INT32),
        (6, "wan_ip", _T.TYPE_STRING),
        (7, "data_used", _T.TYPE_UINT64),
        (8, "upload_speed", _T.TYPE_INT32),
        (9, "download_speed", _T.TYPE_INT32),
        (10, "access_band", _T.TYPE_STRING),
        (11, "imei", _T.TYPE_STRING),
        (12, "signal_strength", _T.TYPE_STRING),
    )),
    ("SimStatus", ((1, "status", _T.TYPE_INT32),)),
    ("SystemStatus", ((3, "uptime", _T.TYPE_UINT32),)),
    ("SystemReply", ((1, "error", _T.TYPE_INT32), (3, "status", _T.TYPE_BYTES))),
    ("MobileData", (
        (1, "monthly_used", _T.TYPE_STRING),
        (2, "monthly_limit", _T.TYPE_STRING),
        (3, "usage_alert", _T.TYPE_STRING),
        (4, "start_date", _T.TYPE_INT32),
        (5, "data_limit_switch", _T.TYPE_INT32),
        (6, "unit_limit", _T.TYPE_INT32),
        (7, "start_date_switch", _T.TYPE_INT32),
    )),
    ("WanReply", (
        (1, "error", _T.TYPE_INT32),
        (6, "lte", _T.TYPE_BYTES),
        (7, "sim", _T.TYPE_BYTES),
    )),
):
    message = _SCHEMA.message_type.add(name=name)
    for number, field, kind in fields:
        message.field.add(number=number, name=field, type=kind, label=_T.LABEL_OPTIONAL)

_POOL = descriptor_pool.DescriptorPool()
_POOL.Add(_SCHEMA)
_WanReply = message_factory.GetMessageClass(_POOL.FindMessageTypeByName("WanReply"))
_LteStatus = message_factory.GetMessageClass(_POOL.FindMessageTypeByName("LteStatus"))
_SimStatus = message_factory.GetMessageClass(_POOL.FindMessageTypeByName("SimStatus"))
_SystemReply = message_factory.GetMessageClass(_POOL.FindMessageTypeByName("SystemReply"))
_SystemStatus = message_factory.GetMessageClass(_POOL.FindMessageTypeByName("SystemStatus"))
_MobileData = message_factory.GetMessageClass(_POOL.FindMessageTypeByName("MobileData"))

CONNECTION_STATES = {0: "disconnected", 1: "disconnected", 2: "connecting", 3: "connected"}
SIM_STATES = {0: "ready", 1: "absent", 2: "blocked", 3: "pin_required", 4: "puk_required", 5: "pin_unlocked"}
SIGNAL_STATES = {0: "excellent", 1: "good", 2: "fair", 3: "no_signal"}
NETWORK_TYPES = {0: "2G", 1: "3G", 2: "4G", 4: "unregistered", 5: "5G NSA", 6: "5G SA"}


def _reply(body: bytes):
    reply = _WanReply.FromString(body)
    if reply.error:
        raise CloudError(f"Tenda rejected the Internet info request ({reply.error})")
    return reply


def decode_lte_info(body: bytes) -> dict[str, str | int]:
    """Return only the fields supplied by the modem, in HA-friendly units."""
    try:
        reply = _reply(body)
        if not reply.HasField("lte"):
            raise CloudError("Tenda did not return LTE status")
        status = _LteStatus.FromString(reply.lte)
    except DecodeError:
        raise CloudError("Malformed LTE status from Tenda") from None

    data: dict[str, str | int] = {}
    for field in ("carrier", "access_band", "sim_number", "imei"):
        if value := getattr(status, field).strip():
            data[field] = value
    for field, names in (
        ("connection_status", CONNECTION_STATES),
        ("mobile_network", NETWORK_TYPES),
        ("signal_quality", SIGNAL_STATES),
    ):
        if status.HasField(field) and (value := names.get(getattr(status, field))) is not None:
            data[field] = value
    if status.HasField("data_used"):
        data["data_used"] = status.data_used
    for field in ("upload_speed", "download_speed"):
        if status.HasField(field) and (speed := getattr(status, field)) >= 0:
            data[field] = speed * 8
    try:
        dbm = int(status.signal_strength)
    except ValueError:
        pass
    else:
        if -200 <= dbm < 0:
            data["signal_strength"] = dbm
    try:
        address = ip_address(status.wan_ip.strip())
    except ValueError:
        pass
    else:
        if not address.is_unspecified:
            data["wan_ip"] = str(address)
    return data


def decode_sim_status(body: bytes) -> str | None:
    """Decode SIM readiness without exposing other SIM metadata."""
    try:
        reply = _reply(body)
        if reply.HasField("sim"):
            sim = _SimStatus.FromString(reply.sim)
            if sim.HasField("status"):
                return SIM_STATES.get(sim.status)
    except DecodeError:
        raise CloudError("Malformed SIM status from Tenda") from None
    return None


def decode_uptime(body: bytes) -> int | None:
    """Return seconds since boot when present in the system reply."""
    try:
        reply = _SystemReply.FromString(body)
        if not reply.error and reply.HasField("status"):
            status = _SystemStatus.FromString(reply.status)
            if status.HasField("uptime"):
                return status.uptime
    except DecodeError:
        raise CloudError("Malformed system status from Tenda") from None
    return None


def decode_mobile_data(body: bytes) -> dict[str, int]:
    """Decode the Mobile Data page, including its monthly start day and usage."""
    try:
        data = _MobileData.FromString(body)
    except DecodeError:
        raise CloudError("Malformed mobile data status from Tenda") from None

    result: dict[str, int] = {}
    if data.HasField("start_date") and 1 <= data.start_date <= 31:
        result["statistics_start"] = data.start_date
    if data.HasField("monthly_used"):
        match = re.fullmatch(r"\s*([0-9]+(?:[.,][0-9]+)?)\s*(B|KB|MB|GB|TB)\s*", data.monthly_used, re.I)
        if match:
            value = float(match[1].replace(",", "."))
            factor = {"B": 1, "KB": 1024, "MB": 1024**2, "GB": 1024**3, "TB": 1024**4}[match[2].upper()]
            result["data_used"] = round(value * factor)
    return result


def decode_system_error(body: bytes) -> int | None:
    """Read the explicit result of a system command, without assuming success."""
    try:
        reply = _SystemReply.FromString(body)
    except DecodeError:
        return None
    return reply.error if reply.HasField("error") else None
