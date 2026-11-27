import datetime
import hashlib
import json
import os
import re
import sqlite3
from collections import Counter, defaultdict
from rapidfuzz import fuzz
from common import fetch_all_accounts
import scrape

DB = "sync.db"
FALLBACK_PARENT = "0015QAPLGS3FVYEEEM"
CARE_MAP = {
    "assisted living": "Assisted Living",
    "memory support": "Memory Care",
    "short-term rehabilitation & nursing": "Skilled Nursing",
}
STREET_WORDS = {
    "street": "st", "avenue": "ave", "boulevard": "blvd", "road": "rd", "drive": "dr",
    "lane": "ln", "court": "ct", "place": "pl", "highway": "hwy", "parkway": "pkwy",
    "circle": "cir", "north": "n", "south": "s", "east": "e", "west": "w",
}
NOISE = {
    "bellhaven", "the", "of", "at", "senior", "living", "care", "center", "centre", "healthcare",
    "health", "rehabilitation", "rehab", "nursing", "and", "assisted", "memory", "terrace", "woods",
    "court", "gardens", "crossings", "meadows", "manor", "village", "place", "commons", "arbors",
}
TODAY = datetime.date.today().isoformat()


# ---------- normalization ----------
def norm_street(s):
    s = re.sub(r"[^a-z0-9 ]", " ", (s or "").lower())
    return " ".join(STREET_WORDS.get(t, t) for t in s.split())


def street_num(s):
    m = re.match(r"\d+", norm_street(s))
    return m.group(0) if m else ""


def norm_city(s):
    return re.sub(r"[^a-z]", "", (s or "").lower())


def exact_name(s):
    s = " ".join(re.sub(r"[^a-z0-9 ]", " ", (s or "").lower()).split())
    return s[4:] if s.startswith("the ") else s


def core_name(s):
    return " ".join(t for t in exact_name(s).split() if t not in NOISE)


def care_for_crm(offers):
    mapped = [CARE_MAP.get(o.strip().lower(), o.strip()) for o in offers]
    return mapped[0] if mapped else ""


# ---------- matching ----------
def signals(loc, a):
    same_city = norm_city(loc["city"]) == norm_city(a.get("billing_city")) and loc["state"] == a.get("billing_state")
    same_zip = loc["zip"] == str(a.get("billing_zip") or "")[:5]
    num = street_num(loc["street"])
    num_eq = bool(num) and num == street_num(a.get("billing_street"))
    street_ratio = fuzz.token_set_ratio(norm_street(loc["street"]), norm_street(a.get("billing_street")))
    cl, ca = core_name(loc["name"]), core_name(a.get("name"))
    name_score = fuzz.token_set_ratio(cl, ca) if cl and ca else 0
    return {
        "same_city": same_city, "same_zip": same_zip, "street_number_equal": num_eq,
        "street_similarity": round(street_ratio),
        "addr_match": bool(num_eq and street_ratio >= 80 and (same_city or same_zip)),
        "name_score": round(name_score),
        "exact_name_equal": exact_name(loc["name"]) == exact_name(a.get("name")),
    }


def is_parent_account(a, bh):
    return a["account_id"] == bh or (a.get("name") or "").endswith("(Parent Account)")


def find_bh_parent(accounts):
    c = Counter(a["parent_id"] for a in accounts
                if a.get("parent_id") and (a.get("parent_name") or "").lower().startswith("bellhaven senior living"))
    print("Parent candidates:", dict(c))
    return c.most_common(1)[0][0] if c else FALLBACK_PARENT


def slim(a):
    keys = ["account_id", "name", "parent_id", "parent_name", "billing_street", "billing_city",
            "billing_state", "billing_zip", "care_type", "status", "phone", "lifetime_revenue",
            "outstanding_ar", "chow_current_account", "duplicate_of_account", "note"]
    return {k: a.get(k) for k in keys}


