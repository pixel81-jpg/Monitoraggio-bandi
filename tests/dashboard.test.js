import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";
import {
  inferArea,
  inferCategory,
  escapeHtml,
  buildItems,
  filterItems
} from "../dashboard.js";

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const rootDir = path.resolve(__dirname, "..");

test("inferArea classifica correttamente Sicilia, Veneto, Lombardia e Nazionale", () => {
  assert.equal(inferArea("Regione Siciliana - Home", "https://www.regione.sicilia.it/"), "Sicilia");
  assert.equal(inferArea("IRFIS", "https://www.irfis.it/"), "Sicilia");
  assert.equal(inferArea("Camera di Commercio del Sud Est Sicilia", "https://ctrgsr.camcom.gov.it/"), "Sicilia");
  assert.equal(inferArea("EuroInfoSicilia", "https://www.euroinfosicilia.it/"), "Sicilia");
  assert.equal(inferArea("Camera di Commercio di Vicenza - Bandi", "https://www.vi.camcom.it/"), "Veneto");
  assert.equal(inferArea("Regione Veneto - Bandi", "https://bandi.regione.veneto.it/"), "Veneto");
  assert.equal(inferArea("Camera di Commercio Milano", "https://www.milomb.camcom.it/"), "Lombardia");
  assert.equal(inferArea("Regione Lombardia", "https://www.regione.lombardia.it/"), "Lombardia");
  assert.equal(inferArea("MiMIT - Home", "https://www.mimit.gov.it/it/"), "Nazionale");
  assert.equal(inferArea("Invitalia", "https://www.invitalia.it/"), "Nazionale");
});

test("inferCategory classifica correttamente tutte le categorie previste", () => {
  assert.equal(inferCategory("FAQ - Domande frequenti sul bando", "https://example.it/info"), "FAQ");
  assert.equal(inferCategory("Bando digitale", "https://example.it/faq-impresa"), "FAQ");
  assert.equal(inferCategory("Scarica la modulistica e gli allegati", "https://example.it/doc"), "Modulistica");
  assert.equal(inferCategory("Schema di domanda", "https://example.it/doc"), "Modulistica");
  assert.equal(inferCategory("Proroga termini presentazione", "https://example.it/news"), "Proroga");
  assert.equal(inferCategory("Avviso nuova scadenza", "https://example.it/news"), "Proroga");
  assert.equal(inferCategory("Pubblicata graduatoria provvisoria", "https://example.it/step"), "Decreto / Graduatoria");
  assert.equal(inferCategory("DDG n. 123 approvazione esiti", "https://example.it/atto"), "Decreto / Graduatoria");
  assert.equal(inferCategory("Bando voucher digitali 2026", "https://example.it/voucher"), "Nuovo bando");
});

test("escapeHtml protegge i caratteri speciali HTML", () => {
  assert.equal(
    escapeHtml('<script>"test" & \'x\'</script>'),
    "&lt;script&gt;&quot;test&quot; &amp; 'x'&lt;/script&gt;"
  );
});

test("buildItems trasforma sites e state in lista ordinata e classificata", () => {
  const sites = [
    { name: "Ente B", url: "https://b.example.it" },
    { name: "Regione Siciliana", url: "https://www.regione.sicilia.it/" }
  ];
  const state = {
    "https://b.example.it": {
      links: {
        "https://b.example.it/faq": "FAQ bando",
        "https://b.example.it/bando": "Avviso pubblico"
      }
    },
    "https://www.regione.sicilia.it/": {
      links: {
        "https://www.regione.sicilia.it/proroga": "Proroga termini"
      }
    }
  };

  const items = buildItems(sites, state);
  assert.equal(items.length, 3);
  assert.equal(items[0].ente, "Ente B");
  assert.equal(items[0].title, "Avviso pubblico");
  assert.equal(items[0].category, "Nuovo bando");
  assert.equal(items[1].category, "FAQ");
  assert.equal(items[2].ente, "Regione Siciliana");
  assert.equal(items[2].area, "Sicilia");
  assert.equal(items[2].category, "Proroga");
});

test("filterItems combina ricerca testuale, area, ente e categoria attiva", () => {
  const items = [
    { ente: "IRFIS", area: "Sicilia", category: "FAQ", title: "FAQ Voucher", href: "https://irfis.it/faq" },
    { ente: "IRFIS", area: "Sicilia", category: "Nuovo bando", title: "Bando FESR", href: "https://irfis.it/fesr" },
    { ente: "MiMIT", area: "Nazionale", category: "FAQ", title: "FAQ Transizione 5.0", href: "https://mimit.gov.it/faq" }
  ];

  assert.equal(filterItems(items, { query: "", area: "", ente: "", category: "" }).length, 3);
  assert.equal(filterItems(items, { query: "", area: "Sicilia", ente: "", category: "" }).length, 2);
  assert.equal(filterItems(items, { query: "", area: "", ente: "", category: "FAQ" }).length, 2);
  assert.equal(filterItems(items, { query: "", area: "Sicilia", ente: "IRFIS", category: "FAQ" }).length, 1);
  assert.equal(filterItems(items, { query: "fesr", area: "", ente: "", category: "" }).length, 1);
  assert.equal(filterItems(items, { query: "faq", area: "Nazionale", ente: "", category: "FAQ" })[0].ente, "MiMIT");
});

test("index.html separa CSS e JS usando percorsi relativi compatibili con GitHub Pages", () => {
  const html = fs.readFileSync(path.join(rootDir, "index.html"), "utf8");
  assert.match(html, /<link\s+rel="stylesheet"\s+href="\.\/styles\.css"\s*\/?>/);
  assert.match(html, /<script\s+type="module"\s+src="\.\/app\.js"><\/script>/);
  assert.doesNotMatch(html, /<style>/);
  assert.doesNotMatch(html, /<script>[\s\S]*function\s+inferArea/);
  assert.equal(fs.existsSync(path.join(rootDir, "styles.css")), true);
  assert.equal(fs.existsSync(path.join(rootDir, "app.js")), true);
  assert.equal(fs.existsSync(path.join(rootDir, "dashboard.js")), true);
});
