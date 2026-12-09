"""tools/tcp.py — Réponses à des commandes TCP (clé 'tcp' du .toml)."""

import socket
import sys
from pathlib import Path

from tools import runner


def run_tcp(host: str, port: int, output_dir: Path, commands: list[str]) -> None:
    """Envoie chaque commande (suivie de \\n) et sauvegarde la réponse, lue jusqu'à fermeture, dans output_dir/tcp/<commande>.txt."""
    for command in commands:
        print(f"  [tcp] {command}")
        if runner.DRY_RUN:
            print(f"[DRY-RUN] {command} → {host}:{port}")
            continue

        try:
            with socket.create_connection((host, port), timeout=10) as sock:
                sock.sendall(f"{command}\n".encode())
                data = b"".join(iter(lambda: sock.recv(4096), b""))
        except OSError as e:
            print(f"[ERROR] {host}:{port} {command} : {e}", file=sys.stderr)
            continue

        dest = output_dir / "tcp" / f"{command}.txt"
        runner.mkdir(dest.parent)
        dest.write_bytes(data)
