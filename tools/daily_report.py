"""Informe diario de todo horaverda.es (lo lanza .github/workflows/report.yml).

Los runs programados de cada web ya no fallan (continue-on-error), así que GitHub no manda un email por run.
Este informe revisa una vez al día las seis webs y falla solo si algo va mal: como mucho, un email al día.

    python tools/daily_report.py --repos DIR    DIR contiene un checkout de cada repo de datos
"""
import argparse
import json
import os
import subprocess
import sys
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path

OWNER = "whinf"
# repo, web, ¿tiene `src/build.py --check`?
SITES = [
    ("llum-hores", "https://horaverda.es/", True),
    ("cerdanyola-local", "https://cerdanyola.horaverda.es/", True),
    ("santcugat-local", "https://santcugat.horaverda.es/", True),
    ("santesteve-local", "https://santesteve.horaverda.es/", True),
    ("vilassar-local", "https://vilassar.horaverda.es/", True),
    ("onestudioman", "https://onestudioman.horaverda.es/", False),
]
UA = "horaverda-daily-report/1.0"


def get(url, api=False):
    headers = {"User-Agent": UA}
    if api:
        headers["Accept"] = "application/vnd.github+json"
        if os.environ.get("GITHUB_TOKEN"):
            headers["Authorization"] = "Bearer " + os.environ["GITHUB_TOKEN"]
    with urllib.request.urlopen(urllib.request.Request(url, headers=headers), timeout=30) as r:
        body = r.read()
        return r.status, (json.loads(body) if api else body)


def failed_runs(repo, since):
    """Runs de las últimas 24 h con algún job fallido (aunque continue-on-error deje el run en verde)."""
    _, d = get(f"https://api.github.com/repos/{OWNER}/{repo}/actions/runs?per_page=50"
               f"&created=>={since:%Y-%m-%dT%H:%M:%SZ}", api=True)
    runs, failed = d.get("workflow_runs", []), []
    for run in runs:
        if run["status"] != "completed" or run["name"] == "Informe diario":
            continue
        _, jobs = get(run["jobs_url"], api=True)
        steps = [f"{j['name']} › {s['name']}" for j in jobs.get("jobs", []) if j["conclusion"] == "failure"
                 for s in j.get("steps", []) if s["conclusion"] == "failure"]
        if steps or run["conclusion"] == "failure":
            failed.append((run, steps or ["(sin detalle)"]))
    done = [r for r in runs if r["status"] == "completed" and r["name"] != "Informe diario"]
    return len(done), failed, (done[0] if done else None)


def run_check(path):
    p = subprocess.run([sys.executable, "src/build.py", "--check"], cwd=path, capture_output=True, text=True,
                       encoding="utf-8", errors="replace", timeout=120)
    lines = [ln for ln in (p.stdout + p.stderr).splitlines() if ln.strip()]
    return p.returncode, lines


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--repos", required=True, help="carpeta con un checkout de cada repo")
    args = ap.parse_args(argv)
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    now = datetime.now(timezone.utc)
    since = now - timedelta(hours=24)
    out, bad = [f"# Informe diario de horaverda.es — {now:%Y-%m-%d %H:%M} UTC", ""], []

    for repo, url, has_check in SITES:
        lines, problems = [], []
        try:
            status, _ = get(url)
            lines.append(f"- Web {url}: HTTP {status}")
        except Exception as exc:
            problems.append(f"la web {url} no responde: {exc}")

        try:
            total, failed, last = failed_runs(repo, since)
            lines.append(f"- Actions (24 h): {total} runs, {len(failed)} con fallos")
            for run, steps in failed[:5]:
                lines.append(f"  - {run['created_at']} {run['event']}: {'; '.join(steps)} — {run['html_url']}")
            # Un fallo aislado (red, GitHub) se arregla solo en el siguiente run; avisar si se repite o es el último
            if failed and (len(failed) >= 2 or failed[0][0]["id"] == last["id"]):
                problems.append(f"{len(failed)} de {total} runs con fallos en 24 h (último: {failed[0][1][0]})")
        except Exception as exc:
            problems.append(f"no se pudo leer GitHub Actions: {exc}")

        if has_check:
            try:
                code, check = run_check(Path(args.repos) / repo)
                lines.append(f"- Fuentes de datos: {'OK' if code == 0 else 'con errores'}")
                lines += [f"  - {ln}" for ln in check]
                if code:
                    problems += [ln.removeprefix("ERROR: ") for ln in check if ln.startswith("ERROR")] or ["--check falló"]
            except Exception as exc:
                problems.append(f"no se pudo comprobar las fuentes: {exc}")

        mark = "❌" if problems else "✅"
        out += [f"## {mark} {repo}", *lines, *[f"- **Problema:** {p}" for p in problems], ""]
        bad += [f"{repo}: {p}" for p in problems]

    out += ["## Resumen", *([f"- {b}" for b in bad] or ["Todo en orden."])]
    report = "\n".join(out) + "\n"
    print(report)
    if os.environ.get("GITHUB_STEP_SUMMARY"):
        with open(os.environ["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8") as f:
            f.write(report)
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
