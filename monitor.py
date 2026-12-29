import html
import json
import os
import re
import smtplib
import sys
import hashlib
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
from pathlib import Path
from string import Template
from urllib.parse import parse_qsl, unquote, urlencode, urljoin, urlparse, urlunparse
import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry
from bs4 import BeautifulSoup

SITES_FILE = "sites.json"
STATE_FILE = "state.json"
EMAIL_TEMPLATE_FILE = Path(__file__).with_name("email_template.html")
DASHBOARD_URL = os.environ.get("DASHBOARD_URL", "https://pixel81-jpg.github.io/Monitoraggio-bandi/")

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/128.0.0.0 Safari/537.36"
    )
}

KEYWORDS = [
    "bando", "bandi", "avviso", "avvisi", "contribut", "finanziament",
    "voucher", "incentiv", "faq", "modulistic", "proroga", "decreto",
    "graduatoria", "sportello", "agevolaz", "pnrr", "fesr"
]

FONDO_PERDUTO_KEYWORDS = (
    "fondo perduto",
    "fondo-perduto",
    "conto capitale",
    "conto impianti",
    "conto esercizio",
    "sovvenzion",
    "voucher",
    "contributo diretto",
    "contributi diretti",
    "contributo straordinario",
    "contributi straordinari",
)

NON_HTML_EXTENSIONS = (
    ".pdf", ".zip", ".rar", ".doc", ".docx",
    ".xls", ".xlsx", ".ppt", ".pptx", ".jpg", ".jpeg", ".png",
)

GENERIC_CTAS = {
    "leggi di più", "leggi di piu", "scopri di più", "scopri di piu",
    "approfondisci", "vai al bando", "vai all'articolo", "vai all’articolo",
    "leggi tutto", "leggi avviso", "dettagli", "maggiori informazioni",
    "accedi a tutte le info", "vai alla scheda", "consulta", "apri"
}

NOISE_TEXT_PREFIXES = (
    "vai al contenuto", "salta al contenuto", "vai al menu",
    "vai al pie di pagina", "vai al piè di pagina", "rimuovi filtri",
    "registrati ora", "ricerca avanzata", "scadenzario"
)

NOISE_PATH_SEGMENTS = {
    "registrazione", "login", "accedi", "ricerca", "scadenzario", "search"
}

TRACKING_PARAMS = {"fbclid", "gclid", "mc_cid", "mc_eid"}


def build_session() -> requests.Session:
    session = requests.Session()
    session.headers.update(HEADERS)
    retry = Retry(
        total=3,
        backoff_factor=1,
        status_forcelist=[429, 500, 502, 503, 504],
        allowed_methods=["GET"],
    )
    adapter = HTTPAdapter(max_retries=retry)
    session.mount("http://", adapter)
    session.mount("https://", adapter)
    return session


def normalize_url(url: str) -> str:
    parsed = urlparse(url)
    path = re.sub(r"%2[eE]", ".", parsed.path)
    filtered_query = [
        (k, v)
        for k, v in parse_qsl(parsed.query, keep_blank_values=True)
        if not k.lower().startswith("utm_") and k.lower() not in TRACKING_PARAMS
    ]
    query = urlencode(filtered_query, doseq=True)
    return urlunparse((parsed.scheme, parsed.netloc, path, parsed.params, query, ""))


def _clean_cta(text: str) -> str:
    cleaned = re.sub(r"[→›»>]+$", "", text).strip().lower()
    return re.sub(r"\s+", " ", cleaned)


def is_generic_cta(text: str) -> bool:
    return _clean_cta(text) in GENERIC_CTAS


def title_from_slug(url: str) -> str:
    path = unquote(urlparse(url).path).strip("/")
    if not path:
        return ""
    segment = path.split("/")[-1]
    segment = re.sub(r"\.(html?|php|aspx?|pdf)$", "", segment, flags=re.IGNORECASE)
    words = re.sub(r"[-_]+", " ", segment).strip()
    words = re.sub(r"\s+", " ", words)
    if not words:
        return ""
    return words[0].upper() + words[1:]


