# -*- coding: utf-8 -*-
"""Filters for the OSCP mock lab: flag generation, sealing and small helpers.

Flags are random 128-bit hex strings, generated fresh on every flag run and never
written anywhere except onto the target machines. The scoreboard only receives:

* a salted SHA-256 of each flag, to recognise submissions, and
* what the flag proves (topics + a note), XOR-sealed with a key derived from the
  flag itself, so the mapping can only be read after the flag has been captured.

The scoreboard app (roles/scoreboard/files/scoreboard.py) uses the same constants.
"""
import base64
import hashlib
import json
import secrets
from collections import Counter

ID_DOMAIN = b"oscp-mock-id|"
KEY_DOMAIN = b"oscp-mock-key|"


def _core(flag):
    return str(flag).strip().lower()


def _keystream(key, length):
    out = bytearray()
    counter = 0
    while len(out) < length:
        out.extend(hashlib.sha256(key + counter.to_bytes(4, "big")).digest())
        counter += 1
    return bytes(out[:length])


def flag_hash(flag):
    return hashlib.sha256(ID_DOMAIN + _core(flag).encode()).hexdigest()


def seal(flag, payload):
    data = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode()
    key = hashlib.sha256(KEY_DOMAIN + _core(flag).encode()).digest()
    stream = _keystream(key, len(data))
    return base64.b64encode(bytes(a ^ b for a, b in zip(data, stream))).decode()


def unseal(flag, sealed):
    data = base64.b64decode(sealed)
    key = hashlib.sha256(KEY_DOMAIN + _core(flag).encode()).digest()
    stream = _keystream(key, len(data))
    return json.loads(bytes(a ^ b for a, b in zip(data, stream)).decode())


def oscp_gen_flags(catalog):
    """Return {flag_id: 32-hex-char flag} for every entry of the catalog."""
    flags = {}
    for entry in catalog:
        flags[entry["id"]] = secrets.token_hex(16)
    return flags


def oscp_flag_text(value, kind):
    """What gets written on the box: bare hex for local/proof, MOCK{...} for milestones."""
    if kind == "milestone":
        return "MOCK{%s}" % value
    return value


def oscp_scoreboard_records(catalog, flags):
    records = []
    for entry in catalog:
        value = flags[entry["id"]]
        payload = {
            "id": entry["id"],
            "topics": list(entry.get("topics", [])),
            "note": entry.get("note", ""),
        }
        records.append({
            "box": entry["host"],
            "kind": entry["kind"],
            "points": int(entry.get("points", 0)),
            "set": entry["set"],
            "hash": flag_hash(value),
            "sealed": seal(value, payload),
        })
    return records


def oscp_assessed(catalog):
    """How often each topic is tested, used by the flag sheet once the exam has ended:
    {"exam": {topic: n}, "extended": {box: {topic: n}}}. Practice boxes are kept apart
    so that boxes you never touched don't count as misses. Never shown per box."""
    exam = Counter()
    extended = {}
    for entry in catalog:
        if entry["set"] == "exam":
            bucket = exam
        elif entry["set"] == "extended":
            bucket = extended.setdefault(entry["host"], Counter())
        else:
            continue
        for topic in entry.get("topics", []):
            bucket[topic] += 1
    return {
        "exam": dict(sorted(exam.items())),
        "extended": {box: dict(sorted(c.items())) for box, c in sorted(extended.items())},
    }


def oscp_mac(vmid, index=0):
    """Deterministic, locally-administered MAC address for a VM NIC."""
    vmid = int(vmid)
    index = int(index)
    return "02:50:%02x:%02x:%02x:%02x" % (
        (vmid >> 16) & 0xFF, (vmid >> 8) & 0xFF, vmid & 0xFF, index & 0xFF)


def oscp_kea_subnets(networks, hostvars, hosts, trunk_if, dns=None):
    """Kea subnet4 list for the lab VLANs: one subnet per lab network, with a
    reservation for every NIC of every listed host (MAC from oscp_mac)."""
    dns = dns or {}
    subnets = []
    for name, net in networks.items():
        base, prefix, vlan = str(net["base"]), int(net["prefix"]), int(net["vlan"])
        reservations = []
        for host in hosts:
            vm = hostvars[host]["vm"]
            for index, nic in enumerate(vm.get("nics", [])):
                if nic["net"] != name:
                    continue
                reservations.append({
                    "hw-address": oscp_mac(vm["id"], index),
                    "ip-address": str(nic["ip"]),
                    "hostname": str(host),
                })
        subnet = {
            "id": vlan,
            "subnet": "%s.0/%d" % (base, prefix),
            "interface": "%s.%d" % (trunk_if, vlan),
            "option-data": [{"name": "routers", "data": "%s.1" % base}],
            "reservations": reservations,
        }
        if dns.get(name):
            subnet["option-data"].append(
                {"name": "domain-name-servers", "data": ", ".join(str(d) for d in dns[name])})
        pool = net.get("dhcp_pool")
        if pool:
            subnet["pools"] = [{"pool": "%s.%d - %s.%d" % (base, int(pool[0]), base, int(pool[1]))}]
        subnets.append(subnet)
    return subnets


def oscp_token(_ignored=None, nbytes=8):
    return secrets.token_hex(int(nbytes))


class FilterModule(object):
    def filters(self):
        return {
            "oscp_gen_flags": oscp_gen_flags,
            "oscp_flag_text": oscp_flag_text,
            "oscp_scoreboard_records": oscp_scoreboard_records,
            "oscp_assessed": oscp_assessed,
            "oscp_mac": oscp_mac,
            "oscp_kea_subnets": oscp_kea_subnets,
            "oscp_token": oscp_token,
        }
