"""
Pure-Python Cisco Packet Tracer (.pkt / .pka) Decryptor & Running-Config Extractor.
Supports Packet Tracer 7.3+ / 8.x Twofish-EAX + zlib format to extract all device
running-configs and PC IP/DHCP configurations directly from a .pkt file!
"""

import struct
import xml.etree.ElementTree as ET
import zlib
from typing import Any, Dict, List, Optional, Tuple


# ==============================================================================
# PURE-PYTHON TWOFISH-128 IMPLEMENTATION (FOR PACKET TRACER .PKT KEY = [137]*16)
# ==============================================================================

MDS = [
    [0x01, 0xEF, 0x5B, 0x5B],
    [0x5B, 0xEF, 0xEF, 0x01],
    [0xEF, 0x5B, 0x01, 0xEF],
    [0xEF, 0x01, 0xEF, 0x5B],
]

RS = [
    [0x01, 0xA4, 0x55, 0x87, 0x5A, 0x58, 0xDB, 0x9E],
    [0xA4, 0x56, 0x82, 0xF3, 0x1E, 0xC6, 0x68, 0xE5],
    [0x02, 0xA1, 0xFC, 0xC1, 0x47, 0xAE, 0x3D, 0x19],
    [0xA4, 0x55, 0x87, 0x5A, 0x58, 0xDB, 0x9E, 0x03],
]

Q0 = [
    [0x8, 0x1, 0x7, 0xD, 0x6, 0xF, 0x3, 0x2, 0x0, 0xB, 0x5, 0x9, 0xE, 0xC, 0xA, 0x4],
    [0xE, 0xC, 0xB, 0x8, 0x1, 0x2, 0x3, 0x5, 0xF, 0x4, 0xA, 0x6, 0x7, 0x0, 0x9, 0xD],
    [0xB, 0xA, 0x5, 0xE, 0x6, 0xD, 0x9, 0x0, 0xC, 0x8, 0xF, 0x3, 0x2, 0x4, 0x7, 0x1],
    [0xD, 0x7, 0xF, 0x4, 0x1, 0x2, 0x6, 0xE, 0x9, 0xB, 0x3, 0x0, 0x8, 0x5, 0xC, 0xA],
]

Q1 = [
    [0x2, 0x8, 0xB, 0xD, 0xF, 0x7, 0x6, 0xE, 0x3, 0x1, 0x9, 0x4, 0x0, 0xA, 0xC, 0x5],
    [0x1, 0xE, 0x2, 0xB, 0x4, 0xC, 0x3, 0x7, 0x6, 0xD, 0xA, 0x5, 0xF, 0x9, 0x0, 0x8],
    [0x4, 0xC, 0x7, 0x5, 0x1, 0x6, 0x9, 0xA, 0x0, 0xE, 0xD, 0x8, 0x2, 0xB, 0x3, 0xF],
    [0xB, 0x9, 0x5, 0x1, 0xC, 0x3, 0xD, 0xE, 0x6, 0x4, 0x7, 0xF, 0x2, 0x0, 0x8, 0xA],
]


def _gf_mult(a: int, b: int, poly: int) -> int:
    res = 0
    while b:
        if b & 1:
            res ^= a
        a <<= 1
        if a & 0x100:
            a ^= poly
        b >>= 1
    return res & 0xFF


def _q_perm(x: int, t: List[List[int]]) -> int:
    a0, b0 = (x >> 4) & 0xF, x & 0xF
    a1 = a0 ^ b0
    b1 = (a0 ^ ((b0 << 3) | (b0 >> 1)) ^ ((a0 << 3) & 0xF)) & 0xF
    a2, b2 = t[0][a1], t[1][b1]
    a3 = a2 ^ b2
    b3 = (a2 ^ ((b2 << 3) | (b2 >> 1)) ^ ((a2 << 3) & 0xF)) & 0xF
    a4, b4 = t[2][a3], t[3][b3]
    return (b4 << 4) | a4


Q_TABLES = [
    [_q_perm(i, Q0) for i in range(256)],
    [_q_perm(i, Q1) for i in range(256)],
]


def _ror32(val: int, bits: int) -> int:
    return ((val >> bits) | (val << (32 - bits))) & 0xFFFFFFFF


