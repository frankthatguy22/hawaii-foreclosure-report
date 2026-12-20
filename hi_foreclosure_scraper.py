#!/usr/bin/env python3
"""
Hawaii foreclosure notice scraper + weekly report.

Source: https://hawaiisclassifieds.com/category/legal-notices/foreclosures/

Outputs:
  output/foreclosures.csv      one row per notice
  output/foreclosure_report.md report grouped by city, sorted by auction date
  output/foreclosure_report.html same report as HTML (used for email)

Optional env vars:
  CITIES            comma list to keep, e.g. "Honolulu,Ewa Beach"  (blank = all)
  SMTP_USER         Gmail address that sends/receives the report
  SMTP_PASSWORD     Gmail App Password (not your normal password)
  REPORT_TO         recipient (defaults to SMTP_USER)
"""
import csv
import html
import os
import re
import smtplib
import time
from datetime import datetime, timedelta
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText

import requests
from bs4 import BeautifulSoup

BASE = "https://hawaiisclassifieds.com/category/legal-notices/foreclosures/"
HEADERS = {"User-Agent": "Mozilla/5.0 (personal foreclosure research script)"}
DELAY = 1.5
OUT = "output"
MONTHS = "January|February|March|April|May|June|July|August|September|October|November|December"
NOTICE_RE = re.compile(r"/(\d{4})/(\d{2})/(\d{2})/\d+-\d+/?$")
EMAIL_RE = r"[\w.+-]+@[\w-]+\.[\w.]+"
PHONE_RE = r"\(?\d{3}\)?[\s.-]?\d{3}[\s.-]\d{4}"
OAHU_CITIES = ["Honolulu", "Ewa Beach", "Kapolei", "Kailua", "Kaneohe", "Aiea", "Pearl City",
               "Waipahu", "Mililani", "Wahiawa", "Waianae", "Haleiwa", "Waimanalo", "Hauula",
               "Laie", "Kahuku", "Waialua", "Kaaawa"]


def get(url):
    r = requests.get(url, headers=HEADERS, timeout=30)
    r.raise_for_status()
    time.sleep(DELAY)
    return BeautifulSoup(r.text, "html.parser")


def list_notices():
    notices, seen_urls, page = [], set(), 1
    while True:
        url = BASE if page == 1 else f"{BASE}page/{page}/"
        try:
            soup = get(url)
        except requests.HTTPError:
            break
        found = 0
        for a in soup.select("a[href]"):
            href = a["href"].split("#")[0]
            m = NOTICE_RE.search(href)
            if m and href not in seen_urls:
                seen_urls.add(href)
                found += 1
                notices.append({"posted": f"{m[1]}-{m[2]}-{m[3]}", "url": href})
        if not found:
            break
        page += 1
    return notices


def search(pattern, text, group=1, flags=re.I):
    m = re.search(pattern, text, flags)
    return m.group(group).strip() if m else ""


def parse_notice(n):
    soup = get(n["url"])
    title = soup.find("h1")
    n = {**n, "title": title.get_text(" ", strip=True) if title else ""}
    body = soup.select_one("article, .entry-content, .post, main") or soup
    text = re.sub(r"\s+", " ", body.get_text(" ", strip=True))

    # Commissioner: use the LAST mention (the contact line at the end of the notice)
    hits = [m.start() for m in re.finditer(r"commissioner", text, re.I)]
    ci = hits[-1] if hits else -1
    comm_block = text[max(0, ci - 120): ci + 400] if ci >= 0 else ""
    near = text[max(0, ci - 80): ci + 80] if ci >= 0 else ""
    NAME = r"([A-Z][A-Za-z.'-]*\.?(?:\s+[A-Z][A-Za-z.'-]*\.?){1,4})"
    m = re.search(r"(?i:commissioner)\W{1,5}" + NAME, near) or re.search(NAME + r",?\s+(?i:commissioner)", near)
    comm_name = m.group(1).strip() if m else ""
    comm_name = re.sub(r"^(?:Contact|For Information Contact|Information|Please Contact)\s+", "", comm_name, flags=re.I)
    if comm_name.isupper():
        comm_name = comm_name.title()
    first_ci = hits[0] if hits else -1
    prop_text = text[:first_ci] if first_ci > 200 else text

    # Property address: find "City, HI 96xxx" and walk back to the street number
    cities = "|".join(OAHU_CITIES + [r"Hon\."])
    street = (r"\d[\d-]*[A-Z]?(?:-[A-Z])?\s+(?:[NSEW]\.\s+)?[A-Z][\w'.]*(?:\s+[A-Z][\w'.]*){0,3}?\s+"
              r"(?:Street|St|Avenue|Ave|Blvd|Boulevard|Road|Rd|Drive|Dr|Place|Pl|Loop|Way|Lane|Ln|Hwy|Highway)\b")
    address, city = "", ""
    for cm in re.finditer(rf"\b({cities})\s*,?\s*(?:HI|Hawaii)\.?,?\s*(\d{{4,5}})", prop_text, re.I):
        before = prop_text[max(0, cm.start() - 100): cm.start()]
        sm = list(re.finditer(street, before))
        if not sm:
            continue
        cand = (before[sm[-1].start():].strip(" ,") + ", " + cm.group(0).strip())
        if "Punchbowl" in cand:
            continue
        address = re.sub(r"\s+", " ", cand)
        city = "Honolulu" if cm.group(1).lower().startswith("hon") else cm.group(1)
        break
    if not city:
        city = next((c for c in OAHU_CITIES if re.search(rf"\b{c}\b", prop_text, re.I)), "Unknown")

    phones = list(dict.fromkeys(re.findall(PHONE_RE, comm_block)))
    emails = list(dict.fromkeys(e.rstrip(".") for e in re.findall(EMAIL_RE, comm_block or text)))

    # Auction date: dates followed closely by "noon"/"12:00"; take the latest (open houses come earlier)
    dates = re.findall(rf"((?:{MONTHS})\s+\d{{1,2}},\s+\d{{4}})(?=[^.]{{0,40}}?(?:noon|12:00))", text, re.I)
    if not dates:
        dates = re.findall(rf"(?:auction|sale)[^.]{{0,80}}?((?:{MONTHS})\s+\d{{1,2}},\s+\d{{4}})", text, re.I)
    auction = max(dates, key=to_date) if dates else ""

    bb = re.search(r"(\d+)\s*(?:bedroom|bdrm|bd|br)s?\W+(?:and\s*)?(\d+(?:\.\d)?)\s*(?:bath|ba)", text, re.I)
    pvd = re.search(r"([A-Z][^.;]{3,150}?),?\s+(?:Plaintiff,?\s+)?vs?\.\s+([^;]{3,150}?),?\s+(?:et al|Defendant)", text)

    rec = {
        **n,
        "city": city.title(),
        "address": address,
        "auction_date": auction,
        "beds": bb.group(1) if bb else "",
        "baths": bb.group(2) if bb else "",
        "plaintiff": pvd.group(1).strip() if pvd else "",
        "case_no": search(r"Civil\s+No\.?\s*([0-9A-Z][0-9A-Z-]+)", text),
        "commissioner": comm_name,
        "comm_phone": ", ".join(phones[:2]),
        "comm_email": ", ".join(emails[:1]),
        "postponed": "yes" if re.search(r"postpone", text, re.I) else "",
        "zillow": zillow_link(address),
    }
    if os.getenv("DEBUG"):
        print("----", n["url"], "\n", text[:2500])
    return rec


