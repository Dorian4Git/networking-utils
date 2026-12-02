# HEG Genève — Auto-Correcteur Cisco IOS, Topologie & Barème Fédéral Suisse

Application complète de correction automatique pour les contrôles continus et travaux pratiques réseau (**Modules 63-13 & 64-21 — Haute École de Gestion de Genève**).

## Fonctionnalités Clés

1. **Analyse Multi-Commandes Cisco IOS (`backend/parsers/cisco_parser.py`)**
   - Supporte `show running-config`, `show startup-config`, `show cdp neighbors [detail]`, `show ip interface brief`, `show ip route`, `show ip dhcp snooping [binding]` et `ipconfig`.
   - Découpe automatiquement les fichiers uniques contenant plusieurs équipements (`! === R1 ===`, `hostname X`, prompts `R1#`) ou les archives `.zip` contenant un dossier par étudiant.
   - Déplie automatiquement les plages `interface range FastEthernet0/10 - 20`.

2. **Résolution Dynamique des Sous-Réseaux Étudiants & Normes HEG (`backend/engine/dynamic_addressing.py`)**
   - Intègre directement `heg_norms.py` et `heg_network_norms.json` (Salles `FR31`, `FR27`, `FR21`, `FR13`, `A00`, `A99`).
   - Permet aux étudiants de choisir librement leurs sous-réseaux (VLSM `/25`, `/26`, `/27`, `/30`) tout en vérifiant dynamiquement :
     - **Passerelle routeur** en $N+1$
     - **Switchs (`interface Vlan1`)** dans la plage *Équipements Télécom* HEG ($N+4 \dots N+7$ en `/26`) et cohérence de `ip default-gateway`
     - **Exclusions DHCP** (`ip dhcp excluded-address`) protégeant $N+1$ à $N+27$ (en `/26`)
     - **Relais DHCP** (`ip helper-address`) pointant vers une adresse IP active du routeur serveur DHCP
     - **Règles strictes Réseau Cantonal (`RC`)** : `172.16.0.0/24`, EIGRP AS `65200`, `redistribute static`, `no auto-summary`.

3. **Reconstruction Graphique de la Topologie & Export LaTeX TikZ (`backend/engine/topology_builder.py`)**
   - Reconstruit la topologie réelle soumise par l'étudiant avec les icônes SVG officielles Cisco/HEG (`router.svg`, `switch.svg`, `cloud.svg`, `pc.svg`, etc.).
   - Met en évidence en **rouge** les erreurs de masque, conflits d'IP, interfaces `shutdown` ou asymétries MD5, et en **pointillés** les équipements ou liaisons manquants.
   - Génère en un clic le code LaTeX/TikZ compatible avec `cisco-topology.sty`.

4. **Barème Fédéral Suisse & Export Excel Multi-Feuilles (`backend/exporters/excel_exporter.py`)**
   - Calcul automatique de la note suisse ($\text{Note} = 1 + 5 \times \frac{\text{Points}}{\text{Max}}$ ou seuil paramétrable à 50% / 55% / 60% avec arrondi à `0.1`, `0.25` ou `0.5`).
   - Export `.xlsx` comprenant :
     - **Feuille 1 :** Synthèse Classe & Notes Suisses (avec moyenne et taux de réussite)
     - **Feuille 2 :** Matrice détaillée Critères × Étudiants
     - **Feuilles 3+ :** Fiche individuelle détaillée par étudiant avec preuves CLI et commentaires.

## Démarrage Rapide

Exécutez le script PowerShell à la racine :
```powershell
.\start_app.ps1
```
Ou manuellement :
- **Backend API :** `cd backend && .\.venv\Scripts\python.exe -m uvicorn main:app --reload --port 8001`
- **Frontend UI :** `cd frontend && npm run dev` (accessible sur `http://localhost:5173`)