def _rol32(val: int, bits: int) -> int:
    return ((val << bits) | (val >> (32 - bits))) & 0xFFFFFFFF


class Twofish128:
    def __init__(self, key: bytes):
        assert len(key) == 16
        m_e = [struct.unpack("<I", key[0:4])[0], struct.unpack("<I", key[8:12])[0]]
        m_o = [struct.unpack("<I", key[4:8])[0], struct.unpack("<I", key[12:16])[0]]

        s_box_key = [0, 0]
        for i in range(2):
            k_bytes = key[i * 8 : (i + 1) * 8]
            s_vec = 0
            for r in range(4):
                acc = 0
                for c in range(8):
                    acc ^= _gf_mult(RS[r][c], k_bytes[c], 0x14D)
                s_vec |= acc << (8 * r)
            s_box_key[i] = s_vec

        self.K = [0] * 40
        rho = 0x01010101
        for i in range(20):
            a = self._h(2 * i * rho, m_e)
            b = _rol32(self._h((2 * i + 1) * rho, m_o), 8)
            self.K[2 * i] = (a + b) & 0xFFFFFFFF
            self.K[2 * i + 1] = _rol32((a + 2 * b) & 0xFFFFFFFF, 9)

        # Precompute S-box MDS tables g0, g1, g2, g3
        self.g0 = [0] * 256
        self.g1 = [0] * 256
        self.g2 = [0] * 256
        self.g3 = [0] * 256
        for x in range(256):
            y = self._h_sbox_bytes(x, s_box_key)
            for j, tbl in enumerate((self.g0, self.g1, self.g2, self.g3)):
                b_j = y[j]
                m0 = _gf_mult(MDS[0][j], b_j, 0x169)
                m1 = _gf_mult(MDS[1][j], b_j, 0x169)
                m2 = _gf_mult(MDS[2][j], b_j, 0x169)
                m3 = _gf_mult(MDS[3][j], b_j, 0x169)
                tbl[x] = m0 | (m1 << 8) | (m2 << 16) | (m3 << 24)

    def _h_sbox_bytes(self, x: int, L: List[int]) -> List[int]:
        y0 = y1 = y2 = y3 = x
        l1 = L[1]
        y0 = Q_TABLES[0][y0] ^ (l1 & 0xFF)
        y1 = Q_TABLES[1][y1] ^ ((l1 >> 8) & 0xFF)
        y2 = Q_TABLES[0][y2] ^ ((l1 >> 16) & 0xFF)
        y3 = Q_TABLES[1][y3] ^ ((l1 >> 24) & 0xFF)

        l0 = L[0]
        y0 = Q_TABLES[1][Q_TABLES[0][y0] ^ (l0 & 0xFF)]
        y1 = Q_TABLES[0][Q_TABLES[0][y1] ^ ((l0 >> 8) & 0xFF)]
        y2 = Q_TABLES[1][Q_TABLES[1][y2] ^ ((l0 >> 16) & 0xFF)]
        y3 = Q_TABLES[0][Q_TABLES[1][y3] ^ ((l0 >> 24) & 0xFF)]
        return [y0, y1, y2, y3]

    def _h(self, X: int, L: List[int]) -> int:
        b0 = X & 0xFF
        b1 = (X >> 8) & 0xFF
        b2 = (X >> 16) & 0xFF
        b3 = (X >> 24) & 0xFF

        l1 = L[1]
        y0 = Q_TABLES[0][b0] ^ (l1 & 0xFF)
        y1 = Q_TABLES[1][b1] ^ ((l1 >> 8) & 0xFF)
        y2 = Q_TABLES[0][b2] ^ ((l1 >> 16) & 0xFF)
        y3 = Q_TABLES[1][b3] ^ ((l1 >> 24) & 0xFF)

        l0 = L[0]
        y0 = Q_TABLES[1][Q_TABLES[0][y0] ^ (l0 & 0xFF)]
        y1 = Q_TABLES[0][Q_TABLES[0][y1] ^ ((l0 >> 8) & 0xFF)]
        y2 = Q_TABLES[1][Q_TABLES[1][y2] ^ ((l0 >> 16) & 0xFF)]
        y3 = Q_TABLES[0][Q_TABLES[1][y3] ^ ((l0 >> 24) & 0xFF)]

        y = [y0, y1, y2, y3]
        z = 0
        for r in range(4):
            acc = 0
            for c in range(4):
                acc ^= _gf_mult(MDS[r][c], y[c], 0x169)
            z |= acc << (8 * r)
        return z

    def _g(self, X: int) -> int:
        return (
            self.g0[X & 0xFF]
            ^ self.g1[(X >> 8) & 0xFF]
            ^ self.g2[(X >> 16) & 0xFF]
            ^ self.g3[(X >> 24) & 0xFF]
        )

    def encrypt_block(self, block: bytes) -> bytes:
        r0, r1, r2, r3 = struct.unpack("<4I", block)
        K = self.K
        r0 ^= K[0]
        r1 ^= K[1]
        r2 ^= K[2]
        r3 ^= K[3]

        for rnd in range(8):
            t0 = self._g(r0)
            t1 = self._g(_rol32(r1, 8))
            f0 = (t0 + t1 + K[4 * rnd + 8]) & 0xFFFFFFFF
            f1 = (t0 + 2 * t1 + K[4 * rnd + 9]) & 0xFFFFFFFF
            r2 = _ror32(r2 ^ f0, 1)
            r3 = _rol32(r3, 1) ^ f1

            t0 = self._g(r2)
            t1 = self._g(_rol32(r3, 8))
            f0 = (t0 + t1 + K[4 * rnd + 10]) & 0xFFFFFFFF
            f1 = (t0 + 2 * t1 + K[4 * rnd + 11]) & 0xFFFFFFFF
            r0 = _ror32(r0 ^ f0, 1)
            r1 = _rol32(r1, 1) ^ f1

        return struct.pack(
            "<4I",
            r2 ^ K[4],
            r3 ^ K[5],
            r0 ^ K[6],
            r1 ^ K[7],
        )