def _resolve_link_title(a_tag, raw_text: str, href: str) -> str:
    if not is_generic_cta(raw_text):
        return raw_text

    # Prova prima attributi espliciti sul tag <a>
    for attr in ("aria-label", "title"):
        val = a_tag.get(attr)
        if val:
            candidate = re.sub(r"\s+", " ", val).strip()
            if len(candidate) >= 12 and not is_generic_cta(candidate):
                return candidate

    # Risali al contenitore card/articolo per trovare un titolo descrittivo
    container = a_tag.find_parent(["article", "li", "div", "section"])
    if container is not None:
        heading = container.find(["h1", "h2", "h3", "h4", "h5"])
        if heading is not None:
            candidate = re.sub(r"\s+", " ", heading.get_text(" ", strip=True))
            if len(candidate) >= 8 and not is_generic_cta(candidate):
                return candidate

    # Fallback: ricava un titolo leggibile dallo slug dell'URL
    slug_title = title_from_slug(href)
    return slug_title if len(slug_title) >= 8 else raw_text


def is_noise_link(text: str, href: str, page_url: str) -> bool:
    norm_href = normalize_url(href)
    norm_page = normalize_url(page_url)
    if norm_href.rstrip("/") == norm_page.rstrip("/"):
        return True

    low_text = text.strip().lower()
    if any(low_text.startswith(prefix) for prefix in NOISE_TEXT_PREFIXES):
        return True

    path_parts = [p.lower() for p in urlparse(norm_href).path.strip("/").split("/") if p]
    if path_parts and path_parts[-1] in NOISE_PATH_SEGMENTS:
        return True

    return False


def parse_page_items(html: str, url: str) -> dict:
    soup = BeautifulSoup(html, "html.parser")

    # Rimuove parti rumorose (menu, footer, script)
    for tag in soup(["script", "style", "noscript", "footer", "header", "nav"]):
        tag.decompose()

    items = {}
    for a in soup.find_all("a", href=True):
        raw_text = re.sub(r"\s+", " ", a.get_text(" ", strip=True))
        if not raw_text:
            continue

        joined = urljoin(url, a["href"])
        if not joined.startswith("http"):
            continue

        href = normalize_url(joined)
        if is_noise_link(raw_text, href, url):
            continue

        title = _resolve_link_title(a, raw_text, href)
        if len(title) < 12:
            continue

        parsed_href = urlparse(href)
        path_and_query = (parsed_href.path + " " + parsed_href.query).lower()
        low = title.lower() + " " + path_and_query
        if any(k in low for k in KEYWORDS):
            items[href] = title[:180]

    # Hash di fallback per pagine dove cambia solo il testo senza nuovi link
    clean_text = re.sub(r"\s+", " ", soup.get_text(" ", strip=True))
    text_hash = hashlib.sha256(clean_text[:15000].encode("utf-8")).hexdigest()

    return {"links": items, "hash": text_hash}


def fetch_page_items(url: str, session: requests.Session | None = None) -> dict:
    client = session or build_session()
    resp = client.get(url, timeout=25)
    resp.raise_for_status()
    return parse_page_items(resp.text, url)


def check_sites(sites: list, old_state: dict, fetcher=fetch_page_items, max_workers: int = 4):
    def _check_one(site):
        name = site["name"]
        url = site["url"]
        try:
            current = fetcher(url)
            return name, url, current, None
        except Exception as e:
            return name, url, None, str(e)

    new_state = {}
    updates = []

    with ThreadPoolExecutor(max_workers=max_workers) as executor:
        results = list(executor.map(_check_one, sites))

    for name, url, current, error in results:
        if error is not None:
            if url in old_state:
                new_state[url] = old_state[url]
            updates.append({
                "name": name,
                "url": url,
                "error": error
            })
            continue

        new_state[url] = current

        # Prima esecuzione: salva lo stato senza mandare valanghe di link
        if url not in old_state:
            continue

        old_links = old_state[url].get("links", {})
        added_links = [
            (href, title) for href, title in current["links"].items()
            if href not in old_links
        ]

        if added_links:
            updates.append({
                "name": name,
                "url": url,
                "new_links": added_links[:25]
            })

    return new_state, updates


