# Bellhaven CRM Sync

A local pipeline that scrapes every Bellhaven community from the website, compares it to the CRM,
and proposes corrections for a human to approve. Nothing is written to the CRM without approval.

## How to run

    pip install -r requirements.txt
    python pipeline.py        # scrape + match + queue proposals (writes sync.db only)
    python review_app.py      # review UI at http://127.0.0.1:5000 (approve = write to CRM)
    python verify.py          # end-state check against the live CRM

Create a `.env` file with SITE_URL, API_BASE and API_TOKEN (not committed).

## Files

| File | Purpose |
|---|---|
| scrape.py | Finds every community (directory pages + home page), parses each detail page |
| common.py | API helper and paginated fetch of all CRM accounts |
| pipeline.py | Matching, classification, proposal queue (SQLite) |
| apply_changes.py | Writes approved proposals to the CRM, including the billing SOP |
| review_app.py | Flask review UI: evidence, approve / reject |
| verify.py | Post-run audit of the CRM |
| audit.py | Dumps pending proposals with evidence for a pre-approval check |
| .github/workflows/daily.yml | Daily schedule (proposals only) |

## Matching approach

1. **Address first.** Normalize street abbreviations (Road/Rd, West/W, Pike/Pk...). A match
   needs the same street number, a similar street, and the same city or zip.
2. **Name second.** Names are only a fallback (same city plus name similarity of 80 or more),
   because names alone are unsafe. The CRM has an "Amberly Manor" in Colorado Springs that is
   a different facility from the website's Amberly Manor in Hudson, OH. Matching by address
   correctly treated Hudson as new.
3. **Classification.**
   - Confident match: nothing to change (34 of 35).
   - Needs a fix: wrong name, address, or parent.
   - No CRM account: create under Bellhaven (Batavia, Carlisle, Amberly Manor).
   - Two CRM rows for one location: mark the loser Inactive with `duplicate_of_account`
     set to the survivor (7 cases).
   - Under Bellhaven but not on the website: set to Needs Review (Alliance, Coldwater, Sandusky).
     I chose Needs Review over Inactive because a missing listing could mean sale or closure,
     or just a website gap, and a human should decide.

## Billing SOP

When an account must move to a different parent, the live account is re-fetched at approval time.
- Revenue above 0 AND AR above 0: the old account is left untouched, a new account is created
  under the correct parent, and `chow_current_account` on the old account is set to the new id.
  This happened for Tiffin and Marietta.
- Otherwise: the existing account is re-parented directly (Findlay, Lima, Kettering,
  Zanesville, Union Square).

The check runs at approval time, not at proposal time, so billing data that changed in between
is respected.

## Re-runs are safe

Every proposal gets a fingerprint (kind, account, location, exact change) stored in SQLite.
Applied and rejected proposals are never re-proposed. Pending proposals that disappear from
a new run become stale. After my approvals, a second run produced zero new proposals.

## Results

126 accounts after the run (121 original, 3 created, 2 CHOW replacements).
27 proposals applied, 1 rejected. `verify.py` shows every website location has an active
Bellhaven account, 2 CHOW links, 7 duplicates, and 3 Needs Review.

## Judgment calls and things I caught

- **Sandusky** has $130,000 revenue and $5,200 AR and is not on the website. I flagged it
  rather than deactivating it, so billing can follow up.
- **Duplicate losers** all had zero revenue and AR. If a loser under another parent had both,
  the pipeline links it with CHOW instead of deactivating it.
- **Portsmouth:** my first matcher treated an account with a transposed zip (45626 vs 45662)
  as a confident match. My own verify step caught it. I added a rule to compare zip and city
  on matched accounts, which produced one new proposal that I reviewed and approved.
- **Grove City:** I rejected the rename "Rehab and Nursing" to "Rehabilitation & Nursing" as
  cosmetic. It stays rejected and is not re-proposed, which demonstrates the decision memory.
  [Edit this if you change your mind and approve it.]

## How I used AI

I used Claude to design the architecture and generate the code, and I directed it
step by step. I did not approve anything blindly: I had it help me get every proposal with its evidence
(audit.py), then checked the ones that looked risky, such as the new account proposals,
against the raw CRM data. That check caught the Amberly Manor name collision and confirmed
Batavia and Carlisle really were missing. A verification script written after the run caught
the Portsmouth bug. No LLM calls run inside the pipeline.

## What I'd build next

- Store proposals in a shared database instead of a local file, and send a daily summary
  (Slack or email) with a link to the review queue.
- Add a "reopen" button so a rejected item can be reconsidered.
- Cross check the corporate parent via a second source (state licensing data), to find
  ownership changes before the website does.
- Fuzzy phone and administrator matching as extra evidence, plus a tiebreaker for
  low confidence matches, always human approval.
- Alerting if a scrape returns far fewer locations than yesterday, so a broken website
  can't make every account look orphaned.
- Tests for the matching and billing rules.

## Time spent

I spent about 2 hours and 10 minutes on this.