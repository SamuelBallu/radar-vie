"""Cover letters for the offers the owner validated, at 12:00 and 19:00.

Code does everything but the few lines of text:
- it checks first whether a validated offer has no letter yet; if none, no model is called at all;
- it fills the letterhead template, prints the PDF with Chrome, stores it in the app and emails a summary.
Claude (Sonnet, through the Claude Code command line, with no tools and a short system prompt) only
writes the paragraphs, from the owner's criteria and the offer's full text.

    uv run --extra collector python -m collector.letters            # the real run (launchd, 12:00 and 19:00)
    uv run --extra collector python -m collector.letters --dry-run  # writes the letters locally, stores and sends nothing
    uv run --extra collector python -m collector.letters --ids 248946 --dry-run
"""

import argparse
import html
import json
import os
import re
import subprocess
import sys
import time
from datetime import date, datetime
from pathlib import Path

from . import mailer
from .parse import fold
from .scoring import load_profile

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
import radar  # noqa: E402

CONFIG = Path.home() / ".config/radar-vie"
DEFAULT_PROFILE = CONFIG / "profil.toml"
BANNED = [r"chatbot", r"passionate", r"I would love to", r"—"]  # owner's rules; the code checks them
EN_MONTHS = ["January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December"]
FR_MONTHS = mailer.MONTHS


def log(message: str) -> None:
    print(f"{datetime.now():%H:%M:%S} {message}", flush=True)


def criteria_for_letters(path: Path) -> str:
    """The parts of criteres.md a letter needs: the profile, the exact skills list, the letter rules."""
    text = path.read_text(encoding="utf-8")
    keep, out = False, []
    for line in text.splitlines():
        if line.startswith("## "):
            keep = line.startswith(("## Profil", "## Compétences", "## Lettres"))
        if keep:
            out.append(line)
    return "\n".join(out)


SYSTEM = """Tu écris le corps d'une lettre de motivation de V.I.E. pour Samuel Ballu, en suivant à la lettre ses règles
ci-dessous (format court, faits du profil seulement, compétences de la liste « Acquises » seulement).

Le code ajoute lui-même la salutation, les liens GitHub et site, la phrase de disponibilité et la signature :
ne les écris pas. Écris seulement les paragraphes du milieu, 2 ou 3 :
1. « I'm applying for the <poste> V.I.E. in <ville>. » (ou en français si la lettre est en français) ;
2. deux ou trois phrases sur ce qu'il fait chez Akkodis pour Airbus, en choisissant les faits qui parlent à cette offre ;
3. seulement si l'offre a une dimension client ou internationale : une phrase sur l'anglais au travail et les présentations clients.

Réponds uniquement par un objet JSON :
{"langue": "en" ou "fr", "destinataire": "nom de l'entreprise tel qu'on l'écrit sur une lettre (ajoute « via <intermédiaire> » si l'offre passe par un cabinet)",
 "poste": "intitulé du poste, court, sans (H/F)", "paragraphes": ["...", "..."],
 "complements": "texte prêt à copier pour les pièces demandées en plus du CV et de la lettre, dans la langue de la lettre, ou \\"\\""}

RÈGLES ET PROFIL DE SAMUEL
"""


def ask_claude(settings: dict, system: str, user: str) -> tuple[dict, dict]:
    """One call, no tools, no connectors, no project files: only the letter. Returns (letter, usage)."""
    run_dir = CONFIG / "claude-run"
    run_dir.mkdir(exist_ok=True)
    command = [
        settings.get("claude", str(Path.home() / ".local/bin/claude")), "-p",
        "--model", settings.get("model", "sonnet"),
        "--tools", "", "--strict-mcp-config", "--no-session-persistence",
        "--system-prompt", system, "--output-format", "json",
    ]
    done = subprocess.run(command, input=user, capture_output=True, text=True, cwd=run_dir, timeout=600)
    try:
        outer = json.loads(done.stdout)
    except json.JSONDecodeError:
        raise RuntimeError((done.stderr or done.stdout or "no answer from claude")[:300]) from None
    if outer.get("is_error"):
        raise RuntimeError(str(outer.get("result"))[:300])
    answer = outer["result"]
    letter = json.loads(answer[answer.find("{"): answer.rfind("}") + 1])
    for key in ("langue", "destinataire", "poste", "paragraphes"):
        if key not in letter:
            raise ValueError(f"the letter lacks {key}")
    return letter, outer.get("usage", {})