def is_fondo_perduto(title: str, href: str = "", page_text: str = "") -> bool:
    haystack = f"{title} {href} {page_text}".lower()
    return any(keyword in haystack for keyword in FONDO_PERDUTO_KEYWORDS)


def _extract_fondo_perduto_snippet(page_text: str, max_len: int = 180) -> str:
    clean = re.sub(r"\s+", " ", page_text).strip()
    if not clean:
        return ""
    low = clean.lower()
    for keyword in FONDO_PERDUTO_KEYWORDS:
        idx = low.find(keyword)
        if idx != -1:
            start = max(0, clean.rfind(".", 0, idx) + 1)
            end = clean.find(".", idx + len(keyword))
            snippet = clean[start:end + 1].strip() if end != -1 else clean[start:start + max_len].strip()
            if len(snippet) > max_len:
                snippet = snippet[: max_len - 1].rstrip() + "…"
            return snippet
    return ""


def _fetch_detail_html(url: str, session: requests.Session | None = None) -> str:
    client = session or build_session()
    resp = client.get(url, timeout=10)
    resp.raise_for_status()
    return resp.text


def enrich_updates_with_details(
    updates: list,
    detail_fetcher=None,
    session: requests.Session | None = None,
    max_links: int = 15,
) -> list:
    fetcher = detail_fetcher or (lambda u: _fetch_detail_html(u, session=session))
    enriched = []
    inspected = 0

    for u in updates:
        item = dict(u)
        if "error" in item:
            enriched.append(item)
            continue

        fp_urls = dict(item.get("fondo_perduto_urls", {}))
        for href, title in item.get("new_links", []):
            if is_fondo_perduto(title, href) or href in fp_urls:
                continue
            if inspected >= max_links:
                continue
            path_low = urlparse(href).path.lower()
            if any(path_low.endswith(ext) for ext in NON_HTML_EXTENSIONS):
                continue

            inspected += 1
            try:
                raw_html = fetcher(href)
                soup = BeautifulSoup(raw_html, "html.parser")
                for tag in soup(["script", "style", "noscript", "footer", "header", "nav"]):
                    tag.decompose()
                page_text = re.sub(r"\s+", " ", soup.get_text(" ", strip=True))
                if is_fondo_perduto("", "", page_text):
                    fp_urls[href] = _extract_fondo_perduto_snippet(page_text)
            except Exception:
                continue

        if fp_urls:
            item["fondo_perduto_urls"] = fp_urls
        enriched.append(item)

    return enriched


def _classify_link_category(title: str, href: str) -> str:
    s = f"{title} {href}".lower()
    if "faq" in s or "domande frequenti" in s:
        return "FAQ"
    if any(k in s for k in ("modul", "allegat", "schema", "domanda")):
        return "Modulistica"
    if any(k in s for k in ("prorog", "differiment", "nuova scadenza")):
        return "Proroga"
    if any(k in s for k in ("graduatori", "decreto", "ddg", "esit")):
        return "Decreto / Graduatoria"
    return "Nuovo bando"