def _dbl128(block: bytes) -> bytes:
    val = int.from_bytes(block, "big")
    carry = (val >> 127) & 1
    val = ((val << 1) & ((1 << 128) - 1)) ^ (0x87 if carry else 0)
    return val.to_bytes(16, "big")


def _omac_t(tf: Twofish128, t_val: int, msg: bytes) -> bytes:
    L = tf.encrypt_block(b"\x00" * 16)
    B = _dbl128(L)
    P = _dbl128(B)

    full_msg = (b"\x00" * 15 + bytes([t_val])) + msg
    n_blocks = (len(full_msg) + 15) // 16
    cbc = bytearray(16)

    for b_idx in range(n_blocks - 1):
        chunk = full_msg[b_idx * 16 : (b_idx + 1) * 16]
        for j in range(16):
            cbc[j] ^= chunk[j]
        cbc = bytearray(tf.encrypt_block(bytes(cbc)))

    last = full_msg[(n_blocks - 1) * 16 :]
    if len(last) == 16:
        pad = bytearray(last)
        for j in range(16):
            pad[j] ^= B[j]
    else:
        pad = bytearray(last + b"\x80" + b"\x00" * (15 - len(last)))
        for j in range(16):
            pad[j] ^= P[j]

    for j in range(16):
        cbc[j] ^= pad[j]
    return tf.encrypt_block(bytes(cbc))


def decrypt_pkt_bytes_to_xml(raw_bytes: bytes) -> str:
    """
    Decrypts a Cisco Packet Tracer 7.3+ / 8.x .pkt or .pka file into its XML string.
    """
    n = len(raw_bytes)
    # Stage 1: Reverse & XOR deobfuscation
    s1 = bytearray(n)
    for i in range(n):
        s1[i] = raw_bytes[n - 1 - i] ^ ((n - i * n) & 0xFF)

    # Stage 2: Twofish-128 EAX (CTR with initial counter = OMAC_0(IV))
    tf = Twofish128(bytes([137] * 16))
    iv = bytes([16] * 16)
    ctr_int = int.from_bytes(_omac_t(tf, 0, iv), "big")

    ciphertext = s1[:-16]  # Strip 16-byte EAX tag
    c_len = len(ciphertext)
    plaintext = bytearray(c_len)

    for off in range(0, c_len, 16):
        ks = tf.encrypt_block((ctr_int & ((1 << 128) - 1)).to_bytes(16, "big"))
        ctr_int += 1
        end = min(off + 16, c_len)
        for j in range(end - off):
            plaintext[off + j] = ciphertext[off + j] ^ ks[j]

    # Stage 3: Second XOR deobfuscation
    s3 = bytearray(c_len)
    for i in range(c_len):
        s3[i] = plaintext[i] ^ ((c_len - i) & 0xFF)

    # Stage 4: zlib decompression (skip 4-byte uncompressed size prefix)
    xml_bytes = zlib.decompress(bytes(s3[4:]))
    return xml_bytes.decode("utf-8", errors="replace")