def broken_rules(letter: dict) -> list[str]:
    body = " ".join(letter["paragraphes"])
    return [b for b in BANNED if re.search(b, body, re.I)]


def render(template: str, offer: dict, letter: dict, today: date) -> str:
    fr = letter["langue"] == "fr"
    e = html.escape
    when = f"Toulouse, le {today.day} {FR_MONTHS[today.month - 1]} {today.year}" if fr else f"Toulouse, {EN_MONTHS[today.month - 1]} {today.day}, {today.year}"
    to = f"À l'attention de {letter['destinataire']}" if fr else f"To {letter['destinataire']}"
    greeting, closing, regards = (
        ("Bonjour,", "Je suis disponible avec un préavis de trois mois. Au plaisir d'en parler avec vous.", "Bien cordialement,")
        if fr else ("Hello,", "I'm available with three months' notice. Happy to talk whenever suits you.", "Best regards,")
    )
    paragraphs = "\n\n".join(f"      <p>{e(p)}</p>" for p in letter["paragraphes"])
    main = f"""<main>
    <div class="meta">
      <p>{e(to)}</p>
      <p>{e(when)}</p>
    </div>

    <p class="subject"><b>V.I.E.</b> {e(letter['poste'])}, {e(offer['ville'])} (ref. VIE{e(offer['id'])})</p>

    <div class="letter">
      <p>{greeting}</p>

{paragraphs}

      <div class="links">
        <p><span>GitHub</span><a href="https://github.com/SamuelBallu">github.com/SamuelBallu</a></p>
        <p><span>{'Site' if fr else 'Website'}</span><a href="https://samuelballu.github.io">samuelballu.github.io</a></p>
      </div>

      <p>{e(closing)}</p>
    </div>

    <div class="sign">
      <p>{regards}</p>
      <p class="name">Samuel Ballu</p>
    </div>
  </main>"""
    page = re.sub(r"<main>.*</main>", lambda _: main, template, flags=re.S)
    return re.sub(r"<title>.*?</title>", f"<title>Samuel Ballu - Cover letter, {e(offer['entreprise'])}</title>", page, flags=re.S)


def print_pdf(html_path: Path, pdf_path: Path) -> int:
    """Chrome prints the page as the owner's own print script did. Returns the number of pages."""
    from playwright.sync_api import sync_playwright

    with sync_playwright() as pw:
        browser = pw.chromium.launch(channel="chrome", headless=True)
        page = browser.new_page()
        page.goto(html_path.resolve().as_uri(), wait_until="networkidle")
        page.pdf(path=str(pdf_path), prefer_css_page_size=True, print_background=True)
        browser.close()
    return len(re.findall(rb"/Type\s*/Page[^s]", pdf_path.read_bytes()))


def file_name(text: str) -> str:
    """"L'Occitane" -> "LOccitane", for Samuel_Ballu_Cover_Letter_<name>.pdf."""
    return re.sub(r"[^A-Za-z0-9]+", "", fold(text).title()) or "Offre"


