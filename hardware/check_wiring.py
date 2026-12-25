#!/usr/bin/env python3
"""Check hardware/module-wiring.yml against the rules the design depends on.

Builds the electrical nets from the WireViz file (pins joined by wires) and tests them.
Needs PyYAML only. Exit status 0 means every check passed.
"""
from __future__ import annotations

import sys
from collections import defaultdict
from pathlib import Path

import yaml

SRC = Path(__file__).with_name("module-wiring.yml")

# Two-terminal parts that pass current straight through, for supply tracing only.
# Signal nets must not rely on these.

# Pins that drive a signal. Two of them on one net is a wiring error.
OUTPUTS = {
    ("XIAO", "D8 GPIO19"), ("XIAO", "D10 GPIO18"), ("XIAO", "D4 GPIO22"), ("XIAO", "D6 GPIO16"),
    ("CAN1", "CRX"), ("CAN2", "CRX"), ("RS485_LINK", "TXD"), ("RS485_INV", "TXD"),
}

# Every net that must exist, as the exact set of pins on it.
EXPECTED = {
    "pack 12 V": {("PACK", "12VOUT"), ("F1", "IN")},
    "fused 12 V": {("F1", "OUT"), ("BUCK", "IN+")},
    "5 V before diode": {("BUCK", "OUT+"), ("D1", "A")},
    "5 V": {("D1", "K"), ("XIAO", "5V")},
    "pack ground": {("PACK", "GND"), ("BUCK", "IN-")},
    "module ground": {
        ("BUCK", "OUT-"), ("XIAO", "GND"), ("CAN1", "GND"), ("CAN2", "GND"),
        ("RS485_LINK", "GND"), ("RS485_INV", "GND"), ("SW_PRES", "2"),
    },
    "3.3 V": {
        ("XIAO", "3V3"), ("CAN1", "3V3"), ("CAN2", "3V3"),
        ("RS485_LINK", "VCC"), ("RS485_INV", "VCC"), ("R_PU", "1"),
    },
    "CAN1 transmit": {("XIAO", "D8 GPIO19"), ("CAN1", "CTX")},
    "CAN1 receive": {("XIAO", "D9 GPIO20"), ("CAN1", "CRX")},
    "CAN1 high": {("CAN1", "CANH"), ("PACK", "CAN11H (CAN1)")},
    "CAN1 low": {("CAN1", "CANL"), ("PACK", "CAN11L (CAN1)")},
    "CAN2 transmit, microcontroller side": {("XIAO", "D10 GPIO18"), ("SW_MAINT", "1")},
    "CAN2 transmit, transceiver side": {("SW_MAINT", "2"), ("CAN2", "CTX"), ("R_PU", "2")},
    "CAN2 receive": {("XIAO", "D3 GPIO21"), ("CAN2", "CRX")},
    "CAN2 high": {("CAN2", "CANH"), ("PACK", "CANH (CAN2)")},
    "CAN2 low": {("CAN2", "CANL"), ("PACK", "CANL (CAN2)")},
    "interpack transmit": {("XIAO", "D4 GPIO22"), ("RS485_LINK", "RXD")},
    "interpack receive": {("XIAO", "D5 GPIO23"), ("RS485_LINK", "TXD")},
    "interpack A": {("RS485_LINK", "A+"), ("LINK", "A"), ("RT_LINK", "1")},
    "interpack B": {("RS485_LINK", "B-"), ("LINK", "B"), ("RT_LINK", "2")},
    "inverter transmit": {("XIAO", "D6 GPIO16"), ("RS485_INV", "RXD")},
    "inverter receive": {("XIAO", "D7 GPIO17"), ("RS485_INV", "TXD")},
    "inverter A": {("RS485_INV", "A+"), ("INVERTER", "A"), ("RT_INV", "1")},
    "inverter B": {("RS485_INV", "B-"), ("INVERTER", "B"), ("RT_INV", "2")},
    "presence button": {("XIAO", "D1 GPIO1"), ("SW_PRES", "1")},
}

# Pins that must stay unconnected.
MUST_BE_EMPTY = {
    ("RS485_LINK", "earth"), ("RS485_INV", "earth"),
    ("XIAO", "D0 GPIO0"), ("XIAO", "D2 GPIO2"),
}


def pin_name(connectors: dict, des: str, pin) -> str:
    """Return the label of a pin given by label or by number."""
    conn = connectors[des]
    labels = [str(x) for x in conn["pinlabels"]]
    if str(pin) in labels:
        return str(pin)
    numbers = conn.get("pins", list(range(1, len(labels) + 1)))
    if pin in numbers:
        return labels[numbers.index(pin)]
    raise SystemExit(f"FAIL: {des} has no pin {pin!r}")


def build_nets(doc: dict) -> list[set]:
    connectors, cables = doc["connectors"], doc["cables"]
    parent: dict = {}

    def find(x):
        parent.setdefault(x, x)
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    def union(a, b):
        parent[find(a)] = find(b)

    for conn_set in doc["connections"]:
        columns = []
        for item in conn_set:
            (des, pins), = item.items()
            if des in connectors:
                columns.append([(des, pin_name(connectors, des, p)) for p in pins])
            elif des in cables:
                for w in pins:
                    if not 1 <= w <= cables[des]["wirecount"]:
                        raise SystemExit(f"FAIL: {des} has no wire {w}")
                columns.append([("wire", des, w) for w in pins])
            else:
                raise SystemExit(f"FAIL: unknown designator {des}")
        lengths = {len(c) for c in columns}
        if len(lengths) != 1:
            raise SystemExit(f"FAIL: uneven connection set {conn_set}")
        for left, right in zip(columns, columns[1:]):
            for a, b in zip(left, right):
                union(a, b)

    groups = defaultdict(set)
    for node in parent:
        groups[find(node)].add(node)
    return [{n for n in g if n[0] != "wire"} for g in groups.values()]


def main() -> int:
    doc = yaml.safe_load(SRC.read_text())
    nets = [n for n in build_nets(doc) if n]
    failures = []

    remaining = list(nets)
    for name, pins in EXPECTED.items():
        if pins in remaining:
            remaining.remove(pins)
        else:
            actual = next((n for n in nets if n & pins), None)
            failures.append(f"net '{name}': expected {sorted(pins)}, found {sorted(actual) if actual else 'nothing'}")
    for extra in remaining:
        failures.append(f"unexpected net: {sorted(extra)}")

    for net in nets:
        drivers = net & OUTPUTS
        if len(drivers) > 1:
            failures.append(f"two outputs on one net: {sorted(drivers)}")

    connected = set().union(*nets)
    for pin in MUST_BE_EMPTY & connected:
        failures.append(f"pin must stay empty: {pin}")

    for des, conn in doc["connectors"].items():
        for label in conn["pinlabels"]:
            pin = (des, str(label))
            if pin not in connected and pin not in MUST_BE_EMPTY:
                failures.append(f"pin not connected and not listed as empty: {pin}")

    # No direct path from the microcontroller to the CAN2 transceiver's transmit input.
    for net in nets:
        if ("XIAO", "D10 GPIO18") in net and ("CAN2", "CTX") in net:
            failures.append("CAN2 transmit bypasses the maintenance switch")

    for f in failures:
        print("FAIL:", f)
    if not failures:
        print(f"OK: {len(nets)} nets, {len(connected)} pins, all checks passed")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
