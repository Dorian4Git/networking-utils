#!/usr/bin/env python3
"""
heg_norms.py - Référentiel et Utilitaires Réseau HEG Genève (Module 63-13)
Haute École de Gestion de Genève - Informatique de gestion

Fournit une API Python complète et une CLI pour interroger :
  - Les sous-réseaux et plages IP de chaque salle (FR31, FR27, FR21, FR13)
  - Les règles d'attribution par masque (/22 à /30) selon les normes HEG
  - Les services d'infrastructure (DNS, NTP, DHCP, WINS, EIGRP)
  - La génération automatique de configurations Cisco IOS conformes aux normes HEG
"""

import os
import sys
import json
import argparse
import ipaddress
from typing import Dict, Any, List, Optional, Tuple, Union

DEFAULT_JSON_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "heg_network_norms.json")

class HegNorms:
    """Accès programmatique aux normes de réseau HEG Genève."""
    _data = None

    @classmethod
    def load_data(cls, json_path: str = DEFAULT_JSON_PATH) -> Dict[str, Any]:
        """Charge la base de données JSON des normes HEG."""
        if cls._data is None:
            if not os.path.exists(json_path):
                raise FileNotFoundError(f"Fichier de normes introuvable : {json_path}")
            with open(json_path, "r", encoding="utf-8") as f:
                cls._data = json.load(f)
        return cls._data

    @classmethod
    def get_infrastructure_services(cls) -> Dict[str, Any]:
        """Retourne les serveurs DNS, NTP, DHCP, WINS et les numéros AS EIGRP."""
        data = cls.load_data()
        return data.get("infrastructure_services", {})

    @classmethod
    def get_enterprise_norms(cls) -> Dict[str, Any]:
        """Retourne l'ensemble des règles de configuration entreprise HEG."""
        data = cls.load_data()
        return data.get("enterprise_norms", {})

    @classmethod
    def list_rooms(cls) -> List[str]:
        """Retourne la liste des codes de salles disponibles."""
        data = cls.load_data()
        return list(data.get("rooms", {}).keys())

    @classmethod
    def get_room(cls, room_code: str) -> Optional[Dict[str, Any]]:
        """Retourne toutes les métadonnées et tables d'une salle spécifique (ex: 'FR31')."""
        data = cls.load_data()
        rooms = data.get("rooms", {})
        return rooms.get(room_code.upper())

    @classmethod
    def get_table(cls, table_name: str) -> Optional[List[Dict[str, Any]]]:
        """Retourne la liste des sous-réseaux d'une table donnée (ex: 'FR31-1', 'FR27-2')."""
        data = cls.load_data()
        rooms = data.get("rooms", {})
        target = table_name.upper()
        for r_code, r_info in rooms.items():
            tables = r_info.get("tables", {})
            for t_name, subnets in tables.items():
                if t_name.upper() == target:
                    return subnets
        return None

    @classmethod
    def get_subnet(cls, subnet_id: str) -> Optional[Dict[str, Any]]:
        """
        Recherche un sous-réseau par son identifiant unique (ex: 'A01', 'B12', 'A00', 'A99').
        Retourne les détails complets enrichis de la salle et de la table.
        """
        data = cls.load_data()
        target_id = subnet_id.upper().strip()
        rooms = data.get("rooms", {})

        for r_code, r_info in rooms.items():
            # Vérifier A00 (réseau fixe)
            fixed = r_info.get("fixed_network_A00")
            if fixed and fixed.get("id") == target_id:
                return {
                    "id": target_id,
                    "room": r_code,
                    "table": "Réseau Fixe (Backbone)",
                    "type": "fixed_network",
                    "network": fixed["network"],
                    "prefix": fixed["cidr"],
                    "mask": fixed["mask"],
                    "router_gateway": fixed["router_gateway"],
                    "station_range": fixed.get("station_range"),
                    "dhcp": fixed.get("dhcp", True),
                    "authorized_router_ip_range": r_info.get("authorized_router_ip_range_on_fixed_net"),
                    "eigrp_as": r_info.get("eigrp_as_fixed", 65100)
                }

            # Vérifier A99 (réseau isolé)
            isolated = r_info.get("isolated_network_A99")
            if isolated and isolated.get("id") == target_id:
                return {
                    "id": target_id,
                    "room": r_code,
                    "table": "Réseau Isolé (Labo)",
                    "type": "isolated_network",
                    "network": isolated["network"],
                    "prefix": isolated["cidr"],
                    "mask": isolated["mask"],
                    "router_gateway": isolated["router_gateway"],
                    "station_range": isolated.get("station_range"),
                    "dhcp": isolated.get("dhcp", True),
                    "allowed_outbound_routes": isolated.get("allowed_outbound_routes"),
                    "eigrp_as": r_info.get("eigrp_as_isolated", 65200)
                }

            # Parcourir les tables A01-A18, B01-B18, etc.
            tables = r_info.get("tables", {})
            for t_name, subnets in tables.items():
                for sub in subnets:
                    if sub.get("id") == target_id:
                        res = dict(sub)
                        res["room"] = r_code
                        res["table"] = t_name
                        res["type"] = "station_table_network"
                        return res
        return None

    @classmethod
    def allocate_ips(cls, network_input: str, prefix: Optional[Union[str, int]] = None) -> Dict[str, Any]:
        """
        Découpe et alloue les adresses IP d'un sous-réseau selon la norme HEG stricte (/22 à /30).
        Accepte '10.136.8.0/26' ou '10.136.8.0', prefix=26.
        """
        data = cls.load_data()
        plan = data.get("allocation_plan_by_mask", {})

        if prefix is not None:
            if isinstance(prefix, int):
                p_str = f"/{prefix}"
            else:
                p_str = prefix if prefix.startswith("/") else f"/{prefix}"
            net_str = f"{network_input.split('/')[0]}{p_str}"
        else:
            net_str = network_input

        try:
            ip_net = ipaddress.IPv4Network(net_str, strict=False)
        except Exception as e:
            raise ValueError(f"Adresse réseau invalide '{net_str}': {e}")

        prefix_key = f"/{ip_net.prefixlen}"
        mask_rule = plan.get(prefix_key)
        if not mask_rule:
            raise ValueError(f"Le masque {prefix_key} n'a pas de règle d'attribution définie dans la norme HEG (/22 à /30).")

        categories_def = mask_rule.get("categories", {})
        allocations = {}

        for cat_name, cat_info in categories_def.items():
            count = cat_info.get("count", 0)
            start_off = cat_info.get("offset_start")
            end_off = cat_info.get("offset_end")

            if count == 0 or start_off is None:
                allocations[cat_name] = {
                    "count": 0,
                    "description": cat_info.get("desc", "N/A"),
                    "ips": [],
                    "range_str": "Aucune"
                }
            elif count == 1 or start_off == end_off:
                single_ip = str(ip_net[start_off])
                allocations[cat_name] = {
                    "count": 1,
                    "description": cat_info.get("desc", single_ip),
                    "ips": [single_ip],
                    "range_str": single_ip
                }
            else:
                start_ip = str(ip_net[start_off])
                end_ip = str(ip_net[end_off])
                ips_list = [str(ip_net[i]) for i in range(start_off, end_off + 1)] if count <= 256 else [start_ip, "...", end_ip]
                allocations[cat_name] = {
                    "count": count,
                    "description": cat_info.get("desc"),
                    "range_start": start_ip,
                    "range_end": end_ip,
                    "range_str": f"{start_ip} - {end_ip}",
                    "ips": ips_list
                }

        return {
            "network": str(ip_net.network_address),
            "prefix": prefix_key,
            "prefixlen": ip_net.prefixlen,
            "netmask": str(ip_net.netmask),
            "wildcard": str(ip_net.hostmask),
            "broadcast": str(ip_net.broadcast_address),
            "total_addresses": ip_net.num_addresses,
            "default_router_ip": str(ip_net[1]) if ip_net.num_addresses > 2 else None,
            "categories": allocations
        }

    @classmethod
    def generate_cisco_router_config(
        cls,
        hostname: str,
        interfaces: List[Dict[str, Any]],
        dce_cantonal_intf: Optional[str] = None,
        cantonal_clock_rate: int = 64000,
        enable_secret: str = "cisco",
        line_password: str = "cisco",
        eigrp_as: Optional[int] = None,
        eigrp_networks: Optional[List[str]] = None
    ) -> str:
        """
        Génère une configuration Cisco IOS de base pour un routeur, 100% conforme aux normes HEG.
        """
        infra = cls.get_infrastructure_services()
        dns1 = infra.get("dns", {}).get("principal", "10.136.232.240")
        dns2 = infra.get("dns", {}).get("auxiliaire", "10.136.232.250")
        ntp_ip = infra.get("ntp", {}).get("reseau_fixe", "10.136.0.21")

        lines = [
            f"! === CONFIGURATION ROUTEUR HEG GENEVE : {hostname} ===",
            "! Respect strict des normes d'entreprise Module 63-13",
            "enable",
            "configure terminal",
            f"hostname {hostname}",
            "no ip domain-lookup",
            "service password-encryption",
            f"enable secret {enable_secret}",
            f"ip name-server {dns1} {dns2}",
            f"ntp server {ntp_ip}",
            "!"
        ]

        # Interfaces
        for intf in interfaces:
            name = intf.get("name")
            ip = intf.get("ip")
            mask = intf.get("mask")
            desc = intf.get("description", f"Connexion {name}")

            lines.append(f"interface {name}")
            lines.append(f" description {desc}")
            if ip and mask:
                lines.append(f" ip address {ip} {mask}")
            
            # Règle DCE Réseau Cantonal
            if dce_cantonal_intf and name.lower() == dce_cantonal_intf.lower():
                lines.append(f" clock rate {cantonal_clock_rate}")
                lines.append(" ! Norme HEG: Interface DCE orientee cote Reseau Cantonal")
            
            lines.append(" no shutdown")
            lines.append("!")

        # EIGRP si spécifié
        if eigrp_as:
            lines.append(f"router eigrp {eigrp_as}")
            lines.append(" no auto-summary")
            if eigrp_networks:
                for net_item in eigrp_networks:
                    lines.append(f" network {net_item}")
            lines.append("!")

        # Lignes console, aux et VTY
        lines.extend([
            "line con 0",
            f" password {line_password}",
            " login",
            " logging synchronous",
            "line aux 0",
            f" password {line_password}",
            " login",
            "line vty 0 4",
            f" password {line_password}",
            " login",
            " transport input all",
            "!",
            "end",
            "write memory",
            f"! === FIN DE CONFIGURATION {hostname} ==="
        ])

        return "\n".join(lines)

    @classmethod
    def generate_cisco_switch_config(
        cls,
        hostname: str,
        vlan1_ip: str,
        vlan1_mask: str,
        default_gateway: str,
        enable_secret: str = "cisco",
        line_password: str = "cisco"
    ) -> str:
        """
        Génère une configuration Cisco IOS de base pour un switch, 100% conforme aux normes HEG.
        """
        infra = cls.get_infrastructure_services()
        dns1 = infra.get("dns", {}).get("principal", "10.136.232.240")
        dns2 = infra.get("dns", {}).get("auxiliaire", "10.136.232.250")

        lines = [
            f"! === CONFIGURATION SWITCH HEG GENEVE : {hostname} ===",
            "! Respect strict des normes d'entreprise Module 63-13",
            "enable",
            "configure terminal",
            f"hostname {hostname}",
            "no ip domain-lookup",
            "service password-encryption",
            f"enable secret {enable_secret}",
            f"ip name-server {dns1} {dns2}",
            "!",
            "! Norme HEG: Adresse IP d'administration sur le VLAN 1",
            "interface vlan 1",
            f" description Administration Switch {hostname}",
            f" ip address {vlan1_ip} {vlan1_mask}",
            " no shutdown",
            "!",
            "! Norme HEG: Passerelle par defaut obligatoire",
            f"ip default-gateway {default_gateway}",
            "!",
            "line con 0",
            f" password {line_password}",
            " login",
            " logging synchronous",
            "line vty 0 15",
            f" password {line_password}",
            " login",
            " transport input all",
            "!",
            "end",
            "write memory",
            f"! === FIN DE CONFIGURATION {hostname} ==="
        ]

        return "\n".join(lines)


