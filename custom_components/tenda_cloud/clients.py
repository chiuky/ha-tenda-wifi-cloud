"""Read-only decoding of the 4G03V4 online client list."""

from google.protobuf import descriptor_pb2, descriptor_pool, message_factory
from google.protobuf.message import DecodeError

from .api import ClientInfo, CloudError

_T = descriptor_pb2.FieldDescriptorProto
_ACCESS = {1: "2.4 GHz", 2: "5 GHz", 3: "Ospiti 2.4 GHz", 4: "Ospiti 5 GHz",
           5: "6 GHz", 6: "Ospiti 6 GHz", 8: "IoT 2.4 GHz", 9: "IoT 5 GHz",
           10: "2.4 GHz", 11: "5 GHz"}
_FIELDS = (
    (1, "access_policy", _T.TYPE_INT32),
    (2, "bandwidth_limited", _T.TYPE_INT32),
    (3, "online_seconds", _T.TYPE_INT32),
    (4, "parental_control", _T.TYPE_INT32),
    (5, "upload_kb_s", _T.TYPE_INT32),
    (6, "download_kb_s", _T.TYPE_INT32),
    (7, "upload_limit_kb_s", _T.TYPE_FLOAT),
    (8, "download_limit_kb_s", _T.TYPE_FLOAT),
    (9, "device_type_code", _T.TYPE_INT32),
    (10, "trust_code", _T.TYPE_INT32),
    (11, "access_type_code", _T.TYPE_INT32),
    (12, "hostname", _T.TYPE_BYTES),
    (13, "alias", _T.TYPE_BYTES),
    (14, "ip_address", _T.TYPE_BYTES),
    (15, "mac_address", _T.TYPE_BYTES),
    (16, "ssid", _T.TYPE_BYTES),
    (17, "manufacturer_code", _T.TYPE_INT32),
    (18, "online", _T.TYPE_INT32),
    (20, "manufacturer", _T.TYPE_BYTES),
    (21, "access_node_serial", _T.TYPE_BYTES),
    (23, "signal", _T.TYPE_INT32),
    (24, "repeater_code", _T.TYPE_INT32),
    (25, "notify_enabled", _T.TYPE_INT32),
)

_schema = descriptor_pb2.FileDescriptorProto(name="tenda_clients.proto", syntax="proto2")
for name, fields in (
    ("Client", _FIELDS),
    ("ClientList", ((1, "clients", _T.TYPE_BYTES),)),
    ("ClientReply", ((1, "error", _T.TYPE_INT32), (2, "info", _T.TYPE_BYTES))),
):
    message = _schema.message_type.add(name=name)
    for number, field, kind in fields:
        label = _T.LABEL_REPEATED if field == "clients" else _T.LABEL_OPTIONAL
        message.field.add(number=number, name=field, type=kind, label=label)

_pool = descriptor_pool.DescriptorPool()
_pool.Add(_schema)
_Client = message_factory.GetMessageClass(_pool.FindMessageTypeByName("Client"))
_ClientList = message_factory.GetMessageClass(_pool.FindMessageTypeByName("ClientList"))
_ClientReply = message_factory.GetMessageClass(_pool.FindMessageTypeByName("ClientReply"))


def decode_wifi_clients(body: bytes) -> tuple[ClientInfo, ...]:
    """Return only online Wi-Fi clients and fields actually provided by Tenda."""
    try:
        reply = _ClientReply.FromString(body)
        if reply.error or not reply.HasField("info"):
            raise CloudError("Tenda did not return the connected device list")
        clients = {}
        for encoded in _ClientList.FromString(reply.info).clients:
            client = _Client.FromString(encoded)
            access = _ACCESS.get(client.access_type_code)
            if access is None or (client.HasField("online") and client.online != 1):
                continue
            row: ClientInfo = {"access_type": access}
            for field, value in client.ListFields():
                if isinstance(value, bytes):
                    value = value.decode("utf-8", errors="replace").strip()
                    if not value:
                        continue
                row[field.name] = value
            row["name"] = row.get("alias") or row.get("hostname") or row.get("mac_address", "")
            identity = str(row.get("mac_address") or row.get("ip_address") or row["name"])
            if identity:
                clients[identity.casefold()] = row
        return tuple(clients[key] for key in sorted(clients))
    except DecodeError:
        raise CloudError("Malformed connected device list from Tenda") from None
