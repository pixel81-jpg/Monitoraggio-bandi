import json
import os
import re
import smtplib
import hashlib
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
from urllib.parse import urljoin
import requests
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

def fetch_page_items(url: str):
    resp = requests.get(url, headers=HEADERS, timeout=25)
    resp.raise_for_status()
    soup = BeautifulSoup(resp.text, "html.parser")

    # Rimuove parti rumorose (menu, footer, script)
    for tag in soup(["script", "style", "noscript", "footer", "header"]):
        tag.decompose()

    items = {}
    for a in soup.find_all("a", href=True):
        text = re.sub(r"\s+", " ", a.get_text(strip=True))
        if len(text) < 12:
            continue
        href = urljoin(url, a["href"])
        if not href.startswith("http"):
            continue
        low = (text + " " + href).lower()
        if any(k in low for k in KEYWORDS):
            items[href] = text[:180]

    # Hash di fallback per pagine dove cambia solo il testo senza nuovi link
    clean_text = re.sub(r"\s+", " ", soup.get_text(" ", strip=True))
    text_hash = hashlib.sha256(clean_text[:15000].encode("utf-8")).hexdigest()

    return {"links": items, "hash": text_hash}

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

    new_state = {}
    updates = []

    for site in sites:
        name = site["name"]
        url = site["url"]
        try:
            current = fetch_page_items(url)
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
        except Exception as e:
            updates.append({
                "name": name,
                "url": url,
                "error": str(e)
            })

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