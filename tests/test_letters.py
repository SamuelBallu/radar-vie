"""The letter's fixed parts are code: check them without a model or a browser."""

from datetime import date

from collector.letters import broken_rules, criteria_for_letters, file_name, render, source_name

TEMPLATE = "<html><head><title>x</title></head><body><header>Letterhead</header><main>old</main></body></html>"
OFFER = {"id": "248946", "entreprise": "VINCI Energies", "ville": "Auckland"}
LETTER = {"langue": "en", "destinataire": "VINCI Energies APAC", "poste": "AI Lead",
          "paragraphes": ["I'm applying for the AI Lead V.I.E. in Auckland.", "I build <LLM> tools."]}


def test_render_keeps_the_letterhead_and_fills_the_rest():
    page = render(TEMPLATE, OFFER, LETTER, date(2026, 11, 30))
    assert "<header>Letterhead</header>" in page and "old" not in page
    assert "<title>Samuel Ballu - Cover letter, VINCI Energies</title>" in page
    assert "To VINCI Energies APAC" in page and "Toulouse, November 30, 2026" in page
    assert "AI Lead, Auckland (ref. VIE248946)" in page
    assert "Hello," in page and "Best regards," in page and "github.com/SamuelBallu" in page
    assert "I build &lt;LLM&gt; tools." in page  # the model's text is escaped


def test_french_letters_get_french_fixed_parts():
    page = render(TEMPLATE, OFFER, LETTER | {"langue": "fr"}, date(2026, 11, 30))
    assert "Bonjour," in page and "Toulouse, le 30 novembre 2026" in page and "Bien cordialement," in page


def test_the_owners_banned_words_are_caught():
    assert broken_rules({"paragraphes": ["I'm passionate about the chatbot — really."]}) == ["chatbot", "passionate", "—"]
    assert broken_rules(LETTER) == []


def test_only_the_sections_a_letter_needs_are_sent(tmp_path):
    criteria = tmp_path / "criteres.md"
    criteria.write_text("# Titre\n## Profil\nA\n## Où chercher\nB\n## Compétences : liste\nC\n## Lettres de motivation\nD\n")
    assert criteria_for_letters(criteria) == "## Profil\nA\n## Compétences : liste\nC\n## Lettres de motivation\nD"


def test_file_names():
    assert file_name("L'Occitane") == "LOccitane" and source_name("Air France-KLM") == "air-france-klm"
