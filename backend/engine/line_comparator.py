"""
Autonomous Semantic Line-by-Line Cisco IOS Configuration Comparator.
Compares each student device's running-config against dynamically deduced expectations
block-by-block and line-by-line (Basic config, Console/VTY lines, SVI & Default-Gateway,
Interfaces/VLANs/Trunks, DHCP Pools/Exclusions/Relays, Routing RIP/EIGRP/Static, and L2 Security).
"""

import ipaddress
from typing import Dict, List, Optional, Tuple
from pydantic import BaseModel, Field

from core.models import ExamProfile, ParsedDevice, InterfaceConfig


class ConfigLineCheck(BaseModel):
    category: str  # "base", "lines", "interfaces", "svi_gw", "dhcp", "routing", "security_l2"
    block_title: str  # e.g. "Configuration de Base", "interface FastEthernet0/0", "line vty 0 4"
    expected_command: str
    student_command: Optional[str] = None
    status: str = "ok"  # "ok" | "missing" | "wrong" | "forbidden" | "info"
    explanation: str = ""


class AlignedCliLine(BaseModel):
    section_header: Optional[str] = None
    expected_line: str
    student_line: Optional[str] = None
    status: str = "ok"  # "ok" | "missing" | "wrong" | "forbidden"
    note: str = ""


class DeviceLineComparison(BaseModel):
    hostname: str
    device_type: str
    is_present: bool = True
    ok_count: int = 0
    missing_count: int = 0
    wrong_count: int = 0
    forbidden_count: int = 0
    compliance_pct: float = 0.0
    summary_badges: Dict[str, str] = Field(default_factory=dict)
    lines: List[ConfigLineCheck] = Field(default_factory=list)
    aligned_cli: List[AlignedCliLine] = Field(default_factory=list)


def _parse_raw_into_blocks(raw_text: str) -> Tuple[List[str], Dict[str, List[str]]]:
    """
    Splits a Cisco IOS running-config into:
      - global_lines: top-level commands
      - blocks: dict mapping block header (e.g. 'interface fastethernet0/0', 'router rip', 'line vty 0 4')
                to the list of indented sub-commands inside that block.
    """
    global_lines: List[str] = []
    blocks: Dict[str, List[str]] = {}
    current_header: Optional[str] = None

    for raw_line in raw_text.splitlines():
        stripped = raw_line.strip()
        if not stripped or stripped.startswith("!") or stripped.startswith("Building ") or stripped.startswith("Current configuration"):
            continue
        if stripped.lower() in ("end", "enable", "configure terminal", "conf t"):
            current_header = None
            continue

        is_indented = raw_line.startswith(" ") or raw_line.startswith("\t")
        low = stripped.lower()

        if not is_indented and (
            low.startswith("interface ")
            or low.startswith("router ")
            or low.startswith("line ")
            or low.startswith("ip dhcp pool ")
        ):
            # Normalize abbreviated interface headers e.g. 'interface Fa0/1' -> 'interface fastethernet0/1'
            current_header = low
            blocks.setdefault(current_header, [])
        elif is_indented and current_header is not None:
            blocks[current_header].append(stripped)
        else:
            current_header = None
            global_lines.append(stripped)

    return global_lines, blocks


def _find_student_block(blocks: Dict[str, List[str]], exp_header_low: str) -> Optional[Tuple[str, List[str]]]:
    if exp_header_low in blocks:
        return exp_header_low, blocks[exp_header_low]
    # Handle line vty 0 4 vs line vty 0 15 or ip dhcp pool with different pool name
    if exp_header_low.startswith("line vty"):
        for k, v in blocks.items():
            if k.startswith("line vty"):
                return k, v
    if exp_header_low.startswith("ip dhcp pool"):
        # Match pool by network command inside the block if possible
        return None
    return None


