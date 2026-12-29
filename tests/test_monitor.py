import json
from pathlib import Path
import unittest
import monitor


class TestMonitorScraping(unittest.TestCase):
    def test_normalize_url_strips_fragment_and_tracking_params(self):
        self.assertEqual(
            monitor.normalize_url("https://example.it/bando-2026#main"),
            "https://example.it/bando-2026",
        )
        self.assertEqual(
            monitor.normalize_url("https://example.it/archivio?id=188&utm_source=news&fbclid=123"),
            "https://example.it/archivio?id=188",
        )
        self.assertEqual(
            monitor.normalize_url("https://www.regione.sicilia.it/index%2Ephp/bandi"),
            "https://www.regione.sicilia.it/index.php/bandi",
        )

    def test_parse_page_items_preserves_spaces_between_nested_tags(self):
        html = """
        <html><body>
          <main>
            <a href="/notizie/net-zero-decreto">
              <span>24 Dicembre 2026</span><strong>Net Zero, Urso trasmette il decreto</strong>
            </a>
          </main>
        </body></html>
        """
        result = monitor.parse_page_items(html, "https://www.mimit.gov.it/it/")
        self.assertIn("https://www.mimit.gov.it/notizie/net-zero-decreto", result["links"])
        title = result["links"]["https://www.mimit.gov.it/notizie/net-zero-decreto"]
        self.assertEqual(title, "24 Dicembre 2026 Net Zero, Urso trasmette il decreto")

    def test_parse_page_items_resolves_generic_cta_from_card_heading_or_slug(self):
        html = """
        <html><body>
          <main>
            <article class="card">
              <h3>Bando STEP - Graduatoria provvisoria 315 milioni</h3>
              <a href="/la-regione-informa/bando-step-graduatoria">Leggi di più</a>
            </article>
            <div class="box">
              <a href="/bando-nuova-impresa-2026">Vai al bando</a>
            </div>
          </main>
        </body></html>
        """
        result = monitor.parse_page_items(html, "https://www.regione.sicilia.it/")
        self.assertEqual(
            result["links"]["https://www.regione.sicilia.it/la-regione-informa/bando-step-graduatoria"],
            "Bando STEP - Graduatoria provvisoria 315 milioni",
        )
        self.assertEqual(
            result["links"]["https://www.regione.sicilia.it/bando-nuova-impresa-2026"],
            "Bando nuova impresa 2026",
        )

    def test_parse_page_items_ignores_nav_fragments_and_utility_links(self):
        html = """
        <html><body>
          <nav>
            <a href="/incentivi-in-evidenza#main">Vai al contenuto principale</a>
            <a href="/Public/Registrazione">REGISTRATI ORA</a>
          </nav>
          <main>
            <a href="/incentivi-in-evidenza#footer">Vai al pie di pagina</a>
            <a href="https://bandi.regione.veneto.it/Public/Ricerca">RICERCA AVANZATA</a>
            <a href="https://bandi.regione.veneto.it/Public/Scadenzario">SCADENZARIO</a>
            <a href="/incentivi-in-evidenza">RIMUOVI FILTRI</a>
            <a href="/incentivi/voucher-digitale-2026">Voucher digitale 2026 per PMI</a>
          </main>
        </body></html>
        """
        result = monitor.parse_page_items(
            html, "https://www.mimit.gov.it/incentivi-in-evidenza"
        )
        self.assertEqual(
            list(result["links"].keys()),
            ["https://www.mimit.gov.it/incentivi/voucher-digitale-2026"],
        )

    def test_check_sites_preserves_old_state_on_error_and_detects_new_links(self):
        sites = [
            {"name": "Portale OK", "url": "https://ok.example.it/"},
            {"name": "Portale Down", "url": "https://down.example.it/"},
        ]
        old_state = {
            "https://ok.example.it/": {
                "links": {"https://ok.example.it/bando-1": "Bando 1"},
                "hash": "oldhash1",
            },
            "https://down.example.it/": {
                "links": {"https://down.example.it/bando-esistente": "Bando esistente"},
                "hash": "oldhash2",
            },
        }

        def fake_fetcher(url):
            if "down" in url:
                raise RuntimeError("Timeout")
            return {
                "links": {
                    "https://ok.example.it/bando-1": "Bando 1",
                    "https://ok.example.it/bando-2": "Bando 2",
                },
                "hash": "newhash1",
            }

        new_state, updates = monitor.check_sites(sites, old_state, fetcher=fake_fetcher, max_workers=2)

        # Il sito in errore conserva il vecchio stato invece di sparire da state.json
        self.assertEqual(new_state["https://down.example.it/"], old_state["https://down.example.it/"])
        # Il sito OK rileva il nuovo link
        self.assertEqual(len(updates), 2)
        self.assertEqual(updates[0]["name"], "Portale OK")
        self.assertEqual(updates[0]["new_links"], [("https://ok.example.it/bando-2", "Bando 2")])
        self.assertEqual(updates[1]["name"], "Portale Down")
        self.assertIn("Timeout", updates[1]["error"])


