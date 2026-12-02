"""
Utilities for normalizing Cisco IOS interface names and expanding interface ranges.
"""

import re
from typing import List, Tuple


PREFIX_MAP = [
    (r"^gigabitethernet", "GigabitEthernet", "Gi"),
    (r"^gi(?:g)?", "GigabitEthernet", "Gi"),
    (r"^g(?=\d)", "GigabitEthernet", "Gi"),
    (r"^fastethernet", "FastEthernet", "Fa"),
    (r"^fa(?:s)?", "FastEthernet", "Fa"),
    (r"^f(?=\d)", "FastEthernet", "Fa"),
    (r"^ethernet", "Ethernet", "Eth"),
    (r"^eth", "Ethernet", "Eth"),
    (r"^e(?=\d)", "Ethernet", "Eth"),
    (r"^serial", "Serial", "Se"),
    (r"^se(?:r)?", "Serial", "Se"),
    (r"^s(?=\d)", "Serial", "Se"),
    (r"^loopback", "Loopback", "Lo"),
    (r"^lo(?=\d)", "Loopback", "Lo"),
    (r"^vlan", "Vlan", "Vl"),
    (r"^vl(?=\d)", "Vlan", "Vl"),
    (r"^port-channel", "Port-channel", "Po"),
    (r"^po(?=\d)", "Port-channel", "Po"),
]


def normalize_interface_name(raw_name: str) -> Tuple[str, str]:
    """
    Normalizes any Cisco interface string (e.g. 'g0/0', 'Fa 0/1/0', 'vlan 1')
    into (canonical_name, short_name), e.g. ('GigabitEthernet0/0', 'Gi0/0').
    """
    cleaned = raw_name.strip().replace(" ", "")
    lower = cleaned.lower()

    for pattern, canonical_prefix, short_prefix in PREFIX_MAP:
        m = re.match(pattern + r"([\d/.]+)$", lower)
        if m:
            num_part = m.group(1)
            return f"{canonical_prefix}{num_part}", f"{short_prefix}{num_part}"

    return cleaned, cleaned


def expand_interface_range(range_expr: str) -> List[Tuple[str, str]]:
    """
    Expands Cisco IOS 'interface range ...' expressions.
    Example:
      'FastEthernet0/10 - 20' -> [('FastEthernet0/10', 'Fa0/10'), ..., ('FastEthernet0/20', 'Fa0/20')]
      'fa0/1 - 3, gi0/1' -> [('FastEthernet0/1', 'Fa0/1'), ..., ('GigabitEthernet0/1', 'Gi0/1')]
    """
    results: List[Tuple[str, str]] = []
    parts = [p.strip() for p in range_expr.split(",") if p.strip()]

    for part in parts:
        m = re.match(r"^([A-Za-z\s]+?)(\d+(?:/\d+)*?)/(\d+)\s*-\s*(\d+)$", part)
        if m:
            prefix_raw = m.group(1).strip()
            slot_prefix = m.group(2)
            start_num = int(m.group(3))
            end_num = int(m.group(4))
            if end_num >= start_num and (end_num - start_num) <= 48:
                for i in range(start_num, end_num + 1):
                    results.append(normalize_interface_name(f"{prefix_raw}{slot_prefix}/{i}"))
                continue

        # Simple single-number range like FastEthernet0 - 4
        m2 = re.match(r"^([A-Za-z\s]+?)(\d+)\s*-\s*(\d+)$", part)
        if m2:
            prefix_raw = m2.group(1).strip()
            start_num = int(m2.group(2))
            end_num = int(m2.group(3))
            if end_num >= start_num and (end_num - start_num) <= 48:
                for i in range(start_num, end_num + 1):
                    results.append(normalize_interface_name(f"{prefix_raw}{i}"))
                continue

        results.append(normalize_interface_name(part))

    return results


def interfaces_match(intf_a: str, intf_b: str) -> bool:
    """Returns True if two interface names refer to the same physical/logical port."""
    if not intf_a or not intf_b:
        return False
    can_a, _ = normalize_interface_name(intf_a)
    can_b, _ = normalize_interface_name(intf_b)
    return can_a.lower() == can_b.lower()