def build_proposals(locs, accounts, bh):
    by_id = {a["account_id"]: a for a in accounts}
    eligible = [a for a in accounts if not is_parent_account(a, bh)
                and not a.get("duplicate_of_account") and not a.get("chow_current_account")]
    claimed = defaultdict(list)
    owner = {}

    # Pass 1: address-based matching
    for a in eligible:
        best = None
        for l in locs:
            s = signals(l, a)
            if s["addr_match"] and (best is None or s["name_score"] > best[1]["name_score"]):
                best = (l, s)
        if best:
            claimed[best[0]["slug"]].append((a, best[1]))
            owner[a["account_id"]] = best[0]["slug"]

    # Pass 2: same city + similar name, for locations with no address match
    for l in locs:
        if claimed[l["slug"]]:
            continue
        cands = []
        for a in eligible:
            if a["account_id"] in owner:
                continue
            s = signals(l, a)
            if s["same_city"] and s["name_score"] >= 80:
                cands.append((a, s))
        if cands:
            cands.sort(key=lambda x: -x[1]["name_score"])
            a, s = cands[0]
            claimed[l["slug"]].append((a, s))
            owner[a["account_id"]] = l["slug"]

    props = []
    stats = Counter()

    def P(kind, account_id, slug, title, changes, evidence):
        props.append({"kind": kind, "account_id": account_id, "slug": slug, "title": title,
                      "changes": changes, "evidence": evidence})

    for l in locs:
        group = claimed.get(l["slug"], [])
        care = care_for_crm(l["care_offerings"])

        if not group:
            payload = {
                "name": l["name"], "parent_id": bh, "billing_street": l["street"],
                "billing_city": l["city"], "billing_state": l["state"], "billing_zip": l["zip"],
                "care_type": care, "phone": l.get("phone", ""), "status": "Active",
                "note": f"Created by Bellhaven sync {TODAY}: listed on website, no CRM account found.",
                "created_by_candidate": True,
            }
            P("CREATE", None, l["slug"], f"Create new account: {l['name']} ({l['city']}, {l['state']})", payload,
              {"website": l, "reason": "Location is on the website but no CRM account matched by address or by name+city."})
            continue

        group.sort(key=lambda x: (
            x[0].get("parent_id") == bh, x[0].get("status") == "Active",
            (x[0].get("lifetime_revenue") or 0) > 0, x[1]["exact_name_equal"], x[0].get("updated_at") or ""),
            reverse=True)
        surv, ssig = group[0]

        # losers -> duplicates (or CHOW link when billing history must be preserved)
        for loser, lsig in group[1:]:
            rev, ar = loser.get("lifetime_revenue") or 0, loser.get("outstanding_ar") or 0
            ev = {"website": l, "crm": slim(loser), "survivor": slim(surv), "signals": lsig,
                  "reason": "Two CRM accounts match the same website location."}
            if rev > 0 and ar > 0 and loser.get("parent_id") != bh:
                ev["warnings"] = [f"Loser has revenue {rev} and AR {ar}: preserved, linked with CHOW instead of deactivating."]
                P("CHOW_LINK", loser["account_id"], l["slug"],
                  f"Link old '{loser['name']}' to existing '{surv['name']}' via CHOW",
                  {"chow_current_account": surv["account_id"]}, ev)
            else:
                ev["warnings"] = ([f"Loser has revenue {rev} and AR {ar}; confirm billing is OK with this."] if rev > 0 and ar > 0 else [])
                note = (loser.get("note") + " | " if loser.get("note") else "") + \
                    f"Sync {TODAY}: duplicate of {surv['account_id']} ({surv['name']})."
                P("DUPLICATE", loser["account_id"], l["slug"],
                  f"Mark '{loser['name']}' as duplicate of '{surv['name']}'",
                  {"duplicate_of_account": surv["account_id"], "status": "Inactive", "note": note}, ev)

        # survivor fixes
        ch = {}
        if not ssig["exact_name_equal"]:
            ch["name"] = l["name"]
        if surv.get("status") != "Active":
            ch["status"] = "Active"
        if not ssig["addr_match"]:
            ch.update({"billing_street": l["street"], "billing_city": l["city"],
                       "billing_state": l["state"], "billing_zip": l["zip"]})
        else:
            # Address matched on street + city/zip, but one field can still be wrong (e.g. transposed zip)
            if not ssig["same_zip"]:
                ch["billing_zip"] = l["zip"]
            if not ssig["same_city"]:
                ch.update({"billing_city": l["city"], "billing_state": l["state"]})
        ev = {"website": l, "crm": slim(surv), "signals": ssig}

        if surv.get("parent_id") != bh:
            rev, ar = surv.get("lifetime_revenue") or 0, surv.get("outstanding_ar") or 0
            route = "CHOW (create new account, keep old untouched)" if rev > 0 and ar > 0 else "direct re-parent"
            ev.update({"reason": f"Account is under '{surv.get('parent_name')}' but website lists it as a Bellhaven community.",
                       "sop_route": f"Revenue {rev}, AR {ar} -> {route}", "new_care_type": care})
            P("REPARENT", surv["account_id"], l["slug"],
              f"Move '{surv['name']}' from {surv.get('parent_name') or 'no parent'} to Bellhaven ({route})",
              {"parent_id": bh, **ch}, ev)
        elif ch:
            ev["reason"] = "Account is under Bellhaven but fields differ from the website."
            P("UPDATE", surv["account_id"], l["slug"],
              "Update '" + surv["name"] + "': " + ", ".join(ch), ch, ev)
        else:
            stats["confident_match"] += 1

    # orphans: under Bellhaven parent but not on website
    for a in eligible:
        if a.get("parent_id") == bh and a["account_id"] not in owner and a.get("status") != "Inactive" \
                and a.get("status") != "Needs Review":
            note = (a.get("note") + " | " if a.get("note") else "") + \
                f"Sync {TODAY}: not on Bellhaven website; possible sale/closure. Verify before outreach."
            P("ORPHAN", a["account_id"], None,
              f"Flag '{a['name']}' as Needs Review (not on website)",
              {"status": "Needs Review", "note": note},
              {"crm": slim(a), "reason": "Under Bellhaven parent but no website location matches by address or name."})
    return props, stats


