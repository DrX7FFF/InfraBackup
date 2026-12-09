#!/usr/bin/env python3
"""backup.py — Orchestrateur principal infra-backup.

Usage :
    python backup.py            # traite tous les fichiers CONFIG_DIR/*.toml
    python backup.py pc-fixe    # traite uniquement la machine spécifiée
"""

import contextlib
import io
import subprocess
import sys
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import tomllib

from tools import runner
from tools.catalog import run_tools
from tools.files import run_files
from tools.git_watch import run_git_watch
from tools.http import run_http
from tools.reports import run_reports
from tools.secrets import run_secrets
from tools.ssh import check_ssh
from tools.tcp import run_tcp

SCRIPT_DIR   = Path(__file__).parent
# OUTPUT_DIR   = SCRIPT_DIR / "output"
OUTPUT_DIR   = Path('/home/moi/backup')
CONFIG_DIR   = OUTPUT_DIR

# Clés dont les modules nécessitent SSH (ou l'exécution locale)
SSH_KEYS = ("include", "secrets", "reports", "tools", "git_repos")

# Erreurs de config non rattachables à une machine, écrites dans OUTPUT_DIR/alertes.txt
CONFIG_ERRORS: list[str] = []


# ---------------------------------------------------------------------------
# process_machine
# ---------------------------------------------------------------------------
def process_machine(conf_file: Path) -> bool:
    """Charge une config TOML et exécute tous les modules pour cette machine.

    Retourne True en cas de succès, False si la machine est ignorée.
    """
    try:
        with conf_file.open("rb") as f:
            cfg = tomllib.load(f)
    except tomllib.TOMLDecodeError as e:
        # 'name' illisible : l'erreur va dans alertes.txt à la racine de OUTPUT_DIR
        message = f"[ERROR] {conf_file.name} : fichier TOML invalide — {e}"
        print(message, file=sys.stderr)
        CONFIG_ERRORS.append(message)
        return False

    # Champs obligatoires
    name = cfg.get("name")
    host = cfg.get("host")
    user = cfg.get("user", "")

    if not name or not host:
        print(f"[ERROR] {conf_file} : 'name' et 'host' sont obligatoires", file=sys.stderr)
        return False

    # Pour localhost, on utilise l'utilisateur courant si non précisé
    if host == "localhost" and not user:
        import os
        user = os.environ.get("USER", os.environ.get("USERNAME", ""))

    machine_output = OUTPUT_DIR / name
    runner.mkdir(machine_output)

    print()
    print("═══════════════════════════════════════")
    print(f" Machine : {name} ({host})")
    print("═══════════════════════════════════════")

    # alertes.txt : [WARN]/[ERROR] de la machine, vide si tout va bien (visible dans la diff)
    tee = _Tee(sys.stderr)
    with contextlib.redirect_stderr(tee):
        try:
            ok = run_modules(cfg, name, host, user, machine_output)
        except Exception as e:
            # Un plantage ne bloque pas les machines suivantes et reste visible dans alertes.txt
            print(f"[ERROR] {type(e).__name__} : {e}", file=sys.stderr)
            ok = False
    if not runner.DRY_RUN:
        (machine_output / "alertes.txt").write_text(tee.getvalue())
    return ok


class _Tee(io.StringIO):
    """Affiche sur stderr et mémorise ce qui y est écrit."""

    def __init__(self, stream):
        super().__init__()
        self.stream = stream

    def write(self, s):
        self.stream.write(s)
        return super().write(s)


def run_modules(cfg: dict, name: str, host: str, user: str, machine_output: Path) -> bool:
    """Exécute tous les modules pour une machine."""
    ok = True

    # Modules SSH : aucun n'est exécuté si la connexion échoue
    if any(cfg.get(key) for key in SSH_KEYS):
        if check_ssh(host, user):
            run_ssh_modules(cfg, name, host, user, machine_output)
        else:
            print(f"[ERROR] Impossible de joindre {host} en SSH — modules SSH ignorés", file=sys.stderr)
            ok = False

    # Module HTTP (indépendant de SSH)
    http = cfg.get("http", [])
    if http:
        print("[http]")
        run_http(host, cfg.get("http_port", 80), machine_output, http)

    # Module TCP (indépendant de SSH)
    tcp = cfg.get("tcp", [])
    if tcp:
        print("[tcp]")
        run_tcp(host, cfg["tcp_port"], machine_output, tcp)

    return ok


def run_ssh_modules(cfg: dict, name: str, host: str, user: str, machine_output: Path) -> None:
    """Exécute les modules qui nécessitent SSH (ou l'exécution locale)."""
    # Module fichiers
    include = cfg.get("include", [])
    exclude = cfg.get("exclude", [])
    if include:
        # Expansion du ~ pour localhost
        if host == "localhost":
            include = [str(Path(p).expanduser()) for p in include]
            exclude = [str(Path(p).expanduser()) for p in exclude]
        print("[files]")
        run_files(host, user, machine_output, include, exclude=exclude)

    # Module secrets (chiffrés avec age)
    secrets = cfg.get("secrets", [])
    if secrets:
        if host == "localhost":
            secrets = [str(Path(p).expanduser()) for p in secrets]
        print("[secrets]")
        run_secrets(host, user, machine_output, secrets, cfg["secret_public_key"])

    # Module rapports
    reports = cfg.get("reports", [])
    if reports:
        print("[reports]")
        run_reports(host, user, machine_output, reports)

    # Module outils
    tools = cfg.get("tools", [])
    if tools:
        print("[tools]")
        run_tools(host, user, machine_output, cfg, tools)

    # Module surveillance Git
    git_repos = cfg.get("git_repos", [])
    if git_repos:
        if host == "localhost":
            git_repos = [str(Path(p).expanduser()) for p in git_repos]
        print("[git-watch]")
        has_issues = run_git_watch(host, user, machine_output, git_repos)
        if has_issues:
            print(f"[WARN] Des repos Git ont des modifications en attente sur {name}", file=sys.stderr)