def summarize_updates(updates: list) -> dict:
    updated_sites = [u for u in updates if "error" not in u]
    error_sites = [u for u in updates if "error" in u]

    total_new_links = sum(len(u.get("new_links", [])) for u in updated_sites)
    fondo_perduto_items = []
    category_counts = {}

    for u in updated_sites:
        fp_urls = u.get("fondo_perduto_urls", {})
        for href, title in u.get("new_links", []):
            cat = _classify_link_category(title, href)
            category_counts[cat] = category_counts.get(cat, 0) + 1

            if is_fondo_perduto(title, href) or href in fp_urls:
                fondo_perduto_items.append({
                    "site": u["name"],
                    "href": href,
                    "title": title,
                    "snippet": fp_urls.get(href, ""),
                })

    parts = []
    if total_new_links > 0:
        novita_lbl = "1 nuova voce" if total_new_links == 1 else f"{total_new_links} nuove voci"
        portali_lbl = "1 portale" if len(updated_sites) == 1 else f"{len(updated_sites)} portali"
        site_list = ", ".join(u["name"] for u in updated_sites[:4])
        if len(updated_sites) > 4:
            site_list += f" e altri {len(updated_sites) - 4}"
        parts.append(f"Rilevate {novita_lbl} su {portali_lbl} ({site_list}).")

        plural_map = {
            "Nuovo bando": ("nuovo bando", "nuovi bandi"),
            "Proroga": ("proroga", "proroghe"),
            "Decreto / Graduatoria": ("decreto / graduatoria", "decreti / graduatorie"),
            "FAQ": ("FAQ", "FAQ"),
            "Modulistica": ("modulistica", "documenti di modulistica"),
        }
        cat_parts = [
            f"{count} {plural_map.get(cat, (cat.lower(), cat.lower()))[0 if count == 1 else 1]}"
            for cat, count in category_counts.items()
        ]
        if cat_parts:
            parts.append("Tipologie principali: " + ", ".join(cat_parts) + ".")
    else:
        parts.append("Nessun nuovo bando o avviso rilevato nei portali raggiungibili.")

    if error_sites:
        err_lbl = "1 portale non è stato raggiungibile" if len(error_sites) == 1 else f"{len(error_sites)} portali non sono stati raggiungibili"
        parts.append(f"Attenzione: {err_lbl} durante il controllo odierno.")

    return {
        "updated_sites_count": len(updated_sites),
        "errors_count": len(error_sites),
        "total_new_links": total_new_links,
        "fondo_perduto_items": fondo_perduto_items,
        "category_counts": category_counts,
        "overview_text": " ".join(parts),
    }


def _render_summary_html(summary: dict) -> str:
    overview_html = html.escape(summary["overview_text"])
    fp_items = summary["fondo_perduto_items"]

    if fp_items:
        fp_count = len(fp_items)
        fp_header = (
            "Individuata 1 misura con possibile contributo a fondo perduto / voucher / sovvenzione:"
            if fp_count == 1
            else f"Individuate {fp_count} misure con possibile contributo a fondo perduto / voucher / sovvenzione:"
        )
        fp_rows = []
        for item in fp_items:
            snippet_html = ""
            if item["snippet"]:
                snippet_html = (
                    "<div style='font-size:12px;line-height:1.45;color:#065f46;margin-top:3px;'>"
                    f"&ldquo;{html.escape(item['snippet'])}&rdquo;</div>"
                )
            fp_rows.append(
                "<li style='margin:6px 0;'>"
                f"<strong style='color:#065f46;'>{html.escape(item['site'])}</strong>: "
                f"<a href='{html.escape(item['href'], quote=True)}' target='_blank' rel='noopener noreferrer' "
                "style='color:#047857;font-weight:600;text-decoration:underline;'>"
                f"{html.escape(item['title'])}</a>"
                f"{snippet_html}"
                "</li>"
            )
        fp_block = (
            "<table role='presentation' width='100%' cellspacing='0' cellpadding='0' border='0' "
            "style='margin-top:12px;background-color:#ecfdf5;border:1px solid #a7f3d0;border-left:4px solid #10b981;border-radius:6px;'>"
            "<tr><td style='padding:12px 14px;'>"
            "<div style='font-size:13px;font-weight:700;color:#065f46;margin-bottom:4px;'>"
            "&#11088; Focus Fondo Perduto</div>"
            f"<div style='font-size:13px;line-height:1.45;color:#064e3b;'>{fp_header}</div>"
            f"<ul style='margin:6px 0 0;padding-left:18px;font-size:13px;line-height:1.45;color:#064e3b;'>{''.join(fp_rows)}</ul>"
            "</td></tr></table>"
        )
    elif summary["total_new_links"] > 0:
        fp_block = (
            "<div style='margin-top:10px;padding:10px 12px;background-color:#f8fafc;border:1px solid #e5e7eb;"
            "border-radius:6px;font-size:12px;line-height:1.45;color:#4b5563;'>"
            "<strong>Focus Fondo Perduto:</strong> Nessuna delle novit&agrave; odierne menziona esplicitamente "
            "contributi a fondo perduto, voucher o sovvenzioni."
            "</div>"
        )
    else:
        fp_block = ""

    return (
        "<table role='presentation' width='100%' cellspacing='0' cellpadding='0' border='0' "
        "style='background-color:#f8fafc;border:1px solid #dbeafe;border-left:4px solid #0f4c81;border-radius:8px;'>"
        "<tr><td style='padding:14px 18px;'>"
        "<div style='font-size:14px;font-weight:700;color:#0f4c81;margin-bottom:6px;'>Sintesi delle novit&agrave;</div>"
        f"<div style='font-size:13px;line-height:1.55;color:#374151;'>{overview_html}</div>"
        f"{fp_block}"
        "</td></tr></table>"
    )