# ---------- storage / idempotency ----------
def fingerprint(p):
    raw = json.dumps({"k": p["kind"], "a": p["account_id"], "s": p["slug"], "c": p["changes"]}, sort_keys=True)
    return hashlib.sha1(raw.encode()).hexdigest()


def save(props):
    con = sqlite3.connect(DB)
    con.execute("""CREATE TABLE IF NOT EXISTS proposals(
        id INTEGER PRIMARY KEY AUTOINCREMENT, fingerprint TEXT UNIQUE, kind TEXT, account_id TEXT,
        location_slug TEXT, title TEXT, changes TEXT, evidence TEXT, status TEXT DEFAULT 'pending',
        result TEXT, created_at TEXT, decided_at TEXT)""")
    seen, new = set(), 0
    for p in props:
        fp = fingerprint(p)
        seen.add(fp)
        cur = con.execute(
            "INSERT OR IGNORE INTO proposals(fingerprint,kind,account_id,location_slug,title,changes,evidence,created_at) "
            "VALUES(?,?,?,?,?,?,?,?)",
            (fp, p["kind"], p["account_id"], p["slug"], p["title"], json.dumps(p["changes"]),
             json.dumps(p["evidence"]), datetime.datetime.now().isoformat(timespec="seconds")))
        new += cur.rowcount
        con.execute("UPDATE proposals SET status='pending' WHERE fingerprint=? AND status='stale'", (fp,))
    for pid, fp in con.execute("SELECT id, fingerprint FROM proposals WHERE status='pending'").fetchall():
        if fp not in seen:
            con.execute("UPDATE proposals SET status='stale' WHERE id=?", (pid,))
    con.commit()
    counts = dict(con.execute("SELECT status, COUNT(*) FROM proposals GROUP BY status").fetchall())
    con.close()
    return new, counts


def main():
    locs = scrape.run()
    accounts = fetch_all_accounts()
    os.makedirs("out", exist_ok=True)
    with open("out/accounts.json", "w", encoding="utf-8") as f:
        json.dump(accounts, f, indent=2)
    print(f"CRM accounts fetched: {len(accounts)}")
    bh = find_bh_parent(accounts)
    print("Bellhaven parent id:", bh)
    props, stats = build_proposals(locs, accounts, bh)
    new, counts = save(props)
    kinds = Counter(p["kind"] for p in props)
    print(f"\nConfident matches (no change needed): {stats['confident_match']}")
    print("Proposals by kind:", dict(kinds))
    print(f"New this run: {new}   DB status counts: {counts}\n")
    for p in props:
        print(f"[{p['kind']}] {p['title']}")


if __name__ == "__main__":
    main()