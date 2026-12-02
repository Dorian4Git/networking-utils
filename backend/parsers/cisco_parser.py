"""
Multi-command Cisco IOS & Packet Tracer submission parser.
Handles:
  - show running-config / show startup-config / raw IOS configuration blocks
  - show cdp neighbors & show cdp neighbors detail
  - show ip interface brief
  - show ip route
  - show ip dhcp snooping & show ip dhcp snooping binding
  - PC ipconfig / static IP annotations
  - Multi-device single-file logs or multi-file submissions
"""

import re
import ipaddress
from typing import Dict, List, Optional, Tuple
from core.models import (
    ParsedDevice,
    InterfaceConfig,
    DhcpPoolConfig,
    KeyChainConfig,
    StaticRouteConfig,
    EigrpInstanceConfig,
    OspfInstanceConfig,
    LineConfig,
    CdpNeighbor,
    IpIntBriefEntry,
    RouteEntry,
)
from parsers.interface_utils import normalize_interface_name, expand_interface_range


def mask_to_prefixlen(mask: str) -> Optional[int]:
    try:
        return ipaddress.IPv4Network(f"0.0.0.0/{mask}").prefixlen
    except Exception:
        return None


def compute_network_addr(ip_str: str, mask_str: str) -> Tuple[Optional[str], Optional[int]]:
    try:
        net = ipaddress.IPv4Network(f"{ip_str}/{mask_str}", strict=False)
        return str(net.network_address), net.prefixlen
    except Exception:
        return None, None


def split_submission_into_device_chunks(files: List[Tuple[str, str]]) -> Dict[str, Tuple[List[str], str]]:
    """
    Takes a list of (filename, content) tuples and splits/merges them into
    per-device raw text buffers: {hostname: ([source_filenames], combined_raw_text)}.
    Supports:
      - One file per device
      - One combined log file with multiple 'hostname X' or 'X# show ...' sections
      - PC ipconfig sections (e.g. '=== PC-Admin ===' or 'PC-Admin> ipconfig')
    """
    device_buffers: Dict[str, Tuple[List[str], List[str]]] = {}

    all_file_stems_norm = set()
    for fn, _ in files:
        s = re.sub(r"\.[^.]+$", "", fn.split("/")[-1].split("\\")[-1])
        s = re.sub(r"^(?:config_|run_|running_|student_)", "", s, flags=re.IGNORECASE)
        s = re.sub(r"_pkt$", "", s, flags=re.IGNORECASE)
        all_file_stems_norm.add(s.lower().replace("-", "").replace("_", ""))

    # Marker patterns that indicate a new device section inside a combined file
    header_divider_re = re.compile(
        r"^(?:={3,}|-{3,}|#{2,})\s*(?:DEVICE|EQUIPEMENT|ROUTEUR|SWITCH|PC|HOST)?\s*[:\-]?\s*([A-Za-z0-9_\-]+)\s*(?:={3,}|-{3,}|#{2,})?$",
        re.IGNORECASE,
    )
    prompt_cmd_re = re.compile(
        r"^([A-Za-z][A-Za-z0-9_\-]{0,30})\s*[#>]\s*(?:show\s+run|sh\s+run|show\s+start|enable|conf|ipconfig)",
        re.IGNORECASE,
    )

    for filename, content in files:
        if not content or not content.strip():
            continue
        # Normalize line endings
        lines = content.replace("\r\n", "\n").replace("\r", "\n").split("\n")

        # Scan for multiple 'hostname <name>' declarations in a single file
        hostname_indices: List[Tuple[int, str]] = []
        for idx, line in enumerate(lines):
            stripped = line.strip()
            m_host = re.match(r"^hostname\s+([A-Za-z0-9_\-]+)$", stripped, re.IGNORECASE)
            if m_host:
                hostname_indices.append((idx, m_host.group(1)))
                continue
            m_hdr = header_divider_re.match(stripped)
            if m_hdr and m_hdr.group(1).upper() not in ("FIN", "END", "CONFIGURATION", "CONFIG", "SHOW", "LES", "ROUTAGE", "PROTOCOLE"):
                hostname_indices.append((idx, m_hdr.group(1)))
                continue
            m_prompt = prompt_cmd_re.match(stripped)
            if m_prompt and m_prompt.group(1).lower() not in ("router", "switch", "ios", "pc"):
                hostname_indices.append((idx, m_prompt.group(1)))

        # If a file has no hostname and no interfaces/routing (e.g. a scratch notes file in a multi-file folder), skip it
        if not hostname_indices and len(files) > 1:
            has_any_ios_block = any(
                re.match(r"^\s*(?:int(?:erface)?|router\s+\w+|ip\s+dhcp\s+pool)\s+", l, re.IGNORECASE)
                for l in lines
            )
            if not has_any_ios_block:
                continue

        # Deduplicate consecutive identical hostnames or close markers for the same device
        sections: List[Tuple[str, int, int]] = []
        if len(hostname_indices) <= 1:
            # Single device in this file
            stem = re.sub(r"\.[^.]+$", "", filename.split("/")[-1].split("\\")[-1])
            stem = re.sub(r"^(?:config_|run_|running_|student_)", "", stem, flags=re.IGNORECASE)
            stem = re.sub(r"_pkt$", "", stem, flags=re.IGNORECASE)
            stem_norm = stem.lower().replace("-", "").replace("_", "")
            if stem_norm == "tr3":
                stem_norm = "rtr3"
            h_val = hostname_indices[0][1] if hostname_indices else ""
            h_norm = h_val.lower().replace("-", "").replace("_", "")
            if (
                h_val
                and h_val.lower() not in ("switch", "router")
                and not (stem_norm and stem_norm != h_norm and h_norm in all_file_stems_norm)
            ):
                dev_name = h_val
            else:
                # Fallback to filename stem when hostname is default 'Switch'/'Router', absent, or copy-pasted from another file
                dev_name = stem or (h_val if h_val else "Device-1")
            sections.append((dev_name, 0, len(lines)))
        else:
            # Multiple device markers in the same file: group contiguous blocks with the same hostname
            grouped_starts: List[Tuple[int, str]] = []
            for idx, hname in hostname_indices:
                start_idx = idx
                for back in range(1, min(5, idx + 1)):
                    prev = lines[idx - back].strip()
                    if prev.lower() in (
                        "enable",
                        "en",
                        "configure terminal",
                        "conf t",
                        "building configuration...",
                    ) or prev.startswith("Current configuration"):
                        start_idx = idx - back
                    else:
                        break
                if not grouped_starts or grouped_starts[-1][1].upper() != hname.upper():
                    grouped_starts.append((start_idx, hname))

            for i, (s_idx, hname) in enumerate(grouped_starts):
                actual_start = 0 if i == 0 else s_idx
                actual_end = grouped_starts[i + 1][0] if i + 1 < len(grouped_starts) else len(lines)
                sections.append((hname, actual_start, actual_end))

        for dev_name, s_idx, e_idx in sections:
            canon_dev = dev_name.strip()
            if canon_dev not in device_buffers:
                device_buffers[canon_dev] = ([], [])
            if filename not in device_buffers[canon_dev][0]:
                device_buffers[canon_dev][0].append(filename)
            device_buffers[canon_dev][1].extend(lines[s_idx:e_idx])

    return {
        k: (src_list, "\n".join(buf_lines))
        for k, (src_list, buf_lines) in device_buffers.items()
    }


