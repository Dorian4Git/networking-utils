"""
Three realistic student submissions for CC1 Module 64-21:
  1. Alice Martin : 100% compliant reference solution (100/100 -> Grade 6.0)
  2. Lucas Rochat : Uses custom student-chosen subnets (10.50.x.y/26 & /30) + classic traps
                    (missing Option 82 fix on SW2/SW3, SW1 IP in router range, missing passive-interface on R3)
  3. Marc Dubois  : Multiple errors (missing redistribute static on R-EDGE, /24 mask mismatch on WAN 2,
                    R4 LAN shutdown, plain text RIP auth on R4, missing SW3)
"""

from typing import Dict, Any


SAMPLE_SUBMISSIONS: Dict[str, Dict[str, Any]] = {
    "student_alice_perfect": {
        "student_id": "HEG-2026-001",
        "student_name": "Alice Martin (Exemplaire)",
        "exam_id": "64-21_cc1",
        "description": "Soumission complète 100% conforme au corrigé officiel (100 pts / Note 6.0).",
        "files": [
            (
                "alice_cc1_complete.log",
                """! === R-EDGE ===
hostname R-EDGE
no ip domain-lookup
service password-encryption
enable secret class
!
interface GigabitEthernet0/0
 description Uplink vers SwitchRC (Reseau Cantonal - EIGRP 65200)
 ip address 172.16.0.2 255.255.255.0
 no shutdown
!
interface GigabitEthernet0/1
 description Transit statique vers R1 (HQ)
 ip address 192.168.100.1 255.255.255.252
 no shutdown
!
router eigrp 65200
 network 172.16.0.0 0.0.0.255
 redistribute static
 no auto-summary
!
ip route 10.10.0.0 255.255.0.0 192.168.100.2
!
line con 0
 password cisco
 login
line vty 0 4
 password cisco
 login
end
write memory

! === R1 ===
hostname R1
no ip domain-lookup
service password-encryption
enable secret class
!
ip dhcp excluded-address 10.10.30.1 10.10.30.27
!
ip dhcp pool POOL-PROD
 network 10.10.30.0 255.255.255.192
 default-router 10.10.30.1
 dns-server 188.76.65.12
 domain-name prod.heg-ge.ch
!
key chain RIP-SEC
 key 1
  key-string HEG2026-RipSec!
!
interface GigabitEthernet0/0
 description Transit statique vers R-EDGE
 ip address 192.168.100.2 255.255.255.252
 no shutdown
!
interface GigabitEthernet0/1
 description WAN 1 vers R2
 ip address 10.10.12.1 255.255.255.252
 ip rip authentication mode md5
 ip rip authentication key-chain RIP-SEC
 no shutdown
!
interface GigabitEthernet0/2
 description LAN 1A (Admin & Serveur DHCP Central)
 ip address 10.10.10.1 255.255.255.192
 no shutdown
!
router rip
 version 2
 network 10.0.0.0
 passive-interface GigabitEthernet0/2
 default-information originate
 no auto-summary
!
ip route 0.0.0.0 0.0.0.0 192.168.100.1
!
line con 0
 password cisco
 login
line vty 0 4
 password cisco
 login
end
write memory

! === R2 ===
hostname R2
no ip domain-lookup
service password-encryption
enable secret class
!
key chain RIP-SEC
 key 1
  key-string HEG2026-RipSec!
!
interface GigabitEthernet0/0
 description WAN 1 vers R1
 ip address 10.10.12.2 255.255.255.252
 ip rip authentication mode md5
 ip rip authentication key-chain RIP-SEC
 no shutdown
!
interface GigabitEthernet0/1
 description WAN 2 vers R3
 ip address 10.10.23.1 255.255.255.252
 ip rip authentication mode md5
 ip rip authentication key-chain RIP-SEC
 no shutdown
!
interface GigabitEthernet0/2
 description WAN 3 vers R4 (Filiale)
 ip address 10.10.24.1 255.255.255.252
 ip rip authentication mode md5
 ip rip authentication key-chain RIP-SEC
 no shutdown
!
router rip
 version 2
 network 10.0.0.0
 no auto-summary
!
end
write memory

! === R3 ===
hostname R3
no ip domain-lookup
service password-encryption
enable secret class
!
key chain RIP-SEC
 key 1
  key-string HEG2026-RipSec!
!
interface GigabitEthernet0/0
 description WAN 2 vers R2
 ip address 10.10.23.2 255.255.255.252
 ip rip authentication mode md5
 ip rip authentication key-chain RIP-SEC
 no shutdown
!
interface GigabitEthernet0/1
 description LAN 1B (Production - Relais DHCP)
 ip address 10.10.30.1 255.255.255.192
 ip helper-address 10.10.12.1
 no shutdown
!
router rip
 version 2
 network 10.0.0.0
 passive-interface GigabitEthernet0/1
 no auto-summary
!
end
write memory

! === R4 ===
hostname R4
no ip domain-lookup
service password-encryption
enable secret class
!
key chain RIP-SEC
 key 1
  key-string HEG2026-RipSec!
!
interface GigabitEthernet0/0
 description WAN 3 vers R2
 ip address 10.10.24.2 255.255.255.252
 ip rip authentication mode md5
 ip rip authentication key-chain RIP-SEC
 no shutdown
!
interface GigabitEthernet0/1
 description LAN 2 (Agence)
 ip address 10.10.40.1 255.255.255.192
 no shutdown
!
ip dhcp excluded-address 10.10.40.1 10.10.40.27
ip dhcp pool POOL-AGENCE
 network 10.10.40.0 255.255.255.192
 default-router 10.10.40.1
 dns-server 188.76.65.12
 domain-name agence.heg-ge.ch
!
router rip
 version 2
 network 10.0.0.0
 passive-interface GigabitEthernet0/1
 no auto-summary
!
end
write memory

! === SW1 ===
hostname SW1
no ip domain-lookup
interface Vlan1
 description Management SW1
 ip address 10.10.10.4 255.255.255.192
 no shutdown
ip default-gateway 10.10.10.1
end
write memory

! === SW2 ===
hostname SW2
no ip domain-lookup
interface Vlan1
 description Management SW2
 ip address 10.10.30.4 255.255.255.192
 no shutdown
ip default-gateway 10.10.30.1
!
ip dhcp snooping
ip dhcp snooping vlan 1
no ip dhcp snooping information option
ip dhcp snooping verify mac-address
!
interface GigabitEthernet0/1
 description Uplink vers R3
 ip dhcp snooping trust
!
interface range FastEthernet0/10 - 20
 description Ports Postes de Travail Prod
 switchport mode access
 ip dhcp snooping limit rate 5
 switchport port-security
 switchport port-security maximum 2
 switchport port-security mac-address sticky
 switchport port-security violation restrict
end
write memory

! === SW3 ===
hostname SW3
no ip domain-lookup
interface Vlan1
 description Management SW3
 ip address 10.10.40.4 255.255.255.192
 no shutdown
ip default-gateway 10.10.40.1
!
ip dhcp snooping
ip dhcp snooping vlan 1
no ip dhcp snooping information option
ip dhcp snooping verify mac-address
!
interface GigabitEthernet0/1
 description Uplink vers R4
 ip dhcp snooping trust
!
interface range FastEthernet0/10 - 20
 description Ports Postes Agence
 switchport mode access
 ip dhcp snooping limit rate 5
 switchport port-security
 switchport port-security maximum 2
 switchport port-security mac-address sticky
 switchport port-security violation restrict
end
write memory
""",
            )
        ],
    },
    "student_lucas_dynamic": {
        "student_id": "HEG-2026-002",
        "student_name": "Lucas Rochat (Adressage Libre + Piège Option 82)",
        "exam_id": "64-21_cc1",
        "description": (
            "Utilise ses propres sous-réseaux (10.50.x.y/26 et /30) validés dynamiquement ! "
            "Contient quelques erreurs typiques : oubli de 'no ip dhcp snooping information option' (Option 82), "
            "SW1 en .2 (plage routeur au lieu de N+4..N+7), et oubli de passive-interface sur R3."
        ),
        "files": [
            (
                "lucas_configs.txt",
                """! === R-EDGE ===
hostname R-EDGE
no ip domain-lookup
service password-encryption
enable secret class
interface GigabitEthernet0/0
 description Vers RC
 ip address 172.16.0.2 255.255.255.0
 no shutdown
interface GigabitEthernet0/1
 description Transit R1
 ip address 192.168.200.1 255.255.255.252
 no shutdown
router eigrp 65200
 network 172.16.0.0 0.0.0.255
 redistribute static
 no auto-summary
ip route 10.50.0.0 255.255.0.0 192.168.200.2
end

! === R1 ===
hostname R1
no ip domain-lookup
service password-encryption
enable secret class
ip dhcp excluded-address 10.50.30.1 10.50.30.27
ip dhcp pool POOL-PROD
 network 10.50.30.0 255.255.255.192
 default-router 10.50.30.1
 dns-server 188.76.65.12
 domain-name prod.heg-ge.ch
key chain RIP-SEC
 key 1
  key-string HEG2026-RipSec!
interface GigabitEthernet0/0
 description Vers R-EDGE
 ip address 192.168.200.2 255.255.255.252
 no shutdown
interface GigabitEthernet0/1
 description WAN1 vers R2
 ip address 10.50.12.1 255.255.255.252
 ip rip authentication mode md5
 ip rip authentication key-chain RIP-SEC
 no shutdown
interface GigabitEthernet0/2
 description LAN 1A Admin
 ip address 10.50.10.1 255.255.255.192
 no shutdown
router rip
 version 2
 network 10.0.0.0
 passive-interface GigabitEthernet0/2
 default-information originate
 no auto-summary
ip route 0.0.0.0 0.0.0.0 192.168.200.1
end

! === R2 ===
hostname R2
no ip domain-lookup
service password-encryption
enable secret class
key chain RIP-SEC
 key 1
  key-string HEG2026-RipSec!
interface GigabitEthernet0/0
 description WAN1 R1
 ip address 10.50.12.2 255.255.255.252
 ip rip authentication mode md5
 ip rip authentication key-chain RIP-SEC
 no shutdown
interface GigabitEthernet0/1
 description WAN2 R3
 ip address 10.50.23.1 255.255.255.252
 ip rip authentication mode md5
 ip rip authentication key-chain RIP-SEC
 no shutdown
interface GigabitEthernet0/2
 description WAN3 R4
 ip address 10.50.24.1 255.255.255.252
 ip rip authentication mode md5
 ip rip authentication key-chain RIP-SEC
 no shutdown
router rip
 version 2
 network 10.0.0.0
 no auto-summary
end

! === R3 ===
hostname R3
no ip domain-lookup
service password-encryption
enable secret class
key chain RIP-SEC
 key 1
  key-string HEG2026-RipSec!
interface GigabitEthernet0/0
 description WAN2 R2
 ip address 10.50.23.2 255.255.255.252
 ip rip authentication mode md5
 ip rip authentication key-chain RIP-SEC
 no shutdown
interface GigabitEthernet0/1
 description LAN 1B Prod
 ip address 10.50.30.1 255.255.255.192
 ip helper-address 10.50.12.1
 no shutdown
router rip
 version 2
 network 10.0.0.0
 no auto-summary
end

! === R4 ===
hostname R4
no ip domain-lookup
service password-encryption
enable secret class
key chain RIP-SEC
 key 1
  key-string HEG2026-RipSec!
interface GigabitEthernet0/0
 description WAN3 R2
 ip address 10.50.24.2 255.255.255.252
 ip rip authentication mode md5
 ip rip authentication key-chain RIP-SEC
 no shutdown
interface GigabitEthernet0/1
 description LAN 2 Agence
 ip address 10.50.40.1 255.255.255.192
 no shutdown
ip dhcp excluded-address 10.50.40.1 10.50.40.27
ip dhcp pool POOL-AGENCE
 network 10.50.40.0 255.255.255.192
 default-router 10.50.40.1
 dns-server 188.76.65.12
 domain-name agence.heg-ge.ch
router rip
 version 2
 network 10.0.0.0
 passive-interface GigabitEthernet0/1
 no auto-summary
end

! === SW1 ===
hostname SW1
no ip domain-lookup
interface Vlan1
 ip address 10.50.10.2 255.255.255.192
 no shutdown
ip default-gateway 10.50.10.1
end

! === SW2 ===
hostname SW2
no ip domain-lookup
interface Vlan1
 ip address 10.50.30.4 255.255.255.192
 no shutdown
ip default-gateway 10.50.30.1
ip dhcp snooping
ip dhcp snooping vlan 1
interface GigabitEthernet0/1
 description Uplink R3
 ip dhcp snooping trust
interface range FastEthernet0/10 - 20
 switchport mode access
 ip dhcp snooping limit rate 5
 switchport port-security
 switchport port-security maximum 2
 switchport port-security mac-address sticky
 switchport port-security violation restrict
end

! === SW3 ===
hostname SW3
no ip domain-lookup
interface Vlan1
 ip address 10.50.40.4 255.255.255.192
 no shutdown
ip default-gateway 10.50.40.1
ip dhcp snooping
ip dhcp snooping vlan 1
interface GigabitEthernet0/1
 description Uplink R4
 ip dhcp snooping trust
interface range FastEthernet0/10 - 20
 switchport mode access
 ip dhcp snooping limit rate 5
 switchport port-security
 switchport port-security maximum 2
 switchport port-security mac-address sticky
 switchport port-security violation restrict
end
""",
            )
        ],
    },
    "student_marc_errors": {
        "student_id": "HEG-2026-003",
        "student_name": "Marc Dubois (Erreurs Topologiques & Masques)",
        "exam_id": "64-21_cc1",
        "description": (
            "Soumission en difficulté : oubli de 'redistribute static' sur R-EDGE, erreur de masque (/24 vs /30) "
            "sur WAN 2 entre R2 et R3, interface LAN de R4 laissée en 'shutdown', authentification RIP en clair (text) "
            "sur R4, et switch SW3 non rendu."
        ),
        "files": [
            (
                "marc_rendu.txt",
                """! === R-EDGE ===
hostname R-EDGE
interface GigabitEthernet0/0
 ip address 172.16.0.2 255.255.255.0
 no shutdown
interface GigabitEthernet0/1
 ip address 192.168.100.1 255.255.255.252
 no shutdown
router eigrp 65200
 network 172.16.0.0
! Oubli de redistribute static et de no auto-summary !
ip route 10.10.10.0 255.255.255.192 192.168.100.2
ip route 10.10.30.0 255.255.255.192 192.168.100.2
end

! === R1 ===
hostname R1
service password-encryption
enable secret class
ip dhcp pool POOL-PROD
 network 10.10.30.0 255.255.255.192
 default-router 10.10.30.1
key chain RIP-SEC
 key 1
  key-string HEG2026-RipSec!
interface GigabitEthernet0/0
 ip address 192.168.100.2 255.255.255.252
 no shutdown
interface GigabitEthernet0/1
 ip address 10.10.12.1 255.255.255.252
 ip rip authentication mode md5
 ip rip authentication key-chain RIP-SEC
 no shutdown
interface GigabitEthernet0/2
 ip address 10.10.10.1 255.255.255.192
 no shutdown
router rip
 version 2
 network 10.0.0.0
 default-information originate
 no auto-summary
ip route 0.0.0.0 0.0.0.0 192.168.100.1
end

! === R2 ===
hostname R2
key chain RIP-SEC
 key 1
  key-string HEG2026-RipSec!
interface GigabitEthernet0/0
 ip address 10.10.12.2 255.255.255.252
 ip rip authentication mode md5
 ip rip authentication key-chain RIP-SEC
 no shutdown
interface GigabitEthernet0/1
 ip address 10.10.23.1 255.255.255.252
 ip rip authentication mode md5
 ip rip authentication key-chain RIP-SEC
 no shutdown
interface GigabitEthernet0/2
 ip address 10.10.24.1 255.255.255.252
 ip rip authentication mode md5
 ip rip authentication key-chain RIP-SEC
 no shutdown
router rip
 version 2
 network 10.0.0.0
end

! === R3 ===
hostname R3
key chain RIP-SEC
 key 1
  key-string HEG2026-RipSec!
interface GigabitEthernet0/0
 ! Erreur de masque (/24 au lieu de /30) !
 ip address 10.10.23.2 255.255.255.0
 ip rip authentication mode md5
 ip rip authentication key-chain RIP-SEC
 no shutdown
interface GigabitEthernet0/1
 ip address 10.10.30.1 255.255.255.192
 no shutdown
router rip
 version 2
 network 10.0.0.0
 no auto-summary
end

! === R4 ===
hostname R4
key chain RIP-SEC
 key 1
  key-string HEG2026-RipSec!
interface GigabitEthernet0/0
 ip address 10.10.24.2 255.255.255.252
 ! Erreur : mode text au lieu de md5
 ip rip authentication mode text
 ip rip authentication key-chain RIP-SEC
 no shutdown
interface GigabitEthernet0/1
 ip address 10.10.40.1 255.255.255.192
 shutdown
ip dhcp pool POOL-AGENCE
 network 10.10.40.0 255.255.255.192
 default-router 10.10.40.1
 dns-server 188.76.65.12
 domain-name agence.heg-ge.ch
router rip
 version 2
 network 10.0.0.0
 no auto-summary
end

! === SW1 ===
hostname SW1
interface Vlan1
 ip address 10.10.10.4 255.255.255.192
 no shutdown
ip default-gateway 10.10.10.99
end

! === SW2 ===
hostname SW2
interface Vlan1
 ip address 10.10.30.4 255.255.255.192
 no shutdown
ip default-gateway 10.10.30.1
ip dhcp snooping
interface FastEthernet0/10
 ip dhcp snooping trust
 switchport mode access
 switchport port-security
end
""",
            )
        ],
    },
}

