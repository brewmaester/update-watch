import json
import os
import re
from pathlib import Path
from urllib.parse import urljoin

import requests
from bs4 import BeautifulSoup

PAGE_URL = "https://dep.wv.gov/daq/permitting/Pages/NSR-Permit-Applications.aspx"
FACILITY_ID = "053-00136"          # Monarch Cloud Campus, LLC; Point Pleasant Campus
PERMIT_NO = "R14-0042"
COMPANY_NAME = "Monarch Cloud Campus"
STATE_FILE = Path("seen_links.json")
FINAL_PATTERN = re.compile(r"final\s+(permit|determination)", re.IGNORECASE)


def notify(title, message, priority="default", click_url=None):
    """Send a push notification through ntfy.sh."""
    topic = os.environ.get("NTFY_TOPIC")
    if not topic:
        print(f"[NTFY_TOPIC not set] Would have sent: {title} | {message}")
        return
    headers = {
        "Title": title,
        "Priority": priority,
        "Tags": "rotating_light" if priority == "urgent" else "page_facing_up",
    }
    if click_url:
        headers["Click"] = click_url
    resp = requests.post(
        f"https://ntfy.sh/{topic}",
        data=message.encode("utf-8"),
        headers=headers,
        timeout=30,
    )
    resp.raise_for_status()
    print(f"Notification sent: {title}")


def fetch_monarch_links():
    """Return ({url: link text}, raw page html) for every link mentioning the facility ID."""
    resp = requests.get(
        PAGE_URL,
        headers={"User-Agent": "Mozilla/5.0 (personal permit-status monitor)"},
        timeout=60,
    )
    resp.raise_for_status()
    soup = BeautifulSoup(resp.text, "html.parser")
    links = {}
    for a in soup.find_all("a", href=True):
        href = urljoin(PAGE_URL, a["href"].strip())
        if FACILITY_ID in href:
            text = " ".join(a.get_text(" ", strip=True).split()) or a.get("title", "").strip()
            links[href] = text
    return links, resp.text


def load_state():
    if STATE_FILE.exists():
        return json.loads(STATE_FILE.read_text())
    return None


def save_state(state):
    STATE_FILE.write_text(json.dumps(state, indent=2, sort_keys=True))


def describe(links):
    return "\n".join(f"- {text or '(no title)'}: {url}" for url, text in links.items())


def main():
    links, html = fetch_monarch_links()
    state = load_state()
    first_run = state is None
    if first_run:
        state = {"links": {}, "missing_alerted": False}

    # Case 1: no Monarch document links found on the page.
    if not links:
        print("No Monarch links found on the page.")
        if not state.get("missing_alerted"):
            if COMPANY_NAME.lower() not in html.lower():
                msg = (f"The {COMPANY_NAME} entry ({PERMIT_NO}) no longer appears on the "
                       "NSR page. It may have been removed after the permit was issued. "
                       "Check the page and Application Enhancer.")
            else:
                msg = (f"{COMPANY_NAME} is on the page but no document links were found. "
                       "The page layout may have changed; the watcher may need updating.")
            notify("WVDEP watcher: please check", msg, priority="high", click_url=PAGE_URL)
            state["missing_alerted"] = True
            save_state(state)
        return

    # Case 2: compare against what we saw last time.
    new_links = {u: t for u, t in links.items() if u not in state["links"]}
    to_check = links if first_run else new_links
    finals = {u: t for u, t in to_check.items() if FINAL_PATTERN.search(t)}

    if first_run:
        notify(
            "WVDEP watcher is running",
            f"Now watching {COMPANY_NAME} ({PERMIT_NO}). Baseline: {len(links)} documents "
            "on the page. You'll be alerted when anything new is posted.",
            click_url=PAGE_URL,
        )

    if finals:
        notify(
            f"FINAL PERMIT POSTED: {COMPANY_NAME} {PERMIT_NO}",
            "New final document(s) on the WVDEP page:\n" + describe(finals),
            priority="urgent",
            click_url=next(iter(finals)),
        )
    elif new_links and not first_run:
        notify(
            f"New document posted: {COMPANY_NAME} {PERMIT_NO}",
            "New link(s) on the WVDEP page (not labeled final):\n" + describe(new_links),
            priority="high",
            click_url=PAGE_URL,
        )
    else:
        print(f"No change. {len(links)} Monarch links on the page.")

    save_state({"links": links, "missing_alerted": False})


if __name__ == "__main__":
    main()