def parse_device_text(hostname_hint: str, raw_text: str, source_files: Optional[List[str]] = None) -> ParsedDevice:
    """
    Parses a single device's combined CLI text (running-config + show outputs + ipconfig).
    """
    dev = ParsedDevice(
        hostname=hostname_hint,
        source_files=source_files or [],
        raw_text=raw_text,
    )

    lines = raw_text.replace("\r\n", "\n").replace("\r", "\n").split("\n")

    # Detect PC / host configuration if it looks like ipconfig or PC static definition
    if re.match(r"^PC", hostname_hint, re.IGNORECASE) or any("IPv4 Address" in l or "pc_ip" in l.lower() for l in lines):
        _parse_pc_output(dev, lines)
        if dev.device_type == "pc":
            return dev

    # State machine for running-config blocks and show commands
    current_mode: str = "global"
    current_interfaces: List[InterfaceConfig] = []
    current_dhcp_pool: Optional[DhcpPoolConfig] = None
    current_keychain: Optional[KeyChainConfig] = None
    current_key_id: Optional[str] = None
    current_eigrp: Optional[EigrpInstanceConfig] = None
    current_ospf: Optional[OspfInstanceConfig] = None
    current_vlan_id: Optional[int] = None
    current_line: Optional[LineConfig] = None
    current_show_cmd: Optional[str] = None
    cdp_detail_current: Optional[Dict[str, str]] = None

    for raw_line in lines:
        line_stripped = raw_line.strip()
        if not line_stripped:
            continue

        # Check for CLI prompt with show / copy / write commands
        m_prompt = re.match(r"^([A-Za-z0-9_\-]+)\s*[#>]\s*(.+)$", line_stripped)
        if m_prompt:
            prompt_host = m_prompt.group(1)
            cmd = m_prompt.group(2).strip()
            if dev.hostname == hostname_hint and prompt_host.lower() not in ("router", "switch"):
                dev.hostname = prompt_host

            cmd_lower = cmd.lower()
            if any(w in cmd_lower for w in ("copy run", "write mem", "wr", "copy running-config startup-config")):
                dev.saved_config = True
                current_show_cmd = None
                continue
            elif "show cdp neighbors detail" in cmd_lower or "sh cdp neig det" in cmd_lower:
                current_show_cmd = "cdp_detail"
                current_mode = "show"
                continue
            elif "show cdp neighbors" in cmd_lower or "sh cdp nei" in cmd_lower:
                current_show_cmd = "cdp_table"
                current_mode = "show"
                continue
            elif "show ip interface brief" in cmd_lower or "sh ip int br" in cmd_lower:
                current_show_cmd = "ip_int_br"
                current_mode = "show"
                continue
            elif "show ip route" in cmd_lower or "sh ip route" in cmd_lower:
                current_show_cmd = "ip_route"
                current_mode = "show"
                continue
            elif "show ip dhcp snooping binding" in cmd_lower:
                current_show_cmd = "snooping_binding"
                current_mode = "show"
                continue
            elif "show ip dhcp snooping" in cmd_lower:
                current_show_cmd = "snooping_status"
                current_mode = "show"
                continue
            elif "show run" in cmd_lower or "sh run" in cmd_lower or "configure terminal" in cmd_lower or "conf t" in cmd_lower:
                current_show_cmd = None
                current_mode = "global"
                continue

        # Standalone save commands in scripts
        if line_stripped.lower() in ("write memory", "write", "wr", "copy running-config startup-config", "copy run start"):
            dev.saved_config = True
            continue

        # If inside a 'show' command output, parse show lines unless we hit a config keyword
        if current_mode == "show":
            if line_stripped.startswith("!") or re.match(r"^(hostname|interface|router|ip dhcp|line)\s+", line_stripped, re.IGNORECASE):
                current_mode = "global"
                current_show_cmd = None
            else:
                _parse_show_line(dev, current_show_cmd, line_stripped, cdp_detail_current)
                if current_show_cmd == "cdp_detail":
                    if line_stripped.startswith("Device ID:"):
                        cdp_detail_current = {"device_id": line_stripped.split(":", 1)[1].strip()}
                    elif cdp_detail_current is not None:
                        _update_cdp_detail(dev, cdp_detail_current, line_stripped)
                continue

        # Ignore comments
        if line_stripped.startswith("!"):
            continue

        # Top-level block transitions
        # 1. Hostname
        m_host = re.match(r"^hostname\s+(\S+)", line_stripped, re.IGNORECASE)
        if m_host:
            dev.hostname = m_host.group(1)
            current_mode = "global"
            continue

        # 2. Interface or Interface Range
        m_intf_range = re.match(r"^int(?:erface)?\s+range\s+(.+)$", line_stripped, re.IGNORECASE)
        if m_intf_range:
            current_mode = "interface"
            expanded = expand_interface_range(m_intf_range.group(1))
            current_interfaces = []
            for can_name, short_name in expanded:
                if can_name not in dev.interfaces:
                    dev.interfaces[can_name] = InterfaceConfig(name=can_name, short_name=short_name)
                current_interfaces.append(dev.interfaces[can_name])
            continue

        m_intf = re.match(r"^int(?:erface)?\s+(.+)$", line_stripped, re.IGNORECASE)
        if m_intf:
            current_mode = "interface"
            can_name, short_name = normalize_interface_name(m_intf.group(1))
            if can_name not in dev.interfaces:
                dev.interfaces[can_name] = InterfaceConfig(name=can_name, short_name=short_name)
            current_interfaces = [dev.interfaces[can_name]]
            continue

        # 3. DHCP Pool
        m_pool = re.match(r"^ip\s+dhcp\s+pool\s+(\S+)", line_stripped, re.IGNORECASE)
        if m_pool:
            current_mode = "dhcp_pool"
            pool_name = m_pool.group(1)
            if pool_name not in dev.dhcp_pools:
                dev.dhcp_pools[pool_name] = DhcpPoolConfig(name=pool_name)
            current_dhcp_pool = dev.dhcp_pools[pool_name]
            continue

        # 4. Key Chain
        m_kc = re.match(r"^key\s+chain\s+(\S+)", line_stripped, re.IGNORECASE)
        if m_kc:
            current_mode = "key_chain"
            kc_name = m_kc.group(1)
            if kc_name not in dev.key_chains:
                dev.key_chains[kc_name] = KeyChainConfig(name=kc_name)
            current_keychain = dev.key_chains[kc_name]
            current_key_id = None
            continue

        # 5. Router RIP / EIGRP
        if re.match(r"^router\s+rip\b", line_stripped, re.IGNORECASE):
            current_mode = "router_rip"
            dev.routing.rip.enabled = True
            continue

        m_eigrp = re.match(r"^router\s+eigrp\s+(\d+)", line_stripped, re.IGNORECASE)
        if m_eigrp:
            current_mode = "router_eigrp"
            as_num = int(m_eigrp.group(1))
            if as_num not in dev.routing.eigrp:
                dev.routing.eigrp[as_num] = EigrpInstanceConfig(as_number=as_num)
            current_eigrp = dev.routing.eigrp[as_num]
            continue

        m_ospf = re.match(r"^router\s+ospf\s+(\d+)", line_stripped, re.IGNORECASE)
        if m_ospf:
            current_mode = "router_ospf"
            pid = int(m_ospf.group(1))
            if pid not in dev.routing.ospf:
                dev.routing.ospf[pid] = OspfInstanceConfig(process_id=pid)
            current_ospf = dev.routing.ospf[pid]
            continue

        m_vlan = re.match(r"^vlan\s+(\d+)$", line_stripped, re.IGNORECASE)
        if m_vlan:
            current_mode = "vlan_cfg"
            vid = int(m_vlan.group(1))
            current_vlan_id = vid
            dev.vlans.setdefault(vid, f"VLAN{vid:04d}")
            continue

        # 6. Line con / aux / vty
        m_line = re.match(r"^line\s+(con(?:sole)?\s+\d+|aux\s+\d+|vty\s+\d+(?:\s+\d+)?)", line_stripped, re.IGNORECASE)
        if m_line:
            current_mode = "line"
            lname = re.sub(r"\s+", " ", m_line.group(1).lower()).replace("console", "con")
            if lname not in dev.lines:
                dev.lines[lname] = LineConfig(line_name=lname)
            current_line = dev.lines[lname]
            continue

        # Global commands that can appear anywhere or exit sub-modes
        if _parse_global_command(dev, line_stripped):
            current_mode = "global"
            continue

        # Sub-mode parsing
        if current_mode == "interface" and current_interfaces:
            for intf_obj in current_interfaces:
                _parse_interface_command(intf_obj, line_stripped)
        elif current_mode == "dhcp_pool" and current_dhcp_pool is not None:
            _parse_dhcp_pool_command(current_dhcp_pool, line_stripped)
        elif current_mode == "key_chain" and current_keychain is not None:
            m_k = re.match(r"^key\s+(\S+)", line_stripped, re.IGNORECASE)
            if m_k:
                current_key_id = m_k.group(1)
            else:
                m_ks = re.match(r"^key-string\s+(?:[07]\s+)?(.+)$", line_stripped, re.IGNORECASE)
                if m_ks and current_key_id is not None:
                    current_keychain.keys[current_key_id] = m_ks.group(1).strip()
        elif current_mode == "router_rip":
            _parse_rip_command(dev, line_stripped)
        elif current_mode == "router_eigrp" and current_eigrp is not None:
            _parse_eigrp_command(current_eigrp, line_stripped)
        elif current_mode == "router_ospf" and current_ospf is not None:
            _parse_ospf_command(current_ospf, line_stripped)
        elif current_mode == "vlan_cfg" and current_vlan_id is not None:
            if line_stripped.lower().startswith("name "):
                dev.vlans[current_vlan_id] = line_stripped[5:].strip()
        elif current_mode == "line" and current_line is not None:
            _parse_line_command(current_line, line_stripped)

    # Infer device_type (router vs switch)
    _infer_device_type(dev)

    return dev


