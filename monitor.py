import json
import os
import re
import smtplib
import hashlib
from concurrent.futures import ThreadPoolExecutor
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
from urllib.parse import parse_qsl, unquote, urlencode, urljoin, urlparse, urlunparse
import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry
from bs4 import BeautifulSoup

SITES_FILE = "sites.json"
STATE_FILE = "state.json"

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


def send_email(subject: str, html_body: str):
    smtp_host = os.environ["SMTP_HOST"]
    smtp_port = int(os.environ.get("SMTP_PORT", "465"))
    smtp_user = os.environ["SMTP_USER"]
    smtp_pass = os.environ["SMTP_PASS"]
    mail_to = os.environ["MAIL_TO"]

    msg = MIMEMultipart("alternative")
    msg["Subject"] = subject
    msg["From"] = smtp_user
    msg["To"] = mail_to
    msg.attach(MIMEText(html_body, "html"))

    with smtplib.SMTP_SSL(smtp_host, smtp_port) as server:
        server.login(smtp_user, smtp_pass)
        server.sendmail(smtp_user, mail_to, msg.as_string())


def main():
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

    sections = []
    for u in updates:
        if "error" in u:
            sections.append(
                f"<h3>⚠️ {u['name']}</h3>"
                f"<p>Errore nel controllo di <a href='{u['url']}'>{u['url']}</a>: {u['error']}</p>"
            )
        else:
            li = "".join(
                f"<li><a href='{href}'>{title}</a></li>"
                for href, title in u["new_links"]
            )
            sections.append(
                f"<h3>📌 {u['name']} ({len(u['new_links'])} novità)</h3>"
                f"<p><small>Fonte: <a href='{u['url']}'>{u['url']}</a></small></p>"
                f"<ul>{li}</ul>"
            )

    html = (
        "<h2>Aggiornamento quotidiano Bandi & Finanziamenti</h2>"
        + "".join(sections)
    )
    send_email("Aggiornamento Bandi & Finanziamenti", html)
    print(f"Email inviata con {len(updates)} portali aggiornati.")


if __name__ == "__main__":
    main()