def _config_has_substance(lines: List[str]) -> bool:
    for line in lines:
        s = line.strip()
        if s.startswith("ip address ") or s.startswith("ip route ") or s.startswith("router "):
            return True
        if s.startswith("hostname ") and s not in ("hostname Router", "hostname Switch", "hostname Multilayer Switch"):
            return True
        if s.startswith("vlan ") and s != "vlan 1":
            return True
    return False


def _clean_cfg_lines(lines: List[str]) -> List[str]:
    return [line.strip() for line in lines if line.strip() and not line.strip().startswith("!")]


def _extract_device_configs(eng: ET.Element) -> Tuple[str, bool, str]:
    """
    Returns (effective_config_text, startup_config_differs, raw_running_config).
    Falls back to STARTUPCONFIG when RUNNINGCONFIG has no real config while STARTUPCONFIG does.
    """
    rc_el = eng.find("RUNNINGCONFIG")
    sc_el = eng.find("STARTUPCONFIG")
    rc_lines = [line_el.text or "" for line_el in rc_el.findall("LINE")] if rc_el is not None else []
    sc_lines = [line_el.text or "" for line_el in sc_el.findall("LINE")] if sc_el is not None else []

    rc_text = "\n".join(rc_lines)
    sc_text = "\n".join(sc_lines)
    effective_text = rc_text
    if (not rc_lines or (not _config_has_substance(rc_lines) and _config_has_substance(sc_lines))) and sc_lines:
        effective_text = sc_text

    rc_clean = _clean_cfg_lines(rc_lines)
    sc_clean = _clean_cfg_lines(sc_lines)
    startup_differs = bool(rc_clean) and (rc_clean != sc_clean)
    return effective_text, startup_differs, rc_text


def extract_configs_from_pkt_bytes(raw_bytes: bytes) -> List[Tuple[str, str]]:
    """
    Extracts (device_name, running_config_text) for every router and switch inside a .pkt file!
    """
    xml_str = decrypt_pkt_bytes_to_xml(raw_bytes)
    root = ET.fromstring(xml_str)
    extracted: List[Tuple[str, str]] = []

    for dev_el in root.iter("DEVICE"):
        eng = dev_el.find("ENGINE")
        if eng is None:
            continue
        name_el = eng.find("NAME")
        if name_el is None:
            continue
        dev_name = (name_el.text or "").strip()
        effective_text, _, _ = _extract_device_configs(eng)
        if effective_text.strip() and dev_name:
            extracted.append((f"{dev_name}_pkt.txt", effective_text))

    return extracted


def _map_pt_device_type(pt_type: str) -> Optional[str]:
    low = pt_type.strip().lower()
    if low == "router":
        return "router"
    if "multilayer" in low:
        return "switch-l3"
    if "switch" in low:
        return "switch"
    if low in ("pc", "laptop", "pc-pt", "laptop-pt"):
        return "pc"
    if "server" in low:
        return "server"
    if "cloud" in low or "hub" in low or "wireless" in low:
        return "cloud"
    return None