def _parse_pc_output(dev: ParsedDevice, lines: List[str]) -> None:
    """Parses PC ipconfig output or simple key-value PC definitions."""
    ip_addr = None
    mask = None
    gw = None
    dns_list: List[str] = []

    for line in lines:
        s = line.strip()
        # Match ipconfig or French/English labels
        m_ip = re.search(r"(?:IPv4 Address|IP Address|Adresse IPv4|ip)\s*[.:\s]+\s*(\d+\.\d+\.\d+\.\d+)(?:/(\d+))?", s, re.IGNORECASE)
        if m_ip:
            ip_addr = m_ip.group(1)
            if m_ip.group(2):
                net_obj = ipaddress.IPv4Network(f"0.0.0.0/{m_ip.group(2)}")
                mask = str(net_obj.netmask)
        m_mask = re.search(r"(?:Subnet Mask|Masque|mask)\s*[.:\s]+\s*(\d+\.\d+\.\d+\.\d+)", s, re.IGNORECASE)
        if m_mask:
            mask = m_mask.group(1)
        m_gw = re.search(r"(?:Default Gateway|Passerelle|gateway|gw)\s*[.:\s]+\s*(\d+\.\d+\.\d+\.\d+)", s, re.IGNORECASE)
        if m_gw:
            gw = m_gw.group(1)
        m_dns = re.search(r"(?:DNS Servers|Serveur DNS|dns)\s*[.:\s]+\s*(\d+\.\d+\.\d+\.\d+)", s, re.IGNORECASE)
        if m_dns:
            dns_list.append(m_dns.group(1))

    if ip_addr or re.match(r"^PC", dev.hostname, re.IGNORECASE):
        dev.device_type = "pc"
        dev.default_gateway = gw
        dev.name_servers = dns_list
        if ip_addr:
            mask = mask or "255.255.255.192"
            net_str, plen = compute_network_addr(ip_addr, mask)
            dev.interfaces["FastEthernet0"] = InterfaceConfig(
                name="FastEthernet0",
                short_name="Fa0",
                ip=ip_addr,
                mask=mask,
                prefixlen=plen,
                network=net_str,
                explicit_no_shutdown=True,
            )


