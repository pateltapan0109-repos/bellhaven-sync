import os
import requests
from dotenv import load_dotenv

load_dotenv()
SITE = os.environ["SITE_URL"].rstrip("/")
API = os.environ["API_BASE"].rstrip("/")
HEADERS = {"Authorization": f"Bearer {os.environ['API_TOKEN']}"}


def api(method, path, **kw):
    return requests.request(method, API + path, headers=HEADERS, timeout=30, **kw)


def unwrap(j):
    if isinstance(j, dict) and "data" in j:
        return j["data"]
    return j


def get_account(account_id):
    r = api("GET", f"/accounts/{account_id}")
    r.raise_for_status()
    return unwrap(r.json())


def fetch_all_accounts():
    """Pull every account, trying several paging styles and de-duplicating."""
    found = {}

    def absorb(rows):
        new = 0
        for a in rows:
            if a["account_id"] not in found:
                found[a["account_id"]] = a
                new += 1
        return new

    params = {}
    r = None
    for limit in (500, 200, 100, 50, None):
        params = {} if limit is None else {"limit": limit}
        r = api("GET", "/accounts", params=params)
        if r.status_code == 200:
            break
    r.raise_for_status()
    rows = unwrap(r.json())
    absorb(rows)
    size = len(rows) or 50

    for key in ("offset", "page"):
        for i in range(1, 80):
            value = i * size if key == "offset" else i + 1
            p = dict(params)
            p[key] = value
            r = api("GET", "/accounts", params=p)
            if r.status_code != 200:
                break
            got = unwrap(r.json())
            if not got or absorb(got) == 0:
                break
    return list(found.values())