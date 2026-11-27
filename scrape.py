import json
import os
import re
import requests
from bs4 import BeautifulSoup
from common import SITE

UA = {"User-Agent": "bellhaven-sync/1.0"}
LABELS = {"Address", "Care Offerings", "Administrator", "Phone"}


def get_soup(url):
    r = requests.get(url, headers=UA, timeout=30)
    r.raise_for_status()
    return BeautifulSoup(r.text, "html.parser")


def slugs_in(soup):
    out = []
    for a in soup.find_all("a", href=True):
        m = re.match(r"^(?:https?://[^/]+)?/communities/([^/?#]+)/?$", a["href"])
        if m:
            out.append(m.group(1))
    return out


def discover_slugs():
    slugs = []

    def add(lst):
        n = 0
        for s in lst:
            if s not in slugs:
                slugs.append(s)
                n += 1
        return n

    # Home page too: it links communities (like Findlay) that may be missing from the directory
    add(slugs_in(get_soup(SITE + "/")))
    for page in range(1, 30):
        if add(slugs_in(get_soup(f"{SITE}/communities?page={page}"))) == 0:
            break
    return slugs


def _is_stop(line):
    return line in LABELS or line.startswith("\u2190") or line.startswith("\u00a9")


def _section(lines, label):
    if label not in lines:
        return []
    i = lines.index(label) + 1
    out = []
    while i < len(lines) and not _is_stop(lines[i]):
        out.append(lines[i])
        i += 1
    return out


def parse_detail(slug):
    url = f"{SITE}/communities/{slug}"
    soup = get_soup(url)
    name = soup.find("h1").get_text(strip=True)
    lines = [l.strip() for l in soup.get_text("\n", strip=True).split("\n") if l.strip()]

    addr = ", ".join(_section(lines, "Address"))
    m = re.match(r"^(?P<street>.+?),\s*(?P<city>[^,]+),\s*(?P<state>[A-Z]{2})\s+(?P<zip>\d{5})", addr)
    if not m:
        raise ValueError(f"Could not parse address '{addr}' for {slug}")

    offers = []
    for l in _section(lines, "Care Offerings"):
        offers += [x.strip() for x in re.split(r"[;|\u2022]", l) if x.strip()]

    phone = " ".join(_section(lines, "Phone"))
    admin = " ".join(_section(lines, "Administrator"))
    return {
        "slug": slug, "name": name, "url": url,
        "street": m["street"].strip(), "city": m["city"].strip(),
        "state": m["state"], "zip": m["zip"],
        "care_offerings": offers, "phone": phone, "administrator": admin,
    }


def run():
    slugs = discover_slugs()
    locs, errors = [], []
    for s in slugs:
        try:
            locs.append(parse_detail(s))
        except Exception as e:
            errors.append(f"{s}: {e}")
    os.makedirs("out", exist_ok=True)
    with open("out/locations.json", "w", encoding="utf-8") as f:
        json.dump(locs, f, indent=2)
    print(f"Scraped {len(locs)} locations ({len(slugs)} links found).")
    for e in errors:
        print("  ERROR", e)
    if errors:
        raise SystemExit("Scrape had errors; fix before continuing.")
    return locs


if __name__ == "__main__":
    for l in run():
        print(f"  {l['name']:<50} {l['street']}, {l['city']}, {l['state']} {l['zip']}  {l['care_offerings']}")