def _parse_global_command(dev: ParsedDevice, line: str) -> bool:
    """Parses global IOS configuration commands. Returns True if matched."""
    low = line.lower()

    if low == "service password-encryption":
        dev.service_password_encryption = True
        return True
    if low == "no service password-encryption":
        dev.service_password_encryption = False
        return True
    if low in ("no ip domain-lookup", "no ip domain lookup"):
        dev.no_ip_domain_lookup = True
        return True

    m_sec = re.match(r"^enable\s+secret\s+(?:([0589])\s+)?(\S+)", line, re.IGNORECASE)
    if m_sec:
        dev.enable_secret_encrypted = m_sec.group(1) in ("5", "8", "9")
        dev.enable_secret = m_sec.group(2)
        return True

    m_pass = re.match(r"^enable\s+password\s+(?:([07])\s+)?(\S+)", line, re.IGNORECASE)
    if m_pass:
        dev.enable_password = m_pass.group(2)
        return True

    m_dns = re.match(r"^ip\s+name-server\s+(.+)$", line, re.IGNORECASE)
    if m_dns:
        for ip in m_dns.group(1).split():
            if ip not in dev.name_servers:
                dev.name_servers.append(ip)
        return True

    m_ntp = re.match(r"^ntp\s+server\s+(\S+)", line, re.IGNORECASE)
    if m_ntp:
        dev.ntp_servers.append(m_ntp.group(1))
        return True

    m_gw = re.match(r"^ip\s+default-gateway\s+(\S+)", line, re.IGNORECASE)
    if m_gw:
        dev.default_gateway = m_gw.group(1)
        return True

    m_excl = re.match(r"^ip\s+dhcp\s+excluded-address\s+(\d+\.\d+\.\d+\.\d+)(?:\s+(\d+\.\d+\.\d+\.\d+))?", line, re.IGNORECASE)
    if m_excl:
        start_ip = m_excl.group(1)
        end_ip = m_excl.group(2) or start_ip
        dev.dhcp_excluded_ranges.append({"start": start_ip, "end": end_ip})
        return True

    m_route = re.match(
        r"^ip\s+route\s+(\d+\.\d+\.\d+\.\d+)\s+(\d+\.\d+\.\d+\.\d+)\s+(\S+)(?:\s+(\d+))?",
        line,
        re.IGNORECASE,
    )
    if m_route:
        dest, mask, nh = m_route.group(1), m_route.group(2), m_route.group(3)
        ad = int(m_route.group(4)) if m_route.group(4) else 1
        plen = mask_to_prefixlen(mask) or 0
        dev.routing.static_routes.append(
            StaticRouteConfig(dest=dest, mask=mask, prefixlen=plen, next_hop=nh, ad=ad, raw=line)
        )
        return True

    # Global DHCP snooping commands
    if low == "ip dhcp snooping":
        dev.dhcp_snooping.enabled = True
        return True
    m_sn_vlan = re.match(r"^ip\s+dhcp\s+snooping\s+vlan\s+(.+)$", line, re.IGNORECASE)
    if m_sn_vlan:
        dev.dhcp_snooping.vlans.append(m_sn_vlan.group(1).strip())
        return True
    if low in ("no ip dhcp snooping information option", "no ip dhcp snooping information option allow-untrusted"):
        dev.dhcp_snooping.option_82_disabled = True
        return True
    if low == "ip dhcp snooping verify mac-address":
        dev.dhcp_snooping.verify_mac = True
        return True

    return False


