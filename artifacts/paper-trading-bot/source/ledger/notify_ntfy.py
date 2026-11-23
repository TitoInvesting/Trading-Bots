"""Phone alerts through ntfy (item 6, 2026-11-17).   https://ntfy.sh  (free; app for iPhone and Android)

SETUP (about two minutes):
  1. Install the ntfy app. Subscribe to a topic name that is LONG AND RANDOM, e.g. `python3 -c "import secrets;print('bots-'+secrets.token_urlsafe(18))"`.
  2. Put it in the host's secrets as NTFY_TOPIC. Optional: NTFY_SERVER (default https://ntfy.sh), NTFY_TOKEN (for a protected or self-hosted server).
  3. `python3 service.py ntfy-test` sends a test message.

SECURITY: on the public server anyone who knows or guesses the topic name can READ the messages and send you fake
ones. So: random topic, treat it like a password, never put it in code or a file in the backup. Messages carry only the
alert title and a short detail, never keys, balances or account numbers beyond what the alert itself says (scrubbed first).
Priority: urgent -> 5 (can break through Do Not Disturb), attention -> 4, info -> 3.
A failed send never stops the bots (alerts.raise_alert swallows notifier errors). The alert is still on the dashboard.
"""
import os
import urllib.request

import improvement_notes as imp

PRIORITY = {"urgent": "5", "attention": "4", "info": "3"}
TAGS = {"urgent": "rotating_light", "attention": "warning", "info": "information_source"}


def make_notifier(topic=None, server=None, token=None, timeout=5, opener=None):
    """Return notify(row) for alerts.raise_alert / Runner(notify=...). Returns None if no topic is configured."""
    topic = topic or os.environ.get("NTFY_TOPIC")
    if not topic:
        return None
    server = (server or os.environ.get("NTFY_SERVER") or "https://ntfy.sh").rstrip("/")
    token = token or os.environ.get("NTFY_TOKEN")
    open_ = opener or urllib.request.urlopen

    def notify(row):
        sev = row.get("severity", "info")
        headers = {"Title": imp.scrub(row["title"])[:120].encode("ascii", "replace").decode(),
                   "Priority": PRIORITY.get(sev, "3"), "Tags": TAGS.get(sev, "information_source")}
        if token:
            headers["Authorization"] = f"Bearer {token}"
        body = imp.scrub(row.get("detail") or row["title"])[:300].encode("utf-8")
        open_(urllib.request.Request(f"{server}/{topic}", data=body, headers=headers, method="POST"), timeout=timeout)

    return notify