def zillow_link(address):
    if not address:
        return ""
    slug = re.sub(r"[^\w\s-]", "", address.replace("#", " "))
    slug = re.sub(r"\bHawaii\b", "HI", slug)
    slug = re.sub(r"\s+", "-", slug.strip())
    return f"https://www.zillow.com/homes/{slug}_rb/"


def to_date(s):
    try:
        return datetime.strptime(s, "%B %d, %Y")
    except (ValueError, TypeError):
        return datetime.max


def build_report(rows):
    new_cutoff = (datetime.now() - timedelta(days=7)).strftime("%Y-%m-%d")
    by_city = {}
    for r in sorted(rows, key=lambda r: to_date(r["auction_date"])):
        by_city.setdefault(r["city"], []).append(r)

    md = [f"# Hawaii Foreclosure Report – {datetime.now():%b %d, %Y}", f"{len(rows)} notices\n"]
    h = [f"<h2>Hawaii Foreclosure Report – {datetime.now():%b %d, %Y}</h2><p>{len(rows)} notices</p>"]
    for city in sorted(by_city, key=lambda c: -len(by_city[c])):
        items = by_city[city]
        md.append(f"## {city} ({len(items)})")
        h.append(f"<h3>{html.escape(city)} ({len(items)})</h3><ul>")
        for r in items:
            tag = "🆕 " if r["posted"] >= new_cutoff else ""
            pp = " (postponed sale)" if r["postponed"] else ""
            bb = f" ({r['beds']} bd/{r['baths']} ba)" if r["beds"] else ""
            head = f"{tag}{r['auction_date'] or 'Date not stated'}: {r['address'] or r['url']}{bb}{pp}"
            comm = f"Commissioner {r['commissioner'] or 'not stated'}, {r['comm_phone'] or 'no phone'}, {r['comm_email'] or 'no email'}"
            md.append(f"- **{head}**. {comm} · [Notice]({r['url']})" + (f" · [Zillow]({r['zillow']})" if r["zillow"] else ""))
            h.append(f"<li><b>{html.escape(head)}</b><br>{html.escape(comm)}<br>"
                     f"<a href='{r['url']}'>Notice</a>" + (f" · <a href='{r['zillow']}'>Zillow</a>" if r["zillow"] else "") + "</li>")
        h.append("</ul>")
    return "\n".join(md), "\n".join(h)


def send_email(subject, html_body):
    user, pw = os.getenv("SMTP_USER"), os.getenv("SMTP_PASSWORD")
    if not (user and pw):
        print("SMTP_USER/SMTP_PASSWORD not set - skipping email")
        return
    msg = MIMEMultipart("alternative")
    msg["Subject"], msg["From"], msg["To"] = subject, user, os.getenv("REPORT_TO") or user
    msg.attach(MIMEText(html_body, "html"))
    with smtplib.SMTP_SSL("smtp.gmail.com", 465) as s:
        s.login(user, pw)
        s.send_message(msg)
    print("Emailed report to", msg["To"])


def main():
    os.makedirs(OUT, exist_ok=True)
    notices = list_notices()
    print(f"Found {len(notices)} notices")
    rows = []
    for n in notices:
        try:
            rows.append(parse_notice(n))
        except Exception as e:
            print("  ERR", n["url"], e)

    cities = [c.strip().lower() for c in os.getenv("CITIES", "").split(",") if c.strip()]
    if cities:
        rows = [r for r in rows if r["city"].lower() in cities]
    if not rows:
        print("No matching notices")
        return

    with open(f"{OUT}/foreclosures.csv", "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
        w.writeheader()
        w.writerows(rows)
    md, html_body = build_report(rows)
    open(f"{OUT}/foreclosure_report.md", "w").write(md)
    open(f"{OUT}/foreclosure_report.html", "w").write(html_body)
    print(md)
    send_email(f"Hawaii Foreclosure Report – {datetime.now():%b %d, %Y}", html_body)


if __name__ == "__main__":
    main()