def _parse_interface_command(intf: InterfaceConfig, line: str) -> None:
    intf.raw_lines.append(line)
    low = line.lower()

    if low.startswith("description "):
        intf.description = line[12:].strip()
    elif low.startswith("ip address "):
        m_ip = re.match(r"^ip\s+address\s+(\d+\.\d+\.\d+\.\d+)\s+(\d+\.\d+\.\d+\.\d+)", line, re.IGNORECASE)
        if m_ip:
            intf.ip = m_ip.group(1)
            intf.mask = m_ip.group(2)
            intf.network, intf.prefixlen = compute_network_addr(intf.ip, intf.mask)
    elif low == "shutdown" or low == "shut":
        intf.shutdown = True
        intf.explicit_no_shutdown = False
    elif low == "no shutdown" or low == "no shut":
        intf.shutdown = False
        intf.explicit_no_shutdown = True
    elif low.startswith("clock rate ") or low.startswith("clockrate "):
        m_cr = re.search(r"(\d+)", line)
        if m_cr:
            intf.clock_rate = int(m_cr.group(1))
    elif low.startswith("ip helper-address "):
        m_hlp = re.match(r"^ip\s+helper-address\s+(\d+\.\d+\.\d+\.\d+)", line, re.IGNORECASE)
        if m_hlp and m_hlp.group(1) not in intf.helper_addresses:
            intf.helper_addresses.append(m_hlp.group(1))
    elif low.startswith("ip rip authentication mode "):
        intf.rip_auth_mode = line.split()[-1].lower()
    elif low.startswith("ip rip authentication key-chain "):
        intf.rip_auth_keychain = line.split()[-1]
    elif low.startswith("switchport mode "):
        intf.switchport_mode = line.split()[-1].lower()
    elif low.startswith("switchport access vlan "):
        m_v = re.search(r"(\d+)", line)
        if m_v:
            intf.access_vlan = int(m_v.group(1))
    elif low.startswith("switchport trunk allowed vlan "):
        intf.trunk_allowed_vlans = line.split("vlan", 1)[1].strip()
    elif low.startswith("switchport trunk native vlan "):
        m_nv = re.search(r"(\d+)", line)
        if m_nv:
            intf.trunk_native_vlan = int(m_nv.group(1))
    elif low == "ip dhcp snooping trust":
        intf.dhcp_snooping_trust = True
    elif low.startswith("ip dhcp snooping limit rate "):
        m_rl = re.search(r"(\d+)", line)
        if m_rl:
            intf.dhcp_snooping_rate_limit = int(m_rl.group(1))
    elif low == "switchport port-security":
        intf.port_security_enabled = True
    elif low.startswith("switchport port-security maximum "):
        m_max = re.search(r"(\d+)", line)
        if m_max:
            intf.port_security_max = int(m_max.group(1))
    elif low.startswith("switchport port-security mac-address sticky"):
        intf.port_security_mac_sticky = True
    elif low.startswith("switchport port-security violation "):
        intf.port_security_violation = line.split()[-1].lower()
    elif low.startswith("encapsulation dot1q "):
        m_dot = re.search(r"dot1q\s+(\d+)", low)
        if m_dot:
            intf.encapsulation_dot1q = int(m_dot.group(1))
        if "native" in low:
            intf.encapsulation_native = True