def render_email_text(
    updates: list,
    report_date: str | None = None,
    dashboard_url: str | None = None,
) -> str:
    date_label = report_date or datetime.now().strftime("%d/%m/%Y")
    dash_url = dashboard_url or DASHBOARD_URL
    summary = summarize_updates(updates)

    lines = [
        f"MONITORAGGIO BANDI & FINANZIAMENTI - {date_label}",
        "",
        "SINTESI DELLE NOVITÀ",
        summary["overview_text"],
        "",
    ]

    fp_items = summary["fondo_perduto_items"]
    if fp_items:
        lines.append("FOCUS FONDO PERDUTO")
        for item in fp_items:
            lines.append(f"- [{item['site']}] {item['title']} ({item['href']})")
            if item["snippet"]:
                lines.append(f"  Estratto: {item['snippet']}")
        lines.append("")
    elif summary["total_new_links"] > 0:
        lines.append("FOCUS FONDO PERDUTO")
        lines.append("Nessuna delle novità odierne menziona esplicitamente contributi a fondo perduto, voucher o sovvenzioni.")
        lines.append("")

    lines.append("DETTAGLIO PER PORTALE")
    for u in updates:
        if "error" in u:
            lines.append(f"* [ERRORE] {u['name']} ({u['url']}): {u['error']}")
        else:
            fp_urls = u.get("fondo_perduto_urls", {})
            lines.append(f"* {u['name']} ({u['url']})")
            for href, title in u["new_links"]:
                tag = " [FONDO PERDUTO]" if (is_fondo_perduto(title, href) or href in fp_urls) else ""
                lines.append(f"  - {title}{tag}: {href}")

    lines.extend(["", f"Dashboard completa: {dash_url}"])
    return "\n".join(lines)


