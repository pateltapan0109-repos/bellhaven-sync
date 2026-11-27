from common import api, unwrap, get_account


class ApiError(Exception):
    pass


def _check(r, what):
    if r.status_code >= 300:
        raise ApiError(f"{what} failed: HTTP {r.status_code} {r.text[:400]}")
    return unwrap(r.json())


def patch_account(account_id, fields):
    return _check(api("PATCH", f"/accounts/{account_id}", json=fields), f"PATCH {account_id}")


def create_account(payload):
    r = api("POST", "/accounts", json=payload)
    if r.status_code == 422 and "created_by_candidate" in payload:
        payload = {k: v for k, v in payload.items() if k != "created_by_candidate"}
        r = api("POST", "/accounts", json=payload)
    return _check(r, "POST account")


def new_account_payload(loc, parent_id, note, care_type):
    return {
        "name": loc["name"],
        "parent_id": parent_id,
        "billing_street": loc["street"],
        "billing_city": loc["city"],
        "billing_state": loc["state"],
        "billing_zip": loc["zip"],
        "care_type": care_type,
        "phone": loc.get("phone", ""),
        "status": "Active",
        "note": note,
        "created_by_candidate": True,
    }


def apply_proposal(p):
    """p: dict with kind, account_id, changes (dict), evidence (dict). Returns a result message."""
    kind, aid, ch, ev = p["kind"], p["account_id"], p["changes"], p["evidence"]

    if kind == "CREATE":
        new = create_account(ch)
        return f"Created account {new.get('account_id')}"

    if kind in ("UPDATE", "DUPLICATE", "ORPHAN"):
        patch_account(aid, ch)
        return f"Patched {aid}: {list(ch)}"

    if kind == "CHOW_LINK":
        patch_account(aid, {"chow_current_account": ch["chow_current_account"]})
        return f"Linked {aid} -> {ch['chow_current_account']} (CHOW)"

    if kind == "REPARENT":
        # SOP: re-check billing on the FRESH record at approval time
        acct = get_account(aid)
        target_parent = ch["parent_id"]
        revenue = acct.get("lifetime_revenue") or 0
        ar = acct.get("outstanding_ar") or 0
        if acct.get("parent_id") == target_parent:
            rest = {k: v for k, v in ch.items() if k != "parent_id"}
            if rest:
                patch_account(aid, rest)
            return "Already under correct parent; applied remaining fixes"
        if revenue > 0 and ar > 0:
            if acct.get("chow_current_account"):
                return f"CHOW already set on {aid}; nothing to do"
            loc = ev["website"]
            note = f"Created by Bellhaven sync: CHOW replacement for {aid} (old parent {acct.get('parent_name')})."
            new = create_account(new_account_payload(loc, target_parent, note, ev["new_care_type"]))
            new_id = new["account_id"]
            patch_account(aid, {"chow_current_account": new_id})
            return f"CHOW: old {aid} left untouched (revenue {revenue}, AR {ar}); new account {new_id}"
        patch_account(aid, ch)
        return f"Re-parented {aid} directly (revenue {revenue}, AR {ar})"

    raise ApiError(f"Unknown proposal kind {kind}")