class TestEmailTemplate(unittest.TestCase):
    def test_render_email_html_renders_updates_errors_summary_and_escapes_html(self):
        updates = [
            {
                "name": "Regione Siciliana <Test>",
                "url": "https://www.regione.sicilia.it/",
                "new_links": [
                    ("https://www.regione.sicilia.it/bando-1", "Bando FESR & Innovazione 2026"),
                    ("https://www.regione.sicilia.it/proroga-1", "Proroga termini domanda"),
                ],
            },
            {
                "name": "Portale Offline",
                "url": "https://offline.example.it/",
                "error": "Timeout <504>",
            },
        ]

        html_out = monitor.render_email_html(
            updates,
            report_date="28/12/2026",
            dashboard_url="https://pixel81-jpg.github.io/Monitoraggio-bandi/",
        )

        self.assertIn("<!DOCTYPE html>", html_out)
        self.assertIn("28/12/2026", html_out)
        self.assertIn("Regione Siciliana &lt;Test&gt;", html_out)
        self.assertIn("Bando FESR &amp; Innovazione 2026", html_out)
        self.assertIn("https://www.regione.sicilia.it/bando-1", html_out)
        self.assertIn("Portale Offline", html_out)
        self.assertIn("Timeout &lt;504&gt;", html_out)
        self.assertIn("https://pixel81-jpg.github.io/Monitoraggio-bandi/", html_out)

    def test_send_test_email_calls_sender_with_rendered_template(self):
        sent = []

        def fake_sender(subject, body, text_body=None):
            sent.append((subject, body, text_body))

        monitor.send_test_email(sender=fake_sender)

        self.assertEqual(len(sent), 1)
        subject, body, text_body = sent[0]
        self.assertIn("[TEST]", subject)
        self.assertIn("<!DOCTYPE html>", body)
        self.assertIn("Monitoraggio Bandi", body)
        self.assertIn("Sintesi delle novit", body)
        self.assertIn("Fondo perduto", body)
        self.assertIsNotNone(text_body)
        self.assertIn("FOCUS FONDO PERDUTO", text_body)

    def test_is_fondo_perduto_identifies_grants_and_ignores_unrelated_items(self):
        self.assertTrue(
            monitor.is_fondo_perduto(
                "Contributi a fondo perduto per PMI siciliane",
                "https://www.irfis.it/contributi-pmi",
            )
        )
        self.assertTrue(
            monitor.is_fondo_perduto(
                "Voucher Cloud & Cybersecurity",
                "https://www.mimit.gov.it/it/incentivi/voucher-cloud",
            )
        )
        self.assertTrue(
            monitor.is_fondo_perduto(
                "Avviso pubblico sovvenzione diretta imprese",
                "https://example.it/avviso",
            )
        )
        self.assertTrue(
            monitor.is_fondo_perduto(
                "Bando STEP Sicilia",
                "https://example.it/step",
                page_text="La misura prevede un contributo in conto capitale fino al 50% a fondo perduto.",
            )
        )
        self.assertFalse(
            monitor.is_fondo_perduto(
                "Proroga termini presentazione domanda",
                "https://example.it/proroga-termini",
            )
        )

    def test_render_email_html_includes_text_summary_and_fondo_perduto_focus(self):
        updates = [
            {
                "name": "IRFIS",
                "url": "https://www.irfis.it/",
                "new_links": [
                    (
                        "https://www.irfis.it/bando-fondo-perduto-pmi",
                        "Contributi a fondo perduto per investimenti PMI",
                    ),
                    (
                        "https://www.irfis.it/proroga-scadenza",
                        "Proroga scadenza presentazione domande",
                    ),
                ],
            }
        ]

        html_out = monitor.render_email_html(updates, report_date="29/12/2026")
        self.assertIn("Sintesi delle novit", html_out)
        self.assertIn("Focus Fondo Perduto", html_out)
        self.assertIn("Contributi a fondo perduto per investimenti PMI", html_out)
        self.assertIn("Fondo perduto", html_out)

        text_out = monitor.render_email_text(updates, report_date="29/12/2026")
        self.assertIn("SINTESI DELLE NOVITÀ", text_out)
        self.assertIn("FOCUS FONDO PERDUTO", text_out)
        self.assertIn("Contributi a fondo perduto per investimenti PMI", text_out)

    def test_render_email_html_notes_when_no_fondo_perduto_measures_found(self):
        updates = [
            {
                "name": "Regione Lombardia",
                "url": "https://www.regione.lombardia.it/",
                "new_links": [
                    (
                        "https://www.regione.lombardia.it/proroga-termini",
                        "Proroga dei termini di presentazione",
                    ),
                ],
            }
        ]

        html_out = monitor.render_email_html(updates, report_date="29/12/2026")
        self.assertIn("Sintesi delle novit", html_out)
        self.assertIn("Nessuna delle novit", html_out)

    def test_enrich_updates_detects_fondo_perduto_from_detail_page_and_handles_errors(self):
        updates = [
            {
                "name": "EuroInfoSicilia",
                "url": "https://www.euroinfosicilia.it/",
                "new_links": [
                    ("https://www.euroinfosicilia.it/bando-innovazione", "Bando Innovazione Imprese 2026"),
                    ("https://www.euroinfosicilia.it/errore-pagina", "Avviso Pubblico Trasporti"),
                ],
            }
        ]

        def fake_detail_fetcher(url):
            if "errore" in url:
                raise RuntimeError("Timeout")
            return "<html><body><p>L'avviso concede un contributo a fondo perduto pari al 60% delle spese ammissibili.</p></body></html>"

        enriched = monitor.enrich_updates_with_details(updates, detail_fetcher=fake_detail_fetcher)
        fp_urls = enriched[0].get("fondo_perduto_urls", {})
        self.assertIn("https://www.euroinfosicilia.it/bando-innovazione", fp_urls)
        self.assertNotIn("https://www.euroinfosicilia.it/errore-pagina", fp_urls)
        self.assertIn("fondo perduto", fp_urls["https://www.euroinfosicilia.it/bando-innovazione"].lower())


class TestSitesConfig(unittest.TestCase):
    def test_sites_json_contains_valid_unique_entries_and_euroinfosicilia(self):
        sites_path = Path(__file__).resolve().parent.parent / monitor.SITES_FILE
        sites = json.loads(sites_path.read_text(encoding="utf-8"))

        self.assertIsInstance(sites, list)
        urls = [s["url"] for s in sites]
        self.assertEqual(len(urls), len(set(urls)), "URL duplicati in sites.json")
        for site in sites:
            self.assertTrue(site.get("name", "").strip())
            self.assertTrue(site.get("url", "").startswith(("http://", "https://")))

        self.assertIn(
            {"name": "EuroInfoSicilia", "url": "https://www.euroinfosicilia.it/"},
            sites,
        )


if __name__ == "__main__":
    unittest.main()
