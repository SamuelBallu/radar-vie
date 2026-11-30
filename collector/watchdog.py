"""Checks every morning that the 8:00 run happened, and emails the owner only when it did not.

No model, no token: it reads the last run the app recorded (meta/releve) and, if that is not today,
sends the end of the run's log. Runs at 9:30 with launchd; if the Mac was asleep, it waits for a
morning run still in progress before judging.

    uv run python -m collector.watchdog            # check, email only if something is wrong
    uv run python -m collector.watchdog --dry-run  # check and print, never email
"""

import argparse
import html
import os
import subprocess
import sys
import time
from datetime import date, datetime
from pathlib import Path

from . import mailer
from .scoring import load_profile

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
import radar  # noqa: E402

DEFAULT_PROFILE = Path.home() / ".config/radar-vie/profil.toml"
LOG = Path.home() / "Library/Logs/radar-vie.log"
JOB = "com.radar-vie.morning"


def morning_job_running() -> bool:
    shown = subprocess.run(["launchctl", "print", f"gui/{os.getuid()}/{JOB}"], capture_output=True, text=True).stdout
    return "state = running" in shown


def last_run_day() -> date | None:
    try:
        info = radar.call("GET", "/api/meta/releve", quiet=True)
    except radar.ApiError:
        return None
    return datetime.fromisoformat(info["date"]).date() if info.get("date") else None


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args(argv)

    for _ in range(60):  # up to 30 minutes for a run that started late (the Mac was asleep at 8:00)
        if not morning_job_running():
            break
        time.sleep(30)

    today = date.today()
    last = last_run_day()
    if last == today:
        print(f"{datetime.now():%H:%M} relève du jour faite : rien à signaler")
        return 0

    tail = LOG.read_text(errors="replace").splitlines()[-15:] if LOG.exists() else ["(pas de journal)"]
    when = f"le {last:%d/%m}" if last else "jamais"
    subject = f"VIE · la relève de 8h n'a pas tourné · {mailer.day_label(today)}"
    text = (f"La relève du matin n'a rien enregistré aujourd'hui (dernière relève réussie : {when}).\n"
            "Le Mac était peut-être éteint, ou la relève a planté. Fin du journal :\n\n" + "\n".join(tail))
    body = (f"<div style=\"font-family:-apple-system,Segoe UI,sans-serif;font-size:14px\"><p>La relève du matin n'a rien "
            f"enregistré aujourd'hui (dernière relève réussie : {when}). Le Mac était peut-être éteint, ou la relève a planté.</p>"
            f"<p>Fin du journal :</p><pre style=\"font-size:12px;white-space:pre-wrap\">{html.escape(chr(10).join(tail))}</pre></div>")
    if args.dry_run:
        print(subject + "\n" + text)
        return 0
    profile = load_profile(os.environ.get("RADAR_PROFILE", DEFAULT_PROFILE))
    sent = mailer.send(profile["mail_to"], profile["mail_to"], subject, text, body)
    print(f"{datetime.now():%H:%M} relève manquante, alerte {'envoyée' if sent else 'non envoyée (pas de mot de passe Gmail)'}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
