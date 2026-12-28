export function inferArea(name, url) {
  const s = (name + " " + url).toLowerCase();
  if (s.includes("sicilia") || s.includes("irfis") || s.includes("ctrgsr")) return "Sicilia";
  if (s.includes("veneto") || s.includes("vi.camcom")) return "Veneto";
  if (s.includes("lombardia") || s.includes("milomb")) return "Lombardia";
  return "Nazionale";
}

export function inferCategory(title, href) {
  const s = (title + " " + href).toLowerCase();
  if (s.includes("faq") || s.includes("domande frequenti")) return "FAQ";
  if (s.includes("modul") || s.includes("allegat") || s.includes("schema") || s.includes("domanda")) return "Modulistica";
  if (s.includes("prorog") || s.includes("differiment") || s.includes("nuova scadenza")) return "Proroga";
  if (s.includes("graduatori") || s.includes("decreto") || s.includes("ddg") || s.includes("esit")) return "Decreto / Graduatoria";
  return "Nuovo bando";
}

export function escapeHtml(str) {
  return str
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;");
}

export function buildItems(sites, state) {
  const siteMap = new Map(sites.map(s => [s.url, s.name]));
  const items = [];

  for (const [sourceUrl, payload] of Object.entries(state)) {
    const ente = siteMap.get(sourceUrl) || sourceUrl;
    const area = inferArea(ente, sourceUrl);
    const links = payload && payload.links ? payload.links : {};

    for (const [href, title] of Object.entries(links)) {
      const category = inferCategory(title, href);
      items.push({ ente, area, category, sourceUrl, href, title });
    }
  }

  return items.sort((a, b) => a.ente.localeCompare(b.ente) || a.title.localeCompare(b.title));
}

export function filterItems(items, { query = "", area = "", ente = "", category = "" } = {}) {
  const q = query.trim().toLowerCase();

  return items.filter(item => {
    if (area && item.area !== area) return false;
    if (ente && item.ente !== ente) return false;
    if (category && item.category !== category) return false;
    if (q) {
      const hay = (item.title + " " + item.ente + " " + item.area + " " + item.category + " " + item.href).toLowerCase();
      if (!hay.includes(q)) return false;
    }
    return true;
  });
}