def render_email_html(
    updates: list,
    report_date: str | None = None,
    dashboard_url: str | None = None,
) -> str:
    date_label = report_date or datetime.now().strftime("%d/%m/%Y")
    dash_url = dashboard_url or DASHBOARD_URL

    summary = summarize_updates(updates)
    updated_sites_count = summary["updated_sites_count"]
    errors_count = summary["errors_count"]
    total_new_links = summary["total_new_links"]
    summary_section = _render_summary_html(summary)

    sections = []
    for u in updates:
        safe_name = html.escape(u["name"])
        safe_url = html.escape(u["url"], quote=True)
        if "error" in u:
            safe_err = html.escape(u["error"])
            sections.append(
                "<table role='presentation' width='100%' cellspacing='0' cellpadding='0' border='0' "
                "style='margin-bottom:16px;background-color:#fffbeb;border:1px solid #fde68a;border-left:4px solid #d97706;border-radius:8px;'>"
                "<tr><td style='padding:14px 18px;'>"
                f"<div style='font-size:15px;font-weight:700;color:#92400e;margin-bottom:4px;'>&#9888;&#65039; {safe_name}</div>"
                f"<div style='font-size:13px;line-height:1.5;color:#78350f;'>Errore nel controllo di "
                f"<a href='{safe_url}' target='_blank' rel='noopener noreferrer' style='color:#92400e;text-decoration:underline;'>{safe_url}</a>: "
                f"{safe_err}</div>"
                "</td></tr></table>"
            )
        else:
            count = len(u["new_links"])
            count_label = "1 novit&agrave;" if count == 1 else f"{count} novit&agrave;"
            fp_urls = u.get("fondo_perduto_urls", {})
            rows_list = []
            for href, title in u["new_links"]:
                badge = ""
                if is_fondo_perduto(title, href) or href in fp_urls:
                    badge = (
                        " <span style='display:inline-block;background-color:#d1fae5;color:#065f46;"
                        "font-size:11px;font-weight:700;padding:2px 8px;border-radius:999px;vertical-align:middle;'>"
                        "Fondo perduto</span>"
                    )
                rows_list.append(
                    "<tr><td style='padding:8px 0;border-top:1px solid #f1f5f9;'>"
                    f"<a href='{html.escape(href, quote=True)}' target='_blank' rel='noopener noreferrer' "
                    "style='font-size:14px;line-height:1.45;font-weight:600;color:#0f4c81;text-decoration:none;'>"
                    f"{html.escape(title)}</a>{badge}"
                    "</td></tr>"
                )
            rows = "".join(rows_list)
            sections.append(
                "<table role='presentation' width='100%' cellspacing='0' cellpadding='0' border='0' "
                "style='margin-bottom:16px;background-color:#ffffff;border:1px solid #e5e7eb;border-radius:8px;'>"
                "<tr><td style='padding:16px 18px 12px;'>"
                "<table role='presentation' width='100%' cellspacing='0' cellpadding='0' border='0'><tr>"
                f"<td style='font-size:15px;font-weight:700;color:#1f2937;'>{safe_name}</td>"
                "<td align='right' style='white-space:nowrap;'>"
                f"<span style='display:inline-block;background-color:#e6eff8;color:#0f4c81;font-size:12px;font-weight:700;padding:3px 10px;border-radius:999px;'>{count_label}</span>"
                "</td></tr></table>"
                f"<div style='font-size:12px;color:#6b7280;margin:4px 0 10px;'>Fonte: "
                f"<a href='{safe_url}' target='_blank' rel='noopener noreferrer' style='color:#6b7280;text-decoration:underline;'>{safe_url}</a></div>"
                f"<table role='presentation' width='100%' cellspacing='0' cellpadding='0' border='0'>{rows}</table>"
                "</td></tr></table>"
            )

    template = Template(EMAIL_TEMPLATE_FILE.read_text(encoding="utf-8"))
    return template.safe_substitute(
        report_date=html.escape(date_label),
        updated_sites_count=str(updated_sites_count),
        total_new_links=str(total_new_links),
        errors_count=str(errors_count),
        summary_section=summary_section,
        sections="\n".join(sections),
        dashboard_url=html.escape(dash_url, quote=True),
    )