def extract_full_pkt_topology(raw_bytes: bytes) -> Dict[str, Any]:
    """
    Extracts full Packet Tracer topology, device positions (normalized to 1140x580),
    running configs, startup-config diff status, PC DHCP flags, and physical links.
    """
    xml_str = decrypt_pkt_bytes_to_xml(raw_bytes)
    root = ET.fromstring(xml_str)

    raw_devices: List[Dict[str, Any]] = []
    ref_to_name: Dict[str, str] = {}

    for dev_el in root.iter("DEVICE"):
        eng = dev_el.find("ENGINE")
        if eng is None:
            continue
        name = (eng.findtext("NAME") or "").strip()
        pt_type = (eng.findtext("TYPE") or "").strip()
        save_ref_id = (eng.findtext("SAVE_REF_ID") or "").strip()
        mapped_type = _map_pt_device_type(pt_type)
        if not name or mapped_type is None:
            continue

        if save_ref_id:
            ref_to_name[save_ref_id] = name

        x_text = dev_el.findtext("WORKSPACE/LOGICAL/X")
        y_text = dev_el.findtext("WORKSPACE/LOGICAL/Y")
        try:
            raw_x: Optional[float] = float(x_text) if x_text is not None else None
            raw_y: Optional[float] = float(y_text) if y_text is not None else None
        except ValueError:
            raw_x, raw_y = None, None

        effective_text, startup_differs, _ = _extract_device_configs(eng)

        dhcp_vals = [
            (el.text or "").strip().lower()
            for el in eng.findall(".//PORT_DHCP_ENABLE")
            if el.text is not None
        ]
        port_dhcp_enabled: Optional[bool] = None
        if dhcp_vals:
            port_dhcp_enabled = any(v == "true" for v in dhcp_vals)

        low_name = name.lower()
        is_external_hint = (
            mapped_type in ("server", "cloud")
            or "isp" in low_name
            or low_name.endswith("rc")
            or "switchrc" in low_name
            or "external" in low_name
            or "internet" in low_name
            or "172.16." in effective_text
        )

        raw_devices.append({
            "name": name,
            "device_type": mapped_type,
            "pt_type": pt_type,
            "save_ref_id": save_ref_id,
            "raw_x": raw_x,
            "raw_y": raw_y,
            "running_config": effective_text,
            "startup_config_differs": startup_differs,
            "port_dhcp_enabled": port_dhcp_enabled,
            "is_external_hint": is_external_hint,
        })

    # Normalize coordinates onto 1140x580 canvas with comfortable margins
    xs = [d["raw_x"] for d in raw_devices if d["raw_x"] is not None]
    ys = [d["raw_y"] for d in raw_devices if d["raw_y"] is not None]
    min_x, max_x = (min(xs), max(xs)) if xs else (0.0, 1000.0)
    min_y, max_y = (min(ys), max(ys)) if ys else (0.0, 500.0)
    span_x = max(max_x - min_x, 1.0)
    span_y = max(max_y - min_y, 1.0)

    devices: List[Dict[str, Any]] = []
    for idx, d in enumerate(raw_devices):
        if d["raw_x"] is not None and d["raw_y"] is not None:
            nx = round(90.0 + ((d["raw_x"] - min_x) / span_x) * 960.0, 1)
            ny = round(70.0 + ((d["raw_y"] - min_y) / span_y) * 430.0, 1)
        else:
            nx = float(140 + (idx % 5) * 200)
            ny = float(120 + (idx // 5) * 160)
        devices.append({
            "name": d["name"],
            "device_type": d["device_type"],
            "pt_type": d["pt_type"],
            "x": nx,
            "y": ny,
            "running_config": d["running_config"],
            "startup_config_differs": d["startup_config_differs"],
            "port_dhcp_enabled": d["port_dhcp_enabled"],
            "is_external_hint": d["is_external_hint"],
        })

    links: List[Dict[str, str]] = []
    seen_links = set()
    for link_el in root.iter("LINK"):
        cable = link_el.find("CABLE")
        if cable is None:
            continue
        from_ref = (cable.findtext("FROM") or "").strip()
        to_ref = (cable.findtext("TO") or "").strip()
        ports = [(p.text or "").strip() for p in cable.findall("PORT")]
        cable_type = (cable.findtext("TYPE") or "eStraightThrough").strip()
        src_name = ref_to_name.get(from_ref)
        dst_name = ref_to_name.get(to_ref)
        if not src_name or not dst_name:
            continue
        src_port = ports[0] if len(ports) >= 1 else ""
        dst_port = ports[1] if len(ports) >= 2 else ""
        sig = tuple(sorted([(src_name, src_port), (dst_name, dst_port)]))
        if sig in seen_links:
            continue
        seen_links.add(sig)
        links.append({
            "source": src_name,
            "source_port": src_port,
            "target": dst_name,
            "target_port": dst_port,
            "cable_type": cable_type,
        })

    return {
        "devices": devices,
        "links": links,
    }
