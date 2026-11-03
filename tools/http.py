"""tools/http.py — Téléchargement de fichiers par HTTP (clé 'http' du .toml)."""

import json
import sys
import urllib.request
from pathlib import Path

from tools import runner


def run_http(host: str, port: int, output_dir: Path, paths: list[str]) -> None:
    """Télécharge chaque chemin dans output_dir/http/<chemin> (réponses JSON réindentées)."""
    for path in paths:
        if not path.startswith("/") or path.endswith("/") or "?" in path:
            print(f"[ERROR] Chemin HTTP invalide : '{path}' — ignoré", file=sys.stderr)
            continue

        url = f"http://{host}:{port}{path}"
        print(f"  [http] {path}")
        if runner.DRY_RUN:
            print(f"[DRY-RUN] GET {url}")
            continue

        try:
            with urllib.request.urlopen(url, timeout=10) as resp:
                data = resp.read()
                is_json = resp.headers.get_content_type() == "application/json"
        except OSError as e:
            print(f"[ERROR] {url} : {e}", file=sys.stderr)
            continue

        if is_json:
            data = (json.dumps(json.loads(data), indent=2, ensure_ascii=False) + "\n").encode()
        dest = output_dir / "http" / path.lstrip("/")
        runner.mkdir(dest.parent)
        dest.write_bytes(data)
