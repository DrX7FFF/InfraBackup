"""tools/reports.py — Catalogue des rapports et exécution distante."""

import sys
from pathlib import Path

from tools import runner
from tools.ssh import ssh_target  # noqa: F401  (ré-exporté pour compatibilité)

# ---------------------------------------------------------------------------
# Catalogue : nom → commande shell exécutée sur la cible
# ---------------------------------------------------------------------------
REPORT_CATALOG: dict[str, str] = {
    # Paquets
    "apt-manual":   "apt-mark showmanual",
    "apt-versions": "dpkg-query -W --showformat='${Package} ${Version}\\n'",
    "flatpak":      "flatpak list --app --columns=application,name,version",
    "snap":         "snap list",
    # Dépôts tiers et paquets installés qui en viennent (section vide = dépôt orphelin)
    "apt-sources": ("dpkg-query -W -f='${Package}\\n' | awk '"
                    "FNR==NR {inst[$0]=1; next} "
                    "FNR==1 {skip = FILENAME ~ /ubuntu\\.com/; f=FILENAME; sub(/.*\\//,\"\",f); sub(/_dists.*/,\"\",f); "
                    "if (!skip && !(f in seen)) {seen[f]=1; print \"## \" f}} "
                    "skip {next} "
                    "/^Package: / && ($2 in inst) && !done[f,$2]++ {print $2}"
                    "' - /var/lib/apt/lists/*_Packages"),
    # Système
    "services": (   "echo '## Activés au boot (enabled)'; "
                    "systemctl list-unit-files --type=service --state=enabled --no-pager; "
                    "echo; echo '## Actifs (running)'; "
                    "systemctl list-units --type=service --state=running --no-pager"),
    "disques":      "df -h",
    "partitions":   "lsblk",
    "materiel":     "lshw -short",
    "ip":           "ip addr && ip route",
    "network":      ("nmcli -t -f NAME connection show | while read -r c; do echo \"## $c\"; "
                    "nmcli -f connection.type,ipv4.method,ipv4.addresses,ipv4.gateway,ipv4.dns,ipv6.method "
                    "connection show \"$c\"; echo; done"),
    "crontab":      "crontab -l",
    # firmware : trie les lignes « • périphérique » au sein de chaque section (l'ordre des sections est conservé)
    "firmware":     ("LC_ALL=C fwupdmgr get-updates --no-unreported-check --no-metadata-check 2>&1 | grep -v '…: *[0-9]*%' | "
                    "awk '{ if ($0 ~ /^ • /) printf \"%05d1 %s\\n\", s, $0; else printf \"%05d0 %s\\n\", ++s, $0 }' | "
                    "LC_ALL=C sort | cut -c8-"),
    "users":        ("getent passwd | awk -F: '$3>=1000 && $3<65534 {print $1}' | while read -r u; do "
                    "echo \"$(getent passwd \"$u\" | cut -d: -f1,3,4,6,7) : $(id -nG \"$u\")\"; done"),
    # Applications
    "docker":       "docker ps --format '{{.Names}}\\t{{.Label \"org.opencontainers.image.version\"}}' | sort",
    "dumpgnome":    "dconf dump /",
    "gnome-extensions": "gnome-extensions list | LC_ALL=C sort | while read -r u; do gnome-extensions info \"$u\"; echo; done | grep -Ev '^  (État|State):'",
    "codium-extensions": "codium --list-extensions",
    "brave-flags":  "jq -r '.browser.enabled_labs_experiments[]?' ~/.config/BraveSoftware/Brave-Browser/'Local State'",
    "local-bin":    "ls -1 /usr/local/bin",
    "user-bin":     "ls -1 ~/.local/bin",
    "user-app":     "ls -1 ~/Applications",
    "user-launchers": "ls -1 ~/.local/share/applications | grep '\\.desktop$'",
    # CoreELEC / Kodi
    "kodi-addons":  "ls /storage/.kodi/addons/",
    "jackett-indexers": "cd /storage/.config/dockers/jackett/Jackett/Indexers && ls -1 *.json",
}


def run_reports(host: str, user: str, output_dir: Path, reports: list[str]) -> None:
    """Exécute chaque rapport et sauvegarde la sortie dans output_dir/reports/."""
    reports_dir = output_dir / "reports"
    runner.mkdir(reports_dir)

    for name in reports:
        cmd = REPORT_CATALOG.get(name)
        if cmd is None:
            print(f"[WARN] Rapport inconnu : '{name}' — ignoré", file=sys.stderr)
            continue

        print(f"  [report] {name}")

        result = runner.run_cmd(host, user, cmd, capture_output=True, text=True)

        output = result.stdout + (result.stderr if result.returncode != 0 else "")
        runner.write_text(reports_dir / f"{name}.txt", output)