def build_aligned_cli_diff(expected_cli: str, dev: ParsedDevice) -> List[AlignedCliLine]:
    """
    Produces a true line-by-line Cisco IOS config comparison between the expected running-config
    and the student's actual running-config, aligning blocks (interfaces, routing, DHCP pools, lines)
    and handling encrypted passwords/hashes intelligently.
    """
    stu_globals, stu_blocks = _parse_raw_into_blocks(dev.raw_text)
    exp_globals, exp_blocks = _parse_raw_into_blocks(expected_cli)

    aligned: List[AlignedCliLine] = []

    # 1. Align Global Commands
    for exp_g in exp_globals:
        low_g = exp_g.lower()
        if low_g.startswith("version "):
            continue

        matched_stu: Optional[str] = None
        status = "missing"
        note = "Commande absente de la configuration."

        if low_g.startswith("hostname "):
            stu_h = next((s for s in stu_globals if s.lower().startswith("hostname ")), None)
            if stu_h:
                matched_stu = stu_h
                status = "ok" if stu_h.lower() == low_g else "wrong"
                note = "OK" if status == "ok" else "Nom d'hôte différent."
        elif low_g.startswith("enable secret"):
            stu_sec = next((s for s in stu_globals if s.lower().startswith("enable secret")), None)
            stu_pwd = next((s for s in stu_globals if s.lower().startswith("enable password")), None)
            if stu_sec:
                matched_stu = stu_sec
                status = "ok"
                note = "Secret enable présent (chiffré MD5 Type 5)."
            elif stu_pwd:
                matched_stu = stu_pwd
                status = "wrong"
                note = "Utilise 'enable password' au lieu de 'enable secret'."
        elif low_g == "service password-encryption":
            stu_enc = next((s for s in stu_globals if "service password-encryption" in s.lower()), None)
            if stu_enc and not stu_enc.lower().startswith("no "):
                matched_stu = stu_enc
                status = "ok"
                note = "OK"
            elif stu_enc:
                matched_stu = stu_enc
                status = "missing"
                note = "Le chiffrement des mots de passe est désactivé ('no service password-encryption')."
        elif low_g.startswith("ip default-gateway "):
            stu_gw = next((s for s in stu_globals if s.lower().startswith("ip default-gateway ")), None)
            if stu_gw:
                matched_stu = stu_gw
                status = "ok" if stu_gw.lower() == low_g else "wrong"
                note = "OK" if status == "ok" else f"Passerelle différente de {exp_g.split()[-1]}."
        elif low_g.startswith("ip dhcp excluded-address"):
            stu_ex = [s for s in stu_globals if s.lower().startswith("ip dhcp excluded-address")]
            if low_g in [s.lower() for s in stu_ex]:
                matched_stu = next(s for s in stu_ex if s.lower() == low_g)
                status = "ok"
                note = "Plage d'exclusion conforme."
            elif stu_ex:
                matched_stu = stu_ex[0]
                status = "ok"
                note = f"{len(stu_ex)} plage(s) d'exclusion configurée(s)."
        elif low_g.startswith("ip route "):
            parts = low_g.split()
            dest_prefix = " ".join(parts[:4])  # 'ip route X.X.X.X M.M.M.M'
            exact = next((s for s in stu_globals if s.lower() == low_g), None)
            same_dest = next((s for s in stu_globals if s.lower().startswith(dest_prefix)), None)
            any_route = [s for s in stu_globals if s.lower().startswith("ip route ")]
            if exact:
                matched_stu = exact
                status = "ok"
                note = "Route statique conforme."
            elif same_dest:
                matched_stu = same_dest
                status = "wrong"
                note = "Next-hop différent de celui attendu."
            elif any_route:
                matched_stu = " ; ".join(any_route)
                status = "wrong"
                note = "Route(s) statique(s) non résumée(s) ou différente(s)."
        elif low_g == "no ip dhcp snooping information option":
            stu_opt = next((s for s in stu_globals if "ip dhcp snooping information option" in s.lower()), None)
            if stu_opt and stu_opt.lower().startswith("no "):
                matched_stu = stu_opt
                status = "ok"
                note = "Option 82 désactivée."
        else:
            exact = next((s for s in stu_globals if s.lower() == low_g), None)
            if exact:
                matched_stu = exact
                status = "ok"
                note = "OK"

        aligned.append(
            AlignedCliLine(
                section_header="Configuration Globale",
                expected_line=exp_g,
                student_line=matched_stu,
                status=status,
                note=note,
            )
        )

    # 2. Align Block Commands (Interfaces, DHCP Pools, Routing, Lines)
    for exp_hdr, exp_sublines in exp_blocks.items():
        # Match block
        stu_match = _find_student_block(stu_blocks, exp_hdr)
        if not stu_match and exp_hdr.startswith("ip dhcp pool "):
            # Match DHCP pool by its network statement
            exp_net_cmd = next((l.lower() for l in exp_sublines if l.lower().startswith("network ")), None)
            if exp_net_cmd:
                for k, v in stu_blocks.items():
                    if k.startswith("ip dhcp pool ") and any(l.lower() == exp_net_cmd for l in v):
                        stu_match = (k, v)
                        break

        stu_hdr = stu_match[0] if stu_match else None
        stu_sub = stu_match[1] if stu_match else []

        # Add block header row
        aligned.append(
            AlignedCliLine(
                section_header=exp_hdr,
                expected_line=exp_hdr,
                student_line=stu_hdr,
                status="ok" if stu_hdr else "missing",
                note="Bloc présent" if stu_hdr else f"Bloc '{exp_hdr}' absent !",
            )
        )

        for sub in exp_sublines:
            low_sub = sub.lower()
            if low_sub.startswith("description "):
                continue

            m_sub: Optional[str] = None
            st = "missing"
            nt = f"Manquant sous '{exp_hdr}'."

            if low_sub == "no shutdown":
                has_shut = next((s for s in stu_sub if s.lower() == "shutdown"), None)
                if has_shut:
                    m_sub = "shutdown"
                    st = "wrong"
                    nt = "ERREUR : L'interface est éteinte ('shutdown') !"
                elif stu_hdr:
                    m_sub = "no shutdown (implicite dans show run)"
                    st = "ok"
                    nt = "Interface active (up)."
            elif low_sub.startswith("password "):
                stu_p = next((s for s in stu_sub if s.lower().startswith("password ")), None)
                if stu_p:
                    m_sub = stu_p
                    st = "ok"
                    nt = "Mot de passe configuré."
            elif low_sub.startswith("ip address "):
                stu_ip = next((s for s in stu_sub if s.lower().startswith("ip address ")), None)
                if stu_ip:
                    m_sub = stu_ip
                    st = "ok" if stu_ip.lower() == low_sub else "wrong"
                    nt = "OK" if st == "ok" else "Adresse IP ou masque différent."
            elif low_sub.startswith("ip helper-address "):
                stu_hlp = next((s for s in stu_sub if s.lower().startswith("ip helper-address ")), None)
                if stu_hlp:
                    m_sub = stu_hlp
                    st = "ok" if stu_hlp.lower() == low_sub else "wrong"
                    nt = "Relais DHCP OK." if st == "ok" else "IP du serveur DHCP différente."
            elif low_sub.startswith("encapsulation dot1q "):
                stu_enc = next((s for s in stu_sub if s.lower().startswith("encapsulation dot1q ")), None)
                if stu_enc:
                    m_sub = stu_enc
                    st = "ok" if stu_enc.lower().split()[:3] == low_sub.split()[:3] else "wrong"
                    nt = "VLAN 802.1Q OK." if st == "ok" else "Mauvais numéro de VLAN dot1Q."
            else:
                exact_sub = next((s for s in stu_sub if s.lower() == low_sub), None)
                prefix_word = low_sub.split()[0]
                partial_sub = next((s for s in stu_sub if s.lower().startswith(prefix_word + " ")), None)
                if exact_sub:
                    m_sub = exact_sub
                    st = "ok"
                    nt = "OK"
                elif partial_sub and prefix_word in ("default-router", "domain-name", "dns-server", "switchport"):
                    m_sub = partial_sub
                    st = "wrong"
                    nt = "Valeur différente de celle attendue."

            aligned.append(
                AlignedCliLine(
                    section_header=exp_hdr,
                    expected_line=f"  {sub}",
                    student_line=f"  {m_sub}" if m_sub else None,
                    status=st,
                    note=nt,
                )
            )

    return aligned

def _find_device(devices: Dict[str, ParsedDevice], hostname: str) -> Optional[ParsedDevice]:
    h_low = hostname.lower()
    for k, v in devices.items():
        if k.lower() == h_low or v.hostname.lower() == h_low:
            return v
    return None