def _parse_dhcp_pool_command(pool: DhcpPoolConfig, line: str) -> None:
    pool.raw_lines.append(line)
    low = line.lower()

    m_net = re.match(r"^network\s+(\d+\.\d+\.\d+\.\d+)\s+(\d+\.\d+\.\d+\.\d+)", line, re.IGNORECASE)
    if m_net:
        pool.network = m_net.group(1)
        pool.mask = m_net.group(2)
        pool.prefixlen = mask_to_prefixlen(pool.mask)
    elif low.startswith("default-router "):
        pool.default_router = line.split()[1]
    elif low.startswith("dns-server "):
        for ip in line.split()[1:]:
            if ip not in pool.dns_servers:
                pool.dns_servers.append(ip)
    elif low.startswith("domain-name "):
        pool.domain_name = line.split()[1]


def _parse_rip_command(dev: ParsedDevice, line: str) -> None:
    rip = dev.routing.rip
    rip.raw_lines.append(line)
    low = line.lower()

    if low.startswith("version "):
        m_v = re.search(r"(\d+)", line)
        if m_v:
            rip.version = int(m_v.group(1))
    elif low == "no auto-summary":
        rip.no_auto_summary = True
        rip.auto_summary_explicit = False
    elif low == "auto-summary":
        rip.no_auto_summary = False
        rip.auto_summary_explicit = True
    elif low.startswith("network "):
        net_ip = line.split()[1]
        if net_ip not in rip.networks:
            rip.networks.append(net_ip)
    elif low.startswith("passive-interface "):
        raw_intf = line[18:].strip()
        can_name, _ = normalize_interface_name(raw_intf)
        if can_name not in rip.passive_interfaces:
            rip.passive_interfaces.append(can_name)
    elif low == "default-information originate":
        rip.default_information_originate = True
    elif low.startswith("redistribute static"):
        rip.redistribute_static = True
    elif low.startswith("redistribute eigrp"):
        m_re = re.search(r"eigrp\s+(\d+)", low)
        if m_re:
            rip.redistribute_eigrp = int(m_re.group(1))


def _parse_eigrp_command(eigrp: EigrpInstanceConfig, line: str) -> None:
    eigrp.raw_lines.append(line)
    low = line.lower()

    if low == "no auto-summary":
        eigrp.no_auto_summary = True
        eigrp.auto_summary_explicit = False
    elif low == "auto-summary":
        eigrp.no_auto_summary = False
        eigrp.auto_summary_explicit = True
    elif low.startswith("network "):
        parts = line.split()
        net_ip = parts[1] if len(parts) > 1 else ""
        wildcard = parts[2] if len(parts) > 2 else None
        eigrp.networks.append({"network": net_ip, "wildcard": wildcard})
    elif low.startswith("passive-interface "):
        raw_intf = line[18:].strip()
        can_name, _ = normalize_interface_name(raw_intf)
        if can_name not in eigrp.passive_interfaces:
            eigrp.passive_interfaces.append(can_name)
    elif low.startswith("redistribute static"):
        eigrp.redistribute_static = True
    elif low.startswith("redistribute rip"):
        eigrp.redistribute_rip = True
    elif low == "default-information originate":
        eigrp.default_information_originate = True


