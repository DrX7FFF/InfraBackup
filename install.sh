#!/bin/bash
# Installation idempotente d'InfraBackup (aucune dépendance Python : pas de venv)
set -e

REPO_DIR="$(cd "$(dirname "$0")" && pwd)"

# Création du wrapper ~/.local/bin/infrabackup (transmet les arguments)
mkdir -p ~/.local/bin
cat > ~/.local/bin/infrabackup << EOF
#!/bin/bash
exec python3 "$REPO_DIR/infrabackup.py" "\$@"
EOF
chmod +x ~/.local/bin/infrabackup

# Création du lanceur GNOME
mkdir -p ~/.local/share/applications
cat > ~/.local/share/applications/infrabackup.desktop << EOF
[Desktop Entry]
Name=InfraBackup
Comment=Lance la sauvegarde des configurations
Exec=bash -c '~/.local/bin/infrabackup'
Icon=drive-harddisk
Terminal=true
Type=Application
Categories=System;
EOF

# Lancement quotidien : le service décrit quoi lancer, le timer quand
# (timer utilisateur : tourne dans la session GNOME → accès dconf et agent SSH)
mkdir -p ~/.config/systemd/user
cat > ~/.config/systemd/user/infrabackup.service << 'EOF'
[Unit]
Description=InfraBackup - sauvegarde déclarative de l'infra
Wants=network-online.target
After=network-online.target

[Service]
Type=oneshot
ExecStart=%h/.local/bin/infrabackup
Nice=10
IOSchedulingClass=idle
# Notification si le script plante (les modifications en attente sont notifiées par infrabackup.py)
ExecStopPost=/bin/sh -c '[ "$SERVICE_RESULT" = success ] || notify-send -u critical -a InfraBackup InfraBackup "Échec : journalctl --user -u infrabackup"'
EOF

cat > ~/.config/systemd/user/infrabackup.timer << 'EOF'
[Unit]
Description=Lancement quotidien d'InfraBackup

[Timer]
OnCalendar=daily
Persistent=true
RandomizedDelaySec=15min

[Install]
WantedBy=timers.target
EOF

systemctl --user daemon-reload
systemctl --user enable infrabackup.timer
# restart (et non --now) : applique une éventuelle nouvelle planification si le timer tournait déjà
systemctl --user restart infrabackup.timer

echo "Installation terminée"