# ==============================================================================
# CLI INTERFACE
# ==============================================================================

def main():
    parser = argparse.ArgumentParser(
        description="Référentiel et outil de calcul réseau HEG Genève (Module 63-13)",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""Exemples d'utilisation :
  python heg_norms.py list-rooms
  python heg_norms.py room FR31
  python heg_norms.py subnet A01
  python heg_norms.py subnet A00
  python heg_norms.py alloc 10.136.8.0/26
  python heg_norms.py alloc 10.136.10.0/25
  python heg_norms.py infra
  python heg_norms.py gen-router R1 --intf Fa0/0:10.136.8.1:255.255.255.192 --dce-cantonal Se0/0/0:10.136.0.31:255.255.252.0
  python heg_norms.py gen-switch SW1 --vlan1 10.136.8.4 --mask 255.255.255.192 --gw 10.136.8.1
"""
    )

    subparsers = parser.add_subparsers(dest="command", help="Commande à exécuter")

    subparsers.add_parser("list-rooms", help="Lister toutes les salles réseau de l'aide-mémoire")

    p_room = subparsers.add_parser("room", help="Afficher les détails et sous-réseaux d'une salle (FR31, FR27, FR21, FR13)")
    p_room.add_argument("code", help="Code de la salle (ex: FR31, FR27)")

    p_sub = subparsers.add_parser("subnet", help="Rechercher un sous-réseau par son ID (A01-A18, B01-B18, A00, A99, etc.)")
    p_sub.add_argument("id", help="Identifiant du sous-réseau (ex: A01, B09, C12, A00, A99)")

    p_alloc = subparsers.add_parser("alloc", help="Calculer la répartition d'adresses par catégorie selon la norme HEG")
    p_alloc.add_argument("network", help="Adresse réseau avec préfixe CIDR (ex: 10.136.8.0/26 ou 192.168.1.0/24)")

    subparsers.add_parser("infra", help="Afficher les services d'infrastructure HEG (DNS, NTP, DHCP, WINS, EIGRP)")
    subparsers.add_parser("norms", help="Afficher les règles d'entreprise HEG (mots de passe, DCE, VLAN 1, etc.)")

    p_r = subparsers.add_parser("gen-router", help="Générer une configuration Cisco IOS de routeur conforme aux normes HEG")
    p_r.add_argument("hostname", help="Nom d'hôte du routeur (ex: R1, R-FR31-1)")
    p_r.add_argument("--intf", action="append", help="Interface au format Nom:IP:Masque (ex: Fa0/0:10.136.8.1:255.255.255.192)")
    p_r.add_argument("--dce-cantonal", help="Interface DCE orientée Réseau cantonal (ex: Se0/0/0:10.136.0.31:255.255.252.0)")
    p_r.add_argument("--eigrp-as", type=int, default=None, help="Numéro d'AS EIGRP (ex: 65100)")
    p_r.add_argument("--eigrp-net", action="append", default=[], help="Réseau EIGRP à annoncer (ex: 10.136.8.0)")

    p_s = subparsers.add_parser("gen-switch", help="Générer une configuration Cisco IOS de switch conforme aux normes HEG")
    p_s.add_argument("hostname", help="Nom d'hôte du switch (ex: SW1, SW-A01)")
    p_s.add_argument("--vlan1", required=True, help="Adresse IP de gestion sur VLAN 1 (ex: 10.136.8.4)")
    p_s.add_argument("--mask", required=True, help="Masque de sous-réseau (ex: 255.255.255.192)")
    p_s.add_argument("--gw", required=True, help="Passerelle par défaut (ex: 10.136.8.1)")

    args = parser.parse_args()

    if not args.command:
        parser.print_help()
        sys.exit(0)

    try:
        if args.command == "list-rooms":
            rooms = HegNorms.list_rooms()
            print("Salles de labo réseau disponibles dans l'aide-mémoire HEG :")
            for r in rooms:
                info = HegNorms.get_room(r)
                print(f"  • {r} : {info.get('name')} (Routeurs sur backbone : {info.get('authorized_router_ip_range_on_fixed_net')})")

        elif args.command == "room":
            info = HegNorms.get_room(args.code)
            if not info:
                print(f"Erreur : Salle '{args.code}' non trouvée.")
                sys.exit(1)
            print("=" * 80)
            print(f"SALLE : {info.get('name')} ({args.code.upper()})")
            print(f"Plage routeurs autorisés sur réseau fixe A00 : {info.get('authorized_router_ip_range_on_fixed_net')}")
            print(f"AS EIGRP Réseau Fixe : {info.get('eigrp_as_fixed')} | AS EIGRP Réseau Isolé : {info.get('eigrp_as_isolated')}")
            print("-" * 80)
            print("TABLES ET SOUS-RÉSEAUX ATTRIBUÉS :")
            tables = info.get("tables", {})
            for t_name, subnets in tables.items():
                print(f"\n--- {t_name} ---")
                print(f"{'ID':<5} {'Réseau':<18} {'Taille':<6} {'Passerelle (Routeur)':<22} {'Plage Stations':<25} {'DHCP'}")
                for s in subnets:
                    st_range = f"{s['station_range'][0]} - {s['station_range'][1]}" if s.get('station_range') else "---"
                    dhcp_txt = "oui" if s.get("dhcp") else "non"
                    print(f"{s['id']:<5} {s['network']:<18} {s['prefix']:<6} {s['router']:<22} {st_range:<25} {dhcp_txt}")

        elif args.command == "subnet":
            res = HegNorms.get_subnet(args.id)
            if not res:
                print(f"Erreur : Sous-réseau avec l'ID '{args.id}' introuvable.")
                sys.exit(1)
            print("=" * 60)
            print(f"DÉTAILS DU SOUS-RÉSEAU : {res.get('id')}")
            print("=" * 60)
            print(f"Salle           : {res.get('room')}")
            print(f"Table / Section : {res.get('table')}")
            print(f"Adresse Réseau  : {res.get('network')}{res.get('prefix')}")
            print(f"Masque          : {res.get('mask')}")
            gw = res.get('router') or res.get('router_gateway')
            print(f"Passerelle Rtr  : {gw}")
            st = res.get('station_range')
            if st:
                print(f"Plage Stations  : {st[0]} à {st[1]}")
            else:
                print("Plage Stations  : Non assignée (DHCP désactivé)")
            print(f"DHCP activé     : {'Oui' if res.get('dhcp') else 'Non'}")
            if "authorized_router_ip_range" in res:
                print(f"Routeurs auth.  : {res['authorized_router_ip_range']}")

        elif args.command == "alloc":
            alloc = HegNorms.allocate_ips(args.network)
            print("=" * 75)
            print(f"PLAN D'ADRESSAGE NORME HEG POUR : {alloc['network']}{alloc['prefix']}")
            print(f"Masque décimal  : {alloc['netmask']} (Wildcard: {alloc['wildcard']})")
            print(f"Adresse Diffusion: {alloc['broadcast']} | Adresses totales : {alloc['total_addresses']}")
            print(f"Passerelle Rtr  : {alloc['default_router_ip']}")
            print("=" * 75)
            print(f"{'Catégorie':<25} {'Nb':<5} {'Plage / Adresse IP Attribuée':<35} {'Règle Offset'}")
            print("-" * 75)
            for cat, details in alloc["categories"].items():
                cat_clean = cat.replace("_", " ").capitalize()
                desc = details.get("description", "")
                r_str = details.get("range_str", "")
                cnt = details.get("count", 0)
                print(f"{cat_clean:<25} {cnt:<5} {r_str:<35} {desc}")

        elif args.command == "infra":
            infra = HegNorms.get_infrastructure_services()
            print("=" * 60)
            print("SERVICES D'INFRASTRUCTURE HEG (Module 63-13)")
            print("=" * 60)
            dns = infra.get("dns", {})
            print(f"Serveur DNS Principal : {dns.get('principal')}")
            print(f"Serveur DNS Auxiliaire: {dns.get('auxiliaire')}")
            ntp = infra.get("ntp", {})
            print(f"Serveur NTP Réseau Fixe : {ntp.get('reseau_fixe')}")
            print(f"Serveur NTP Réseau Isolé: {ntp.get('reseau_isole')}")
            dhcp = infra.get("dhcp", {})
            print(f"Serveur DHCP Réseau Fixe : {dhcp.get('serveur_fixe')}")
            print(f"Serveur DHCP Réseau Isolé: {dhcp.get('serveur_isole')} ({dhcp.get('plages_isolees')})")
            print(f"Serveurs WINS            : {', '.join(infra.get('wins', []))}")
            rt = infra.get("routing", {})
            print(f"AS EIGRP Réseau Fixe     : {rt.get('eigrp_as_fixe')}")
            print(f"AS EIGRP Réseau Isolé    : {rt.get('eigrp_as_isole')}")
            print(f"Sorties autorisées Isolé : {', '.join(rt.get('sorties_autorisees_isole', []))}")

        elif args.command == "norms":
            norms = HegNorms.get_enterprise_norms()
            print("=" * 70)
            print("NORMES D'ENTREPRISE OFFICIELLES HEG GENÈVE (Page 14)")
            print("=" * 70)
            print("\n[ROUTEURS ET SWITCHS]")
            for rule in norms.get("switch_and_router", []):
                print(f"  • {rule}")
            print("\n[ROUTEURS]")
            for rule in norms.get("router", []):
                print(f"  • {rule}")
            print("\n[SWITCHS]")
            for rule in norms.get("switch", []):
                print(f"  • {rule}")

        elif args.command == "gen-router":
            interfaces = []
            if args.intf:
                for item in args.intf:
                    parts = item.split(":")
                    if len(parts) >= 3:
                        interfaces.append({"name": parts[0], "ip": parts[1], "mask": parts[2]})
                    elif len(parts) == 2:
                        interfaces.append({"name": parts[0], "ip": parts[1], "mask": "255.255.255.0"})
            
            dce_name = None
            if args.dce_cantonal:
                parts = args.dce_cantonal.split(":")
                dce_name = parts[0]
                if len(parts) >= 3:
                    interfaces.append({"name": parts[0], "ip": parts[1], "mask": parts[2], "description": "Connexion Reseau Cantonal (DCE)"})
                elif len(parts) == 2:
                    interfaces.append({"name": parts[0], "ip": parts[1], "mask": "255.255.252.0", "description": "Connexion Reseau Cantonal (DCE)"})

            cfg = HegNorms.generate_cisco_router_config(
                hostname=args.hostname,
                interfaces=interfaces,
                dce_cantonal_intf=dce_name,
                eigrp_as=args.eigrp_as,
                eigrp_networks=args.eigrp_net
            )
            print(cfg)

        elif args.command == "gen-switch":
            cfg = HegNorms.generate_cisco_switch_config(
                hostname=args.hostname,
                vlan1_ip=args.vlan1,
                vlan1_mask=args.mask,
                default_gateway=args.gw
            )
            print(cfg)

    except Exception as err:
        print(f"Erreur d'exécution : {err}", file=sys.stderr)
        sys.exit(1)

if __name__ == "__main__":
    main()