def _parse_ospf_command(ospf: OspfInstanceConfig, line: str) -> None:
    ospf.raw_lines.append(line)
    low = line.lower()

    if low.startswith("router-id "):
        ospf.router_id = line.split()[1]
    elif low.startswith("network "):
        # e.g. network 192.168.1.0 0.0.0.255 area 0
        m_net = re.match(
            r"^network\s+(\d+\.\d+\.\d+\.\d+)\s+(\d+\.\d+\.\d+\.\d+)\s+area\s+(\S+)",
            line,
            re.IGNORECASE,
        )
        if m_net:
            ospf.networks.append({
                "network": m_net.group(1),
                "wildcard": m_net.group(2),
                "area": m_net.group(3),
            })
    elif low.startswith("passive-interface "):
        raw_intf = line[18:].strip()
        if raw_intf.lower() == "default":
            if "default" not in ospf.passive_interfaces:
                ospf.passive_interfaces.append("default")
        else:
            can_name, _ = normalize_interface_name(raw_intf)
            if can_name not in ospf.passive_interfaces:
                ospf.passive_interfaces.append(can_name)
    elif low.startswith("default-information originate"):
        ospf.default_information_originate = True
    elif low.startswith("redistribute static"):
        ospf.redistribute_static = True


def _parse_line_command(line_cfg: LineConfig, line: str) -> None:
    line_cfg.raw_lines.append(line)
    low = line.lower()

    m_pw = re.match(r"^password\s+(?:([07])\s+)?(\S+)", line, re.IGNORECASE)
    if m_pw:
        line_cfg.encrypted = m_pw.group(1) == "7"
        line_cfg.password = m_pw.group(2)
    elif low in ("login", "login local"):
        line_cfg.login = low
    elif low.startswith("transport input "):
        line_cfg.transport_input = line[16:].strip()
    elif low == "logging synchronous":
        line_cfg.logging_sync = True


def _parse_show_line(
    dev: ParsedDevice,
    show_cmd: Optional[str],
    line: str,
    cdp_detail_current: Optional[Dict[str, str]],
) -> None:
    if show_cmd == "cdp_table":
        # Format: Device ID  Local Intrfce  Holdtme  Capability  Platform  Port ID
        m_cdp = re.match(
            r"^([A-Za-z0-9_.\-]+)\s+((?:Gig|Fast|Fa|Gi|Se|Eth)[A-Za-z0-9/.\s]+?)\s+(\d+)\s+([R\sS\sI\sT\sB\sH]+?)\s+(\S+)\s+((?:Gig|Fast|Fa|Gi|Se|Eth)[A-Za-z0-9/.\s]+)$",
            line,
        )
        if m_cdp:
            dev_id = m_cdp.group(1).split(".")[0]
            loc_can, loc_short = normalize_interface_name(m_cdp.group(2))
            rem_can, rem_short = normalize_interface_name(m_cdp.group(6))
            dev.cdp_neighbors.append(
                CdpNeighbor(
                    device_id=dev_id,
                    local_interface=loc_can,
                    local_short=loc_short,
                    port_id=rem_can,
                    remote_short=rem_short,
                    capability=m_cdp.group(4).strip(),
                    platform=m_cdp.group(5).strip(),
                )
            )

    elif show_cmd == "ip_int_br":
        # Interface  IP-Address  OK?  Method  Status  Protocol
        m_br = re.match(
            r"^([A-Za-z0-9/.\-]+)\s+(\d+\.\d+\.\d+\.\d+|unassigned)\s+(?:YES|NO)\s+\S+\s+(up|down|administratively down)\s+(up|down)$",
            line,
            re.IGNORECASE,
        )
        if m_br:
            can_name, short_name = normalize_interface_name(m_br.group(1))
            ip_val = m_br.group(2)
            status_val = m_br.group(3).lower()
            proto_val = m_br.group(4).lower()
            dev.ip_int_brief.append(
                IpIntBriefEntry(
                    interface=can_name,
                    short_name=short_name,
                    ip_address=ip_val,
                    status=status_val,
                    protocol=proto_val,
                )
            )
            # Also enrich dev.interfaces if not present from running-config
            if can_name not in dev.interfaces:
                dev.interfaces[can_name] = InterfaceConfig(name=can_name, short_name=short_name)
            if ip_val != "unassigned" and not dev.interfaces[can_name].ip:
                dev.interfaces[can_name].ip = ip_val
            if "down" in status_val and "administratively" in status_val:
                dev.interfaces[can_name].shutdown = True

    elif show_cmd == "ip_route":
        # e.g. D EX 10.10.0.0/16 [170/284160] via 172.16.0.2, 00:04:12, FastEthernet0/0
        # or C 10.10.12.0/30 is directly connected, GigabitEthernet0/0
        m_rt = re.match(
            r"^([CSRDO]\*?(?:\s+EX)?)\s+(\d+\.\d+\.\d+\.\d+)/(\d+)\s+(?:\[(\d+)/(\d+)\]\s+via\s+(\d+\.\d+\.\d+\.\d+)(?:,\s*[^,]+,\s*(\S+))?|is directly connected,\s*(\S+))",
            line,
        )
        if m_rt:
            code = re.sub(r"\s+", " ", m_rt.group(1).strip())
            net_ip = m_rt.group(2)
            plen = int(m_rt.group(3))
            ad = int(m_rt.group(4)) if m_rt.group(4) else None
            metric = int(m_rt.group(5)) if m_rt.group(5) else None
            via = m_rt.group(6)
            intf = m_rt.group(7) or m_rt.group(8)
            dev.ip_routes.append(
                RouteEntry(
                    code=code,
                    network=net_ip,
                    prefixlen=plen,
                    ad=ad,
                    metric=metric,
                    via=via,
                    interface=intf,
                    raw=line,
                )
            )

    elif show_cmd == "snooping_status":
        low = line.lower()
        if "switch dhcp snooping is enabled" in low:
            dev.dhcp_snooping.enabled = True
        elif "insertion of option 82 is disabled" in low:
            dev.dhcp_snooping.option_82_disabled = True
        elif "verification of hwaddr" in low and "enabled" in low:
            dev.dhcp_snooping.verify_mac = True
        else:
            m_tr = re.match(r"^((?:Gig|Fast|Fa|Gi)\S+)\s+(yes|no)\s+(\d+|unlimited)", line, re.IGNORECASE)
            if m_tr:
                can_name, short_name = normalize_interface_name(m_tr.group(1))
                if can_name not in dev.interfaces:
                    dev.interfaces[can_name] = InterfaceConfig(name=can_name, short_name=short_name)
                dev.interfaces[can_name].dhcp_snooping_trust = m_tr.group(2).lower() == "yes"
                if m_tr.group(3).isdigit():
                    dev.interfaces[can_name].dhcp_snooping_rate_limit = int(m_tr.group(3))

    elif show_cmd == "snooping_binding":
        m_bind = re.match(
            r"^([0-9A-Fa-f:.]{12,17})\s+(\d+\.\d+\.\d+\.\d+)\s+(\d+)\s+(\S+)\s+(\d+)\s+(\S+)",
            line,
        )
        if m_bind:
            dev.dhcp_snooping.bindings.append(
                {
                    "mac": m_bind.group(1),
                    "ip": m_bind.group(2),
                    "lease": m_bind.group(3),
                    "type": m_bind.group(4),
                    "vlan": m_bind.group(5),
                    "interface": m_bind.group(6),
                }
            )