# ---------------------------------------------------------------------------
# commit_output
# ---------------------------------------------------------------------------
def commit_output() -> None:
    """Commite tous les changements dans output/ (repo Git)."""
    if not OUTPUT_DIR.exists():
        return

    git_dir = OUTPUT_DIR / ".git"
    if not git_dir.exists():
        print("[WARN] output/ n'est pas un repo Git. Initialiser avec : git init output/", file=sys.stderr)
        return

    runner.run(["git", "add", "-A"], cwd=OUTPUT_DIR, check=True)

    # Vérifie s'il y a des changements stagés (toujours exécuté même en dry-run
    # pour éviter un faux commit sur un repo vide)
    diff = subprocess.run(
        ["git", "diff", "--cached", "--quiet"],
        cwd=OUTPUT_DIR,
    )
    if diff.returncode == 0 and not runner.DRY_RUN:
        print("\n→ Aucun changement détecté, rien à commiter.")
        return

    timestamp = datetime.now(ZoneInfo("Europe/Paris")).strftime("%Y-%m-%d %H:%M")
    runner.run(["git", "commit", "-m", f"backup: {timestamp}"], cwd=OUTPUT_DIR, check=True)
    print(f"→ Commit effectué : backup {timestamp}")

    # Push si un remote est configuré
    remotes = subprocess.run(
        ["git", "remote"],
        check=False,
        cwd=OUTPUT_DIR,
        capture_output=True,
        text=True,
    )
    if remotes.stdout.strip():
        runner.run(["git", "push"], cwd=OUTPUT_DIR, check=True)
        print("→ Push effectué.")


# ---------------------------------------------------------------------------
# notify_pending
# ---------------------------------------------------------------------------
def notify_pending() -> None:
    """Notifie (bureau + terminal) si le repo de sortie a des modifications non commitées."""
    if runner.DRY_RUN or not (OUTPUT_DIR / ".git").exists():
        return

    status = subprocess.run(
        ["git", "status", "--porcelain"],
        check=False,
        cwd=OUTPUT_DIR,
        capture_output=True,
        text=True,
    )
    lines = status.stdout.splitlines()
    if not lines:
        print("\n→ Aucune modification en attente dans backup/.")
        return

    # Machines concernées = premier niveau du chemin (ex. "pc-fixe/reports/x.txt" → "pc-fixe")
    machines = sorted({line[3:].strip('"').split("/")[0] for line in lines})
    message = f"{len(lines)} fichier(s) modifié(s) : {', '.join(machines)}\nÀ valider dans {OUTPUT_DIR}"
    print(f"\n→ Modifications en attente — {message}")
    try:
        subprocess.run(
            ["notify-send", "-a", "InfraBackup", "-i", "drive-harddisk", "InfraBackup", message],
            check=False,
        )
    except FileNotFoundError:
        pass


# ---------------------------------------------------------------------------
# Point d'entrée
# ---------------------------------------------------------------------------
def main() -> None:
    import argparse

    parser = argparse.ArgumentParser(description="Orchestrateur infra-backup")
    _ = parser.add_argument(
        "machine",
        nargs="?",
        help="Nom de la machine à traiter (sans .toml). Toutes si omis.",
    )
    _ = parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Simule l'exécution : logue toutes les commandes sans les lancer.",
    )
    args = parser.parse_args()

    if args.dry_run:
        log_path = SCRIPT_DIR / f"dry-run-{datetime.now(ZoneInfo("Europe/Paris")).strftime('%Y-%m-%d_%H-%M')}.sh"
        runner.set_dry_run(True, log_path=log_path)
        print(f"[DRY-RUN] Simulation activée — log : {log_path}")

    if args.machine:
        conf_file = CONFIG_DIR / f"{args.machine}.toml"
        if not conf_file.exists():
            print(f"[ERROR] Fichier de config introuvable : {conf_file}", file=sys.stderr)
            sys.exit(1)
        conf_files = [conf_file]
    else:
        conf_files = sorted(CONFIG_DIR.glob("*.toml"))
        if not conf_files:
            print(f"[ERROR] Aucun fichier .toml trouvé dans {CONFIG_DIR}", file=sys.stderr)
            sys.exit(1)

    for conf_file in conf_files:
        _ = process_machine(conf_file)
    if not runner.DRY_RUN:
        (OUTPUT_DIR / "alertes.txt").write_text("".join(m + "\n" for m in CONFIG_ERRORS))

    # commit_output()
    notify_pending()


if __name__ == "__main__":
    main()