def send_email(subject: str, html_body: str, text_body: str | None = None):
    smtp_host = os.environ["SMTP_HOST"]
    smtp_port = int(os.environ.get("SMTP_PORT", "465"))
    smtp_user = os.environ["SMTP_USER"]
    smtp_pass = os.environ["SMTP_PASS"]
    mail_to = os.environ["MAIL_TO"]

    msg = MIMEMultipart("alternative")
    msg["Subject"] = subject
    msg["From"] = smtp_user
    msg["To"] = mail_to
    if text_body:
        msg.attach(MIMEText(text_body, "plain", "utf-8"))
    msg.attach(MIMEText(html_body, "html", "utf-8"))

    with smtplib.SMTP_SSL(smtp_host, smtp_port) as server:
        server.login(smtp_user, smtp_pass)
        server.sendmail(smtp_user, mail_to, msg.as_string())


def send_test_email(sender=send_email):
    sample_updates = [
        {
            "name": "IRFIS",
            "url": "https://www.irfis.it/",
            "new_links": [
                (
                    "https://www.irfis.it/finanziamenti-agevolati-e-contributi-a-fondo-perduto-per-la-realizzazione-di-investimenti/",
                    "Finanziamenti agevolati e contributi a fondo perduto per investimenti PMI",
                ),
            ],
            "fondo_perduto_urls": {
                "https://www.irfis.it/finanziamenti-agevolati-e-contributi-a-fondo-perduto-per-la-realizzazione-di-investimenti/": (
                    "La misura prevede un contributo a fondo perduto fino al 50% delle spese ammissibili."
                ),
            },
        },
        {
            "name": "Regione Siciliana - La Regione Informa",
            "url": "https://www.regione.sicilia.it/la-regione-informa",
            "new_links": [
                (
                    "https://www.regione.sicilia.it/la-regione-informa/bando-step-pubblicata-graduatoria-provvisoria-disponibili-315-milioni",
                    "Bando STEP: pubblicata graduatoria provvisoria, disponibili 315 milioni",
                ),
                (
                    "https://www.regione.sicilia.it/la-regione-informa/lavoro-piu-incentivi-alle-imprese-assumere-schifani-occupazione-stabile-qualificata",
                    "Lavoro, più incentivi alle imprese per assumere",
                ),
            ],
        },
        {
            "name": "Regione Lombardia - Sostegno alle imprese",
            "url": "https://www.regione.lombardia.it/attivita-produttive-imprese/sostegno-alle-imprese",
            "new_links": [
                (
                    "https://www.regione.lombardia.it/attivita-produttive-imprese/sostegno-alle-imprese/basket-bond-lombardia---proroga-dei-termini",
                    "Basket Bond Lombardia – Proroga dei termini",
                ),
            ],
        },
        {
            "name": "Portale di esempio (avviso errore)",
            "url": "https://www.euroinfosicilia.it/",
            "error": "Esempio di segnalazione errore temporaneo (ReadTimeout)",
        },
    ]
    email_html = render_email_html(sample_updates)
    email_text = render_email_text(sample_updates)
    sender("[TEST] Aggiornamento Bandi & Finanziamenti", email_html, text_body=email_text)
    print("Email di test inviata con successo.")


def main(argv=None):
    args = sys.argv[1:] if argv is None else argv
    if "--test-email" in args:
        send_test_email()
        return

    with open(SITES_FILE, "r", encoding="utf-8") as f:
        sites = json.load(f)

    if os.path.exists(STATE_FILE):
        with open(STATE_FILE, "r", encoding="utf-8") as f:
            old_state = json.load(f)
    else:
        old_state = {}

    session = build_session()
    new_state, updates = check_sites(
        sites,
        old_state,
        fetcher=lambda url: fetch_page_items(url, session=session),
    )

    with open(STATE_FILE, "w", encoding="utf-8") as f:
        json.dump(new_state, f, ensure_ascii=False, indent=2)

    if not updates:
        print("Nessuna novità rilevata oggi.")
        return

    updates = enrich_updates_with_details(updates, session=session)
    email_html = render_email_html(updates)
    email_text = render_email_text(updates)
    send_email("Aggiornamento Bandi & Finanziamenti", email_html, text_body=email_text)
    print(f"Email inviata con {len(updates)} portali aggiornati.")


if __name__ == "__main__":
    main()