def _update_cdp_detail(dev: ParsedDevice, state: Dict[str, str], line: str) -> None:
    if "IP address:" in line:
        state["ip"] = line.split("IP address:", 1)[1].strip()
    elif "Interface:" in line and "Port ID" in line:
        parts = line.split(",")
        loc_raw = parts[0].split(":", 1)[1].strip()
        rem_raw = parts[1].split(":", 1)[1].strip()
        loc_can, loc_short = normalize_interface_name(loc_raw)
        rem_can, rem_short = normalize_interface_name(rem_raw)
        dev_id = state.get("device_id", "Unknown").split(".")[0]
        dev.cdp_neighbors.append(
            CdpNeighbor(
                device_id=dev_id,
                local_interface=loc_can,
                local_short=loc_short,
                port_id=rem_can,
                remote_short=rem_short,
                neighbor_ip=state.get("ip"),
            )
        )


def _infer_device_type(dev: ParsedDevice) -> None:
    h_up = dev.hostname.upper()
    if h_up.startswith("SW") or "SWITCH" in h_up:
        dev.device_type = "switch"
        return
    if h_up.startswith("PC") or h_up.startswith("STATION"):
        dev.device_type = "pc"
        return

    # Check if it has switchport commands or Vlan1 + default-gateway without routing
    has_routing = (
        dev.routing.rip.enabled
        or len(dev.routing.eigrp) > 0
        or len(dev.routing.ospf) > 0
        or len(dev.routing.static_routes) > 0
    )
    has_switchports = any(
        i.switchport_mode is not None or i.port_security_enabled or i.dhcp_snooping_trust
        for i in dev.interfaces.values()
    )
    if (has_switchports or dev.default_gateway or dev.dhcp_snooping.enabled) and not has_routing:
        dev.device_type = "switch"
    elif has_switchports and has_routing:
        dev.device_type = "switch-l3"
    else:
        dev.device_type = "router"


def parse_multiple_configs(files: List[Tuple[str, str]]) -> Dict[str, ParsedDevice]:
    """
    Convenience helper that splits (filename, raw_text) tuples into device chunks
    and parses each chunk into a ParsedDevice keyed by its hostname (falling back
    to the chunk hint on generic or colliding names).
    """
    chunks = split_submission_into_device_chunks(files)
    devices: Dict[str, ParsedDevice] = {}
    for dev_hint, (src_files, raw_txt) in chunks.items():
        parsed = parse_device_text(dev_hint, raw_txt, src_files)
        key = parsed.hostname or dev_hint
        if not key or key.lower() in ("router", "switch", "multilayer switch") or key in devices:
            key = dev_hint if dev_hint not in devices else f"{key}_{len(devices) + 1}"
            parsed.hostname = key
        devices[key] = parsed
    return devices