def _get_router_lan_gateways(devices: Dict[str, ParsedDevice]) -> List[Tuple[str, InterfaceConfig, ipaddress.IPv4Network]]:
    """Returns all active router interfaces with IP/mask so switches can dynamically find their expected default-gateway."""
    res: List[Tuple[str, InterfaceConfig, ipaddress.IPv4Network]] = []
    for dev in devices.values():
        if dev.device_type in ("router", "switch-l3"):
            for intf in dev.interfaces.values():
                if intf.ip and intf.network and intf.prefixlen:
                    try:
                        net = ipaddress.IPv4Network(f"{intf.network}/{intf.prefixlen}", strict=False)
                        res.append((dev.hostname, intf, net))
                    except Exception:
                        pass
    return res


def build_device_line_comparisons(
    exam_profile: ExamProfile,
    devices: Dict[str, ParsedDevice],
    generated_expected_configs: Optional[Dict[str, str]] = None,
) -> Dict[str, DeviceLineComparison]:
    """
    Autonomously inspects every expected device in the exam profile and produces
    a structured, visual line-by-line comparison for the teacher.
    """
    comparisons: Dict[str, DeviceLineComparison] = {}
    router_gateways = _get_router_lan_gateways(devices)

    # Identify active IPs of Rtr-5 (or DHCP server) for relay checks
    rtr5 = _find_device(devices, "Rtr-5") or _find_device(devices, "R1")
    rtr5_ips = {i.ip for i in rtr5.interfaces.values() if i.ip and not i.shutdown} if rtr5 else set()

    for exp_dev in exam_profile.expected_devices:
        if exp_dev.is_external:
            continue

        hname = exp_dev.hostname
        dtype = exp_dev.device_type
        dev = _find_device(devices, hname)

        if not dev:
            comparisons[hname] = DeviceLineComparison(
                hostname=hname,
                device_type=dtype,
                is_present=False,
                compliance_pct=0.0,
                summary_badges={"Fichier": "missing"},
                lines=[
                    ConfigLineCheck(
                        category="base",
                        block_title="Équipement Non Rendu",
                        expected_command=f"hostname {hname}",
                        student_command=None,
                        status="missing",
                        explanation=f"Aucun fichier running-config trouvé pour {hname}.",
                    )
                ],
            )
            continue

        checks: List[ConfigLineCheck] = []

        # ======================================================================
        # 1. BASIC CONFIGURATION (hostname, enable secret, service password-encryption)
        # ======================================================================
        checks.append(
            ConfigLineCheck(
                category="base",
                block_title="1. Configuration de Base",
                expected_command=f"hostname {hname}",
                student_command=f"hostname {dev.hostname}",
                status="ok" if dev.hostname.lower() == hname.lower() else "wrong",
                explanation="Nom d'hôte conforme." if dev.hostname.lower() == hname.lower() else f"Casse ou nom différent ({dev.hostname}).",
            )
        )

        if dev.enable_secret:
            checks.append(
                ConfigLineCheck(
                    category="base",
                    block_title="1. Configuration de Base",
                    expected_command="enable secret <secret>",
                    student_command="enable secret 5 <hash>",
                    status="ok",
                    explanation="Mot de passe enable chiffré (MD5/scrypt) présent.",
                )
            )
        else:
            # Check if student used weak 'enable password' instead of 'enable secret'
            has_en_pwd = "enable password" in dev.raw_text.lower()
            checks.append(
                ConfigLineCheck(
                    category="base",
                    block_title="1. Configuration de Base",
                    expected_command="enable secret <secret>",
                    student_command="enable password ..." if has_en_pwd else None,
                    status="wrong" if has_en_pwd else "missing",
                    explanation="Utilise 'enable password' (faible) au lieu de 'enable secret'." if has_en_pwd else "Oubli de 'enable secret' (bloque aussi l'accès Telnet/SSH en mode privilégié).",
                )
            )

        checks.append(
            ConfigLineCheck(
                category="base",
                block_title="1. Configuration de Base",
                expected_command="service password-encryption",
                student_command="service password-encryption" if dev.service_password_encryption else "no service password-encryption",
                status="ok" if dev.service_password_encryption else "missing",
                explanation="Chiffrement des mots de passe actif." if dev.service_password_encryption else "Oubli de 'service password-encryption' (les mots de passe console/VTY restent en clair).",
            )
        )

        # ======================================================================
        # 2. CONSOLE & VTY LINES (line con 0, line vty 0 4)
        # ======================================================================
        con_line = next((v for k, v in dev.lines.items() if "con" in k.lower()), None)
        if con_line and (con_line.password or con_line.login == "login local"):
            has_login = bool(con_line.login)
            checks.append(
                ConfigLineCheck(
                    category="lines",
                    block_title="2. Lignes Console & VTY (Accès Distant)",
                    expected_command="line con 0 -> password <pwd> + login",
                    student_command=f"line con 0 : password {'(chiffré)' if con_line.encrypted else con_line.password}, {con_line.login or 'sans login'}",
                    status="ok" if has_login else "wrong",
                    explanation="Console sécurisée." if has_login else "Mot de passe console défini mais oubli de la commande 'login' !",
                )
            )
        else:
            checks.append(
                ConfigLineCheck(
                    category="lines",
                    block_title="2. Lignes Console & VTY (Accès Distant)",
                    expected_command="line con 0 -> password <pwd> + login",
                    student_command="line con 0 (aucun mot de passe)",
                    status="missing",
                    explanation="L'accès console n'est pas protégé par mot de passe.",
                )
            )

        vty_line = next((v for k, v in dev.lines.items() if "vty" in k.lower() and (v.password or v.login == "login local")), None)
        if vty_line:
            has_login = bool(vty_line.login)
            checks.append(
                ConfigLineCheck(
                    category="lines",
                    block_title="2. Lignes Console & VTY (Accès Distant)",
                    expected_command="line vty 0 4 -> password <pwd> + login",
                    student_command=f"line {vty_line.line_name} : password {'(chiffré)' if vty_line.encrypted else vty_line.password}, {vty_line.login or 'sans login'}",
                    status="ok" if has_login else "wrong",
                    explanation="Accès distant VTY (Telnet/SSH) opérationnel." if has_login else "Mot de passe VTY présent mais 'login' manquant.",
                )
            )
        else:
            checks.append(
                ConfigLineCheck(
                    category="lines",
                    block_title="2. Lignes Console & VTY (Accès Distant)",
                    expected_command="line vty 0 4 -> password <pwd> + login",
                    student_command="line vty 0 4 : login (sans password)",
                    status="missing",
                    explanation="Aucun mot de passe sur les lignes VTY : impossible de se connecter à distance en Telnet/SSH !",
                )
            )

        # ======================================================================
        # 3. SWITCH SVI MANAGEMENT & IP DEFAULT-GATEWAY
        # ======================================================================
        if dtype in ("switch", "switch-l3"):
            svis = [i for i in dev.interfaces.values() if i.name.startswith("Vlan") and i.ip]
            if not svis:
                checks.append(
                    ConfigLineCheck(
                        category="svi_gw",
                        block_title="3. Management Switch (SVI & Default-Gateway)",
                        expected_command="interface Vlan1 -> ip address <IP> <MASQUE> + no shutdown",
                        student_command="interface Vlan1 : no ip address, shutdown",
                        status="missing",
                        explanation=f"{hname} n'a aucune adresse IP de management sur Vlan1 (ou autre VLAN) : injoignable à distance !",
                    )
                )
            else:
                svi = svis[0]
                matched_gw_ip: Optional[str] = None
                matched_rtr_name: Optional[str] = None
                try:
                    svi_ip_obj = ipaddress.IPv4Address(svi.ip)
                    for r_name, r_intf, r_net in router_gateways:
                        if svi_ip_obj in r_net:
                            matched_gw_ip = r_intf.ip
                            matched_rtr_name = r_name
                            break
                except Exception:
                    pass

                checks.append(
                    ConfigLineCheck(
                        category="svi_gw",
                        block_title=f"3. Management Switch ({svi.name} & Default-Gateway)",
                        expected_command=f"interface {svi.name} -> ip address <IP> <MASQUE>",
                        student_command=f"interface {svi.name} : ip address {svi.ip} {svi.mask}",
                        status="ok" if matched_gw_ip else "wrong",
                        explanation=(
                            f"IP {svi.ip}/{svi.prefixlen} cohérente avec le sous-réseau de {matched_rtr_name} ({matched_gw_ip})."
                            if matched_gw_ip
                            else f"L'IP {svi.ip}/{svi.prefixlen} ne correspond à aucun sous-réseau LAN des routeurs !"
                        ),
                    )
                )
                checks.append(
                    ConfigLineCheck(
                        category="svi_gw",
                        block_title=f"3. Management Switch ({svi.name} & Default-Gateway)",
                        expected_command=f"interface {svi.name} -> no shutdown",
                        student_command="shutdown" if svi.shutdown else "no shutdown (active)",
                        status="wrong" if svi.shutdown else "ok",
                        explanation="Interface SVI active." if not svi.shutdown else f"ERREUR : L'interface {svi.name} est restée éteinte ('shutdown') !",
                    )
                )

                exp_gw_str = f"ip default-gateway {matched_gw_ip or '<IP_Routeur>'}"
                if not dev.default_gateway:
                    checks.append(
                        ConfigLineCheck(
                            category="svi_gw",
                            block_title=f"3. Management Switch ({svi.name} & Default-Gateway)",
                            expected_command=exp_gw_str,
                            student_command=None,
                            status="missing",
                            explanation=f"Oubli de '{exp_gw_str}' : {hname} ne peut pas répondre aux pings hors de son sous-réseau local !",
                        )
                    )
                elif matched_gw_ip and dev.default_gateway != matched_gw_ip:
                    checks.append(
                        ConfigLineCheck(
                            category="svi_gw",
                            block_title=f"3. Management Switch ({svi.name} & Default-Gateway)",
                            expected_command=exp_gw_str,
                            student_command=f"ip default-gateway {dev.default_gateway}",
                            status="wrong",
                            explanation=f"Passerelle incorrecte ({dev.default_gateway} au lieu de {matched_gw_ip} sur {matched_rtr_name}).",
                        )
                    )
                else:
                    checks.append(
                        ConfigLineCheck(
                            category="svi_gw",
                            block_title=f"3. Management Switch ({svi.name} & Default-Gateway)",
                            expected_command=exp_gw_str,
                            student_command=f"ip default-gateway {dev.default_gateway}",
                            status="ok",
                            explanation="Passerelle par défaut conforme au routeur local.",
                        )
                    )

        # ======================================================================
        # 4. INTERFACES, SUB-INTERFACES (RoaS) & TRUNKS / ACCESS PORTS
        # ======================================================================
        if dtype == "router":
            # Check expected links involving this router
            my_links = [
                lk for lk in exam_profile.expected_links
                if lk.source.lower() == hname.lower() or lk.target.lower() == hname.lower()
            ]
            for lk in my_links:
                is_src = lk.source.lower() == hname.lower()
                my_port_short = lk.source_port if is_src else lk.target_port
                peer_name = lk.target if is_src else lk.source
                peer_port_short = lk.target_port if is_src else lk.source_port

                # Match interface on dev
                matched_intf = next(
                    (i for i in dev.interfaces.values() if i.short_name.lower() == (my_port_short or "").lower()),
                    None,
                )

                # Special case: Router-on-a-Stick on Rtr-4 Fa0/1
                if hname == "Rtr-4" and my_port_short == "Fa0/1":
                    parent_ok = matched_intf and not matched_intf.shutdown
                    checks.append(
                        ConfigLineCheck(
                            category="interfaces",
                            block_title="4. Interface FastEthernet0/1 (Router-on-a-Stick vers Sw-41)",
                            expected_command="interface FastEthernet0/1 -> no shutdown",
                            student_command="no shutdown" if parent_ok else "shutdown",
                            status="ok" if parent_ok else "wrong",
                            explanation="Interface physique parente active." if parent_ok else "L'interface parente Fa0/1 est éteinte (shutdown) !",
                        )
                    )
                    for vlan_id in (1, 51):
                        sub_i = next(
                            (
                                i for i in dev.interfaces.values()
                                if i.name.startswith("FastEthernet0/1.") and i.encapsulation_dot1q == vlan_id
                            ),
                            None,
                        )
                        if not sub_i or not sub_i.ip:
                            checks.append(
                                ConfigLineCheck(
                                    category="interfaces",
                                    block_title=f"4. Sous-interface FastEthernet0/1.{vlan_id} (VLAN {vlan_id})",
                                    expected_command=f"encapsulation dot1Q {vlan_id} + ip address <IP> <MASQUE>",
                                    student_command=None,
                                    status="missing",
                                    explanation=f"Sous-interface 802.1Q pour le VLAN {vlan_id} absente ou sans adresse IP.",
                                )
                            )
                        else:
                            checks.append(
                                ConfigLineCheck(
                                    category="interfaces",
                                    block_title=f"4. Sous-interface {sub_i.name} (VLAN {vlan_id})",
                                    expected_command=f"encapsulation dot1Q {vlan_id} + ip address <IP> <MASQUE>",
                                    student_command=f"encapsulation dot1Q {sub_i.encapsulation_dot1q}{' native' if sub_i.encapsulation_native else ''} | ip address {sub_i.ip} {sub_i.mask}",
                                    status="ok",
                                    explanation=f"Passerelle VLAN {vlan_id} configurée ({sub_i.ip}/{sub_i.prefixlen}).",
                                )
                            )
                            # Check ip helper-address toward Rtr-5
                            exp_helper = next(iter(sorted(rtr5_ips)), "<IP_Rtr-5>")
                            if not sub_i.helper_addresses:
                                checks.append(
                                    ConfigLineCheck(
                                        category="interfaces",
                                        block_title=f"4. Sous-interface {sub_i.name} (VLAN {vlan_id})",
                                        expected_command=f"ip helper-address {exp_helper}",
                                        student_command=None,
                                        status="missing",
                                        explanation=f"Oubli de 'ip helper-address' sur {sub_i.short_name} : les PC du VLAN {vlan_id} n'obtiendront pas d'IP depuis Rtr-5 !",
                                    )
                                )
                            else:
                                h_val = sub_i.helper_addresses[0]
                                h_ok = not rtr5_ips or h_val in rtr5_ips
                                checks.append(
                                    ConfigLineCheck(
                                        category="interfaces",
                                        block_title=f"4. Sous-interface {sub_i.name} (VLAN {vlan_id})",
                                        expected_command=f"ip helper-address {exp_helper}",
                                        student_command=f"ip helper-address {h_val}",
                                        status="ok" if h_ok else "wrong",
                                        explanation="Relais DHCP vers Rtr-5 valide." if h_ok else f"L'IP helper {h_val} n'appartient pas à Rtr-5 ({', '.join(sorted(rtr5_ips))}).",
                                    )
                                )
                    continue

                # Standard Router Interface (or sub-interface on Fa0/0 / Fa0/1)
                sub_candidates = [
                    i for i in dev.interfaces.values()
                    if my_port_short and i.short_name.lower().startswith(my_port_short.lower() + ".") and i.ip
                ]
                active_intf = matched_intf if (matched_intf and matched_intf.ip) else (sub_candidates[0] if sub_candidates else matched_intf)

                block_lbl = f"4. Interface {my_port_short} (vers {peer_name})"
                if not active_intf or not active_intf.ip:
                    checks.append(
                        ConfigLineCheck(
                            category="interfaces",
                            block_title=block_lbl,
                            expected_command=f"ip address <IP> <MASQUE> + no shutdown",
                            student_command="no ip address" if active_intf else None,
                            status="missing",
                            explanation=f"Aucune adresse IP configurée sur {my_port_short} vers {peer_name}.",
                        )
                    )
                else:
                    # Check peer consistency if peer is a router
                    peer_dev = _find_device(devices, peer_name)
                    peer_intf = None
                    if peer_dev and peer_dev.device_type == "router" and peer_port_short:
                        peer_intf = next(
                            (i for i in peer_dev.interfaces.values() if i.short_name.lower() == peer_port_short.lower()),
                            None,
                        )
                    subnet_ok = True
                    subnet_msg = f"Adressage {active_intf.ip}/{active_intf.prefixlen} actif."
                    if lk.fixed_subnet == "172.16.0.0/24" and active_intf.network != "172.16.0.0":
                        subnet_ok = False
                        subnet_msg = f"Attendu dans le Réseau Cantonal 172.16.0.0/24 (trouvé {active_intf.ip}/{active_intf.prefixlen})."
                    elif peer_intf and peer_intf.ip:
                        if active_intf.network != peer_intf.network or active_intf.prefixlen != peer_intf.prefixlen:
                            subnet_ok = False
                            subnet_msg = f"Incohérence de sous-réseau avec {peer_name}:{peer_port_short} ({peer_intf.ip}/{peer_intf.prefixlen}) !"
                        elif active_intf.ip == peer_intf.ip:
                            subnet_ok = False
                            subnet_msg = f"Conflit d'adresse IP ({active_intf.ip}) avec {peer_name}:{peer_port_short} !"

                    checks.append(
                        ConfigLineCheck(
                            category="interfaces",
                            block_title=block_lbl,
                            expected_command=f"ip address {active_intf.ip} {active_intf.mask} + no shutdown",
                            student_command=f"ip address {active_intf.ip} {active_intf.mask} ({'shutdown' if active_intf.shutdown else 'no shutdown'})",
                            status="ok" if (subnet_ok and not active_intf.shutdown) else "wrong",
                            explanation=subnet_msg if not active_intf.shutdown else f"L'interface {active_intf.short_name} est éteinte (shutdown) !",
                        )
                    )

                    # Check ip helper-address on Edge Fa0/0 toward Rtr-5
                    if hname == "Edge" and my_port_short == "Fa0/0":
                        exp_helper = next(iter(sorted(rtr5_ips)), "<IP_Rtr-5>")
                        if not active_intf.helper_addresses:
                            checks.append(
                                ConfigLineCheck(
                                    category="interfaces",
                                    block_title=block_lbl,
                                    expected_command=f"ip helper-address {exp_helper}",
                                    student_command=None,
                                    status="missing",
                                    explanation="Oubli de 'ip helper-address' sur Edge:Fa0/0 : PC1 (Sw-1) ne peut pas joindre le serveur DHCP Rtr-5 !",
                                )
                            )
                        else:
                            h_val = active_intf.helper_addresses[0]
                            h_ok = not rtr5_ips or h_val in rtr5_ips
                            checks.append(
                                ConfigLineCheck(
                                    category="interfaces",
                                    block_title=block_lbl,
                                    expected_command=f"ip helper-address {exp_helper}",
                                    student_command=f"ip helper-address {h_val}",
                                    status="ok" if h_ok else "wrong",
                                    explanation="Relais DHCP vers Rtr-5 valide." if h_ok else f"L'IP helper {h_val} n'est pas une IP active de Rtr-5.",
                                )
                            )

        # ======================================================================
        # 5. SWITCH TRUNKS, VLANs & L2 SECURITY (Sw-1, Sw-41, Sw-42, Sw-3)
        # ======================================================================
        if dtype == "switch":
            if hname in ("Sw-41", "Sw-42"):
                expected_trunks = ["GigabitEthernet0/1", "GigabitEthernet0/2"] if hname == "Sw-41" else ["GigabitEthernet0/2"]
                for t_port in expected_trunks:
                    t_intf = dev.interfaces.get(t_port)
                    is_trunk = t_intf and t_intf.switchport_mode == "trunk"
                    checks.append(
                        ConfigLineCheck(
                            category="interfaces",
                            block_title=f"4. Port Trunk {t_port}",
                            expected_command="switchport mode trunk (+ allowed vlan 1,51)",
                            student_command=(
                                f"switchport mode {t_intf.switchport_mode or 'dynamic (défaut)'}"
                                + (f", allowed vlan {t_intf.trunk_allowed_vlans}" if t_intf and t_intf.trunk_allowed_vlans else "")
                            ) if t_intf else None,
                            status="ok" if is_trunk else "missing",
                            explanation="Lien Trunk 802.1Q actif." if is_trunk else f"{t_port} n'est pas configuré en 'switchport mode trunk' !",
                        )
                    )

            if hname == "Sw-42":
                fa24 = dev.interfaces.get("FastEthernet0/24")
                v51_ok = fa24 and fa24.access_vlan == 51
                checks.append(
                    ConfigLineCheck(
                        category="interfaces",
                        block_title="4. Ports d'Accès PC41 (VLAN 1) & PC42 (VLAN 51)",
                        expected_command="interface FastEthernet0/24 -> switchport mode access + switchport access vlan 51",
                        student_command=(
                            f"mode {fa24.switchport_mode or 'default'}, access vlan {fa24.access_vlan or 1}"
                        ) if fa24 else None,
                        status="ok" if v51_ok else "missing",
                        explanation="PC42 (Fa0/24) correctement placé dans le VLAN 51." if v51_ok else "Fa0/24 n'est pas attribué au VLAN 51 ('switchport access vlan 51' manquant).",
                    )
                )

            # Green Zone DHCP Snooping (Sw-1, Sw-41, Sw-42)
            if hname in ("Sw-1", "Sw-41", "Sw-42"):
                checks.append(
                    ConfigLineCheck(
                        category="security_l2",
                        block_title="5. Sécurité DHCP Snooping (Anti-Usurpation Zone Verte)",
                        expected_command="ip dhcp snooping",
                        student_command="ip dhcp snooping" if dev.dhcp_snooping.enabled else None,
                        status="ok" if dev.dhcp_snooping.enabled else "missing",
                        explanation="DHCP Snooping global activé." if dev.dhcp_snooping.enabled else "Oubli de 'ip dhcp snooping' global.",
                    )
                )
                exp_vlans = "1,51" if hname in ("Sw-41", "Sw-42") else "1"
                stu_vlans = ",".join(dev.dhcp_snooping.vlans)
                vlan_ok = bool(stu_vlans) and ("51" in stu_vlans if hname in ("Sw-41", "Sw-42") else True)
                checks.append(
                    ConfigLineCheck(
                        category="security_l2",
                        block_title="5. Sécurité DHCP Snooping (Anti-Usurpation Zone Verte)",
                        expected_command=f"ip dhcp snooping vlan {exp_vlans}",
                        student_command=f"ip dhcp snooping vlan {stu_vlans}" if stu_vlans else None,
                        status="ok" if vlan_ok else ("wrong" if stu_vlans else "missing"),
                        explanation="Inspection DHCP active sur les VLANs." if vlan_ok else f"Attendu 'ip dhcp snooping vlan {exp_vlans}'.",
                    )
                )
                checks.append(
                    ConfigLineCheck(
                        category="security_l2",
                        block_title="5. Sécurité DHCP Snooping (Anti-Usurpation Zone Verte)",
                        expected_command="no ip dhcp snooping information option",
                        student_command="no ip dhcp snooping information option" if dev.dhcp_snooping.option_82_disabled else None,
                        status="ok" if dev.dhcp_snooping.option_82_disabled else "missing",
                        explanation="Option 82 désactivée (indispensable avec relais DHCP IOS)." if dev.dhcp_snooping.option_82_disabled else "Oubli de 'no ip dhcp snooping information option' : le routeur rejette les paquets DHCP avec Option 82 à 0.0.0.0 !",
                    )
                )
                trusted_ports = [i.short_name for i in dev.interfaces.values() if i.dhcp_snooping_trust]
                checks.append(
                    ConfigLineCheck(
                        category="security_l2",
                        block_title="5. Sécurité DHCP Snooping (Anti-Usurpation Zone Verte)",
                        expected_command="ip dhcp snooping trust (sur port(s) Uplink/Trunk)",
                        student_command=f"trust sur : {', '.join(trusted_ports)}" if trusted_ports else None,
                        status="ok" if trusted_ports else "missing",
                        explanation=f"Port(s) {', '.join(trusted_ports)} en trust." if trusted_ports else "Aucun port Uplink/Trunk en 'ip dhcp snooping trust' : les réponses du serveur DHCP seront bloquées !",
                    )
                )

            # Blue Zone Anti-Starvation on Sw-3
            if hname == "Sw-3":
                psec_ports = [i for i in dev.interfaces.values() if i.port_security_enabled]
                rate_ports = [i for i in dev.interfaces.values() if i.dhcp_snooping_rate_limit is not None]
                if psec_ports or rate_ports:
                    desc_parts = []
                    if psec_ports:
                        p0 = psec_ports[0]
                        desc_parts.append(
                            f"port-security ({len(psec_ports)} ports, sticky={p0.port_security_mac_sticky}, violation={p0.port_security_violation or 'shutdown'})"
                        )
                    if rate_ports:
                        r0 = rate_ports[0]
                        desc_parts.append(f"dhcp snooping limit rate {r0.dhcp_snooping_rate_limit} ({len(rate_ports)} ports)")
                    checks.append(
                        ConfigLineCheck(
                            category="security_l2",
                            block_title="5. Protection Anti-Épuisement DHCP (Zone Bleue Sw-3)",
                            expected_command="switchport port-security (sticky/violation) ET/OU ip dhcp snooping limit rate",
                            student_command=" + ".join(desc_parts),
                            status="ok",
                            explanation="Protection contre l'épuisement de ressources DHCP active sur Sw-3.",
                        )
                    )
                else:
                    checks.append(
                        ConfigLineCheck(
                            category="security_l2",
                            block_title="5. Protection Anti-Épuisement DHCP (Zone Bleue Sw-3)",
                            expected_command="switchport port-security (sticky/violation) ET/OU ip dhcp snooping limit rate",
                            student_command=None,
                            status="missing",
                            explanation="Aucune protection anti-famine (ni Port-Security, ni DHCP rate-limit) configurée sur Sw-3.",
                        )
                    )

                # Check forbidden trust on client ports Fa0/23-24
                bad_trust = [i.short_name for i in dev.interfaces.values() if i.dhcp_snooping_trust and i.short_name in ("Fa0/23", "Fa0/24")]
                if bad_trust:
                    checks.append(
                        ConfigLineCheck(
                            category="security_l2",
                            block_title="5. Protection Anti-Épuisement DHCP (Zone Bleue Sw-3)",
                            expected_command="Pas de 'ip dhcp snooping trust' sur les ports PC (Fa0/23-24)",
                            student_command=f"ip dhcp snooping trust sur {', '.join(bad_trust)}",
                            status="forbidden",
                            explanation=f"FAILLE : Les ports clients {', '.join(bad_trust)} sont déclarés en 'trust' !",
                        )
                    )

        # ======================================================================
        # 6. ROUTING & DHCP POOLS ON ROUTERS (ISP, Edge, Rtr-4, Rtr-5, Rtr-3)
        # ======================================================================
        if dtype == "router":
            if hname == "ISP":
                eig = dev.routing.eigrp.get(65200)
                checks.append(
                    ConfigLineCheck(
                        category="routing",
                        block_title="5. Routage EIGRP 65200 & Redistribution Statique",
                        expected_command="router eigrp 65200 -> network 172.16.0.0 + redistribute static",
                        student_command=(
                            f"router eigrp 65200 (redistribute static={eig.redistribute_static})" if eig else None
                        ),
                        status="ok" if (eig and eig.redistribute_static) else ("wrong" if eig else "missing"),
                        explanation=(
                            "EIGRP 65200 avec redistribute static actif."
                            if (eig and eig.redistribute_static)
                            else "Oubli de 'redistribute static' dans EIGRP 65200 : le Réseau Cantonal ne peut pas répondre aux pings !"
                        ),
                    )
                )
                if dev.routing.rip.enabled or (eig and eig.redistribute_rip):
                    checks.append(
                        ConfigLineCheck(
                            category="routing",
                            block_title="5. Routage EIGRP 65200 & Redistribution Statique",
                            expected_command="Aucun processus RIP sur ISP (Routage statique uniquement vers Edge)",
                            student_command="router rip / redistribute rip",
                            status="forbidden",
                            explanation="INTERDIT : La consigne impose 'Le routage entre Edge et ISP est du routage statique'.",
                        )
                    )
                non_def = [r for r in dev.routing.static_routes if r.dest != "0.0.0.0"]
                if non_def:
                    checks.append(
                        ConfigLineCheck(
                            category="routing",
                            block_title="5. Routage Statique vers Edge (Minimum de routes)",
                            expected_command="ip route <Réseau_Résumé> <Masque> <IP_Edge>",
                            student_command=" ; ".join(r.raw for r in non_def),
                            status="ok" if len(non_def) <= 2 else "wrong",
                            explanation=(
                                "Route statique résumée propre vers Edge."
                                if len(non_def) == 1
                                else f"{len(non_def)} routes statiques configurées (préférez une route résumée unique)."
                            ),
                        )
                    )
                else:
                    checks.append(
                        ConfigLineCheck(
                            category="routing",
                            block_title="5. Routage Statique vers Edge (Minimum de routes)",
                            expected_command="ip route <Réseau_Résumé> <Masque> <IP_Edge>",
                            student_command=dev.routing.static_routes[0].raw if dev.routing.static_routes else None,
                            status="wrong" if dev.routing.static_routes else "missing",
                            explanation="Aucune route statique vers les réseaux internes de Edge (ou route 0.0.0.0/0 inversée).",
                        )
                    )

            if hname in ("Edge", "Rtr-4", "Rtr-5", "Rtr-3"):
                rip = dev.routing.rip
                if hname == "Edge":
                    def_r = [r for r in dev.routing.static_routes if r.dest == "0.0.0.0"]
                    checks.append(
                        ConfigLineCheck(
                            category="routing",
                            block_title="5. Route Statique par Défaut vers ISP",
                            expected_command="ip route 0.0.0.0 0.0.0.0 <IP_ISP>",
                            student_command=def_r[0].raw if def_r else None,
                            status="ok" if def_r else "missing",
                            explanation="Route par défaut vers ISP présente." if def_r else "Route par défaut 'ip route 0.0.0.0 0.0.0.0' manquante sur Edge.",
                        )
                    )
                    prop_ok = rip.enabled and (rip.default_information_originate or rip.redistribute_static)
                    checks.append(
                        ConfigLineCheck(
                            category="routing",
                            block_title="5. Routage RIPv2",
                            expected_command="default-information originate (ou redistribute static)",
                            student_command=(
                                "default-information originate"
                                if rip.default_information_originate
                                else ("redistribute static" if rip.redistribute_static else None)
                            ),
                            status="ok" if prop_ok else "missing",
                            explanation="Propagation de la route par défaut dans RIP active." if prop_ok else "La route par défaut n'est pas annoncée aux autres routeurs RIP !",
                        )
                    )

                # RIPv2 checks
                v2_ok = rip.enabled and rip.version == 2 and rip.no_auto_summary
                checks.append(
                    ConfigLineCheck(
                        category="routing",
                        block_title="5. Routage RIPv2",
                        expected_command="router rip -> version 2 + no auto-summary + network ...",
                        student_command=(
                            f"router rip : version {rip.version}, no auto-summary={rip.no_auto_summary}, networks={','.join(rip.networks)}"
                            if rip.enabled
                            else None
                        ),
                        status="ok" if v2_ok else ("wrong" if rip.enabled else "missing"),
                        explanation="RIPv2 classless actif." if v2_ok else "Vérifiez 'version 2' et 'no auto-summary' sous 'router rip'.",
                    )
                )
                checks.append(
                    ConfigLineCheck(
                        category="routing",
                        block_title="5. Routage RIPv2",
                        expected_command="passive-interface <Interfaces_LAN>",
                        student_command=(
                            f"passive-interface : {', '.join(rip.passive_interfaces)}" if rip.passive_interfaces else None
                        ),
                        status="ok" if rip.passive_interfaces else "missing",
                        explanation=(
                            f"Interfaces passives : {', '.join(rip.passive_interfaces)}."
                            if rip.passive_interfaces
                            else "Aucune 'passive-interface' configurée (les annonces RIP sortent vers les LANs)."
                        ),
                    )
                )

            # DHCP Pools on Rtr-5 (and Rtr-3 if local or relay)
            if hname == "Rtr-3" and not dev.dhcp_pools:
                # Check if Rtr-3 has ip helper-address on Fa0/1 (or Fa0/1.x) toward Rtr-5
                fa01_intfs = [i for i in dev.interfaces.values() if i.name == "FastEthernet0/1" or i.name.startswith("FastEthernet0/1.")]
                helpers = [h for i in fa01_intfs for h in i.helper_addresses]
                exp_helper = next(iter(sorted(rtr5_ips)), "<IP_Rtr-5>")
                if helpers:
                    h_ok = not rtr5_ips or helpers[0] in rtr5_ips
                    checks.append(
                        ConfigLineCheck(
                            category="dhcp",
                            block_title="6. Service DHCP Filiale (blue.cc.ch)",
                            expected_command=f"Pool DHCP local sur Rtr-3 OU ip helper-address {exp_helper}",
                            student_command=f"ip helper-address {helpers[0]} (Relais vers Rtr-5)",
                            status="ok" if h_ok else "wrong",
                            explanation="Relais DHCP vers Rtr-5 actif pour la zone bleue." if h_ok else f"L'IP helper {helpers[0]} ne correspond pas à Rtr-5.",
                        )
                    )
                else:
                    checks.append(
                        ConfigLineCheck(
                            category="dhcp",
                            block_title="6. Service DHCP Filiale (blue.cc.ch)",
                            expected_command=f"ip dhcp pool <BLUE> (local) OU ip helper-address {exp_helper} (sur Fa0/1)",
                            student_command=None,
                            status="missing",
                            explanation="Ni pool DHCP local sur Rtr-3, ni 'ip helper-address' sur Fa0/1 : les PC de la zone bleue n'auront pas d'adresse IP !",
                        )
                    )

            if hname == "Rtr-5" or (hname == "Rtr-3" and dev.dhcp_pools):
                checks.append(
                    ConfigLineCheck(
                        category="dhcp",
                        block_title="6. Serveur DHCP (Exclusions & Pools)",
                        expected_command="ip dhcp excluded-address <début> <fin>",
                        student_command=(
                            f"{len(dev.dhcp_excluded_ranges)} plage(s) exclue(s)" if dev.dhcp_excluded_ranges else None
                        ),
                        status="ok" if dev.dhcp_excluded_ranges else "missing",
                        explanation="Adresses d'infrastructure exclues du DHCP." if dev.dhcp_excluded_ranges else "Oubli de 'ip dhcp excluded-address'.",
                    )
                )
                if not dev.dhcp_pools:
                    checks.append(
                        ConfigLineCheck(
                            category="dhcp",
                            block_title="6. Serveur DHCP (Exclusions & Pools)",
                            expected_command="ip dhcp pool <NOM> (network, default-router, dns-server, domain-name)",
                            student_command=None,
                            status="missing",
                            explanation=f"Aucun pool DHCP configuré sur {hname} !",
                        )
                    )
                else:
                    for p in dev.dhcp_pools.values():
                        p_ok = bool(p.network and p.default_router and p.domain_name and p.dns_servers)
                        checks.append(
                            ConfigLineCheck(
                                category="dhcp",
                                block_title=f"6. Pool DHCP '{p.name}'",
                                expected_command="network + default-router + dns-server + domain-name",
                                student_command=f"net {p.network}/{p.prefixlen} | gw {p.default_router} | dns {','.join(p.dns_servers)} | domain {p.domain_name}",
                                status="ok" if p_ok else "wrong",
                                explanation="Pool DHCP complet." if p_ok else "Paramètre manquant dans le pool (vérifiez default-router, dns-server ou domain-name).",
                            )
                        )

        # Compute summary counts for this device
        ok_cnt = sum(1 for c in checks if c.status == "ok")
        miss_cnt = sum(1 for c in checks if c.status == "missing")
        wrong_cnt = sum(1 for c in checks if c.status == "wrong")
        forb_cnt = sum(1 for c in checks if c.status == "forbidden")
        total_cnt = max(1, len(checks))
        pct = round((ok_cnt / total_cnt) * 100.0, 1)

        # Category badges
        badges: Dict[str, str] = {}
        for cat_key, cat_label in [
            ("base", "Base"),
            ("lines", "Console/VTY"),
            ("svi_gw", "SVI & GW"),
            ("interfaces", "Interfaces/VLAN"),
            ("routing", "Routage"),
            ("dhcp", "DHCP"),
            ("security_l2", "Sécurité L2"),
        ]:
            cat_items = [c for c in checks if c.category == cat_key]
            if not cat_items:
                continue
            if all(c.status == "ok" for c in cat_items):
                badges[cat_label] = "ok"
            elif any(c.status in ("missing", "forbidden") for c in cat_items):
                badges[cat_label] = "error"
            else:
                badges[cat_label] = "warning"

        exp_cli_str = (generated_expected_configs or {}).get(hname, "")
        aligned_cli_list = build_aligned_cli_diff(exp_cli_str, dev) if exp_cli_str else []

        comparisons[hname] = DeviceLineComparison(
            hostname=hname,
            device_type=dtype,
            is_present=True,
            ok_count=ok_cnt,
            missing_count=miss_cnt,
            wrong_count=wrong_cnt,
            forbidden_count=forb_cnt,
            compliance_pct=pct,
            summary_badges=badges,
            lines=checks,
            aligned_cli=aligned_cli_list,
        )

    return comparisons