def source_name(text: str) -> str:
    """"Air France-KLM" -> "air-france-klm", for the HTML source next to the PDFs."""
    return re.sub(r"[^a-z0-9]+", "-", fold(text).lower()).strip("-") or "offre"


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--dry-run", action="store_true", help="write the letters locally, store and send nothing")
    parser.add_argument("--ids", nargs="*", help="these offers only, even if they already have a letter")
    args = parser.parse_args(argv)

    started = time.monotonic()
    profile = load_profile(os.environ.get("RADAR_PROFILE", DEFAULT_PROFILE))
    settings = profile.get("letters", {})
    offers = radar.call("GET", "/api/offers")
    todo = [o for o in offers if o["id"] in args.ids] if args.ids else [o for o in offers if o["statut"] == "validee" and not o.get("lettre_id")]
    if not todo:
        log("aucune lettre à écrire : aucun appel au modèle")
        return 0

    system = SYSTEM + criteria_for_letters(Path(settings.get("criteria", CONFIG / "criteres.md")))
    template = Path(settings.get("template", CONFIG / "letter-template.html")).read_text(encoding="utf-8")
    out_dir = Path(settings.get("out_dir", CONFIG / "lettres"))
    if args.dry_run:
        out_dir = CONFIG / "lettres-essai"
    try:
        (out_dir / ".source").mkdir(parents=True, exist_ok=True)
        (out_dir / ".source" / ".write-test").write_text("ok")
        (out_dir / ".source" / ".write-test").unlink()
    except OSError:  # the Desktop folder can refuse a background job; keep the letters next to the profile
        out_dir = CONFIG / "lettres"
        (out_dir / ".source").mkdir(parents=True, exist_ok=True)
    today = date.today()
    done, problems, tokens = [], [], {"input": 0, "output": 0}

    for offer in todo:
        try:
            text = radar.call("GET", f"/api/postings/{offer['id']}", quiet=True)["text"]
        except radar.ApiError:
            from .browser import Reader
            with Reader() as reader:
                text = reader.offer_text(offer["id"])
            if not text:
                problems.append(f"{offer['entreprise']} : l'offre n'est plus en ligne, pas de lettre.")
                continue
        user = "OFFRE\n" + json.dumps({k: offer.get(k) for k in ("id", "titre", "entreprise", "ville", "pays", "pieces")}, ensure_ascii=False) + "\n\nTEXTE DE L'OFFRE\n" + text[:12000]
        try:
            letter, usage = ask_claude(settings, system, user)
            if broken_rules(letter):
                letter, usage2 = ask_claude(settings, system, user + "\n\nN'utilise pas : " + ", ".join(broken_rules(letter)))
                usage = {k: usage.get(k, 0) + usage2.get(k, 0) for k in set(usage) | set(usage2) if isinstance(usage.get(k, 0), int)}
        except Exception as err:
            problems.append(f"{offer['entreprise']} : la lettre n'a pas pu être écrite ({err}).")
            continue
        tokens["input"] += usage.get("input_tokens", 0) + usage.get("cache_creation_input_tokens", 0) + usage.get("cache_read_input_tokens", 0)
        tokens["output"] += usage.get("output_tokens", 0)

        name = file_name(letter["destinataire"].split(" via ")[0])
        html_path = out_dir / ".source" / f"{source_name(offer['entreprise'])}-{source_name(offer['ville'])}.html"
        pdf_path = out_dir / f"Samuel_Ballu_Cover_Letter_{name}.pdf"
        html_path.write_text(render(template, offer, letter, today), encoding="utf-8")
        pages = print_pdf(html_path, pdf_path)
        if pages != 1:
            problems.append(f"{offer['entreprise']} : la lettre fait {pages} pages, à raccourcir.")
        log(f"{offer['id']} {offer['entreprise']} : lettre {letter['langue']}, {pages} page(s), {pdf_path.name}")

        if not args.dry_run:
            stored = radar.call("POST", "/api/files?name=" + pdf_path.name, raw=pdf_path.read_bytes())
            patch = {"lettre_id": stored["id"], "lettre_prete_le": today.isoformat()}
            if letter.get("complements"):
                patch["complements"] = letter["complements"]
            radar.call("PATCH", f"/api/offers/{offer['id']}", patch)
        done.append(offer)

    log(f"tokens Claude : {tokens['input']} en entrée, {tokens['output']} en sortie")
    if (done or problems) and not args.dry_run:  # a failure is reported too, never silent
        n = len(done)
        subject = f"VIE · {n} lettre{'s' if n > 1 else ''} prête{'s' if n > 1 else ''}" if n else "VIE · lettres : à vérifier"
        lines = [f"{o['titre']} · {o['entreprise']} · {o['ville']} · CV {'sobre' if o.get('cv_conseille') == 'sobre' else 'Dune'} · {o['lien']}" for o in done]
        app = profile["app_url"]
        intro = f"{subject}. Chaque lettre s'ouvre dans ton radar : {app}" if n else f"Aucune lettre n'a pu être faite. Ton radar : {app}"
        text_body = "\n".join([intro, ""] + lines + (["", "À signaler : " + " ".join(problems)] if problems else []))
        html_body = "<div style=\"font-family:-apple-system,Segoe UI,sans-serif;font-size:14px;line-height:1.45\">" + \
            f"<p>{html.escape(subject)}. Chaque lettre s'ouvre dans <a href=\"{app}\">ton radar</a>.</p>" + \
            "".join(f"<p>{html.escape(line)}</p>" for line in lines) + \
            (f"<p style=\"color:#7d2412\">À signaler : {html.escape(' '.join(problems))}</p>" if problems else "") + "</div>"
        sent = mailer.send(profile["mail_to"], profile["mail_to"], subject, text_body, html_body)
        log("mail envoyé" if sent else "mail non envoyé : mot de passe Gmail absent du trousseau")
    for p in problems:
        log("problème : " + p)
    log(f"terminé en {round(time.monotonic() - started)} s : {len(done)} lettre(s)")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
