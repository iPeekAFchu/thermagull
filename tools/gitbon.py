#!/usr/bin/python3
"""
gitbon.py - print a little receipt whenever you push to GitHub.

It watches your GitHub account's activity and prints a slip for every new
push (which repo, which branch, the commit messages). It talks to the GitHub
API, so it sees pushes from anywhere, not just this computer.

    gitbon.py watch --user iPeekAFchu            # keep watching, print each push
    gitbon.py watch --user iPeekAFchu --once     # check once and exit (for cron)
    gitbon.py watch --user iPeekAFchu --dry-run  # show pushes, do not print

Login: to also see PRIVATE repos it needs a token. It tries, in order:
--token, then $GITHUB_TOKEN, then your `gh auth token` (your existing GitHub
CLI login). Public pushes work with no token at all.
"""

import argparse
import json
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

import escpos

API = "https://api.github.com"


def _cache_dir():
    import os
    base = os.environ.get("XDG_CACHE_HOME") or str(Path.home() / ".cache")
    folder = Path(base) / "thermagull"
    folder.mkdir(parents=True, exist_ok=True)
    return folder


def find_token(explicit):
    """A GitHub token from --token, $GITHUB_TOKEN, or the gh CLI login."""
    import os
    if explicit:
        return explicit
    if os.environ.get("GITHUB_TOKEN"):
        return os.environ["GITHUB_TOKEN"]
    try:
        out = subprocess.run(["gh", "auth", "token"], stdout=subprocess.PIPE,
                             stderr=subprocess.DEVNULL, timeout=5)
        token = out.stdout.decode().strip()
        return token or None
    except (OSError, subprocess.TimeoutExpired):
        return None


def fetch_events(user, token, etag=None):
    """Get the user's recent events from the GitHub API.

    Returns (events, etag, poll_interval). On 304 Not Modified returns
    ([], etag, interval) - nothing changed since last time.
    """
    request = urllib.request.Request(f"{API}/users/{user}/events")
    request.add_header("Accept", "application/vnd.github+json")
    request.add_header("User-Agent", "thermagull-gitbon")
    if token:
        request.add_header("Authorization", f"Bearer {token}")
    if etag:
        request.add_header("If-None-Match", etag)
    try:
        with urllib.request.urlopen(request, timeout=15) as reply:
            interval = int(reply.headers.get("X-Poll-Interval", "60"))
            new_etag = reply.headers.get("ETag", etag)
            return json.loads(reply.read().decode("utf-8")), new_etag, interval
    except urllib.error.HTTPError as err:
        if err.code == 304:                     # nothing new since last poll
            return [], etag, int(err.headers.get("X-Poll-Interval", "60"))
        raise


def new_push_events(events, last_id):
    """The PushEvents newer than last_id, oldest first (so they print in order)."""
    pushes = [e for e in events if e.get("type") == "PushEvent"]
    fresh = []
    for event in pushes:
        if last_id is not None and int(event["id"]) <= int(last_id):
            continue
        fresh.append(event)
    fresh.sort(key=lambda e: int(e["id"]))      # oldest first
    return fresh


def push_receipt(event):
    """Build the receipt for one push event."""
    payload = event.get("payload", {})
    repo = event.get("repo", {}).get("name", "?")
    branch = payload.get("ref", "").replace("refs/heads/", "") or "?"
    actor = event.get("actor", {}).get("login", "?")
    when = event.get("created_at", "").replace("T", " ").replace("Z", " UTC")
    commits = payload.get("commits", [])
    count = payload.get("size", len(commits))

    r = escpos.Receipt().center()
    r.size(2, 2).line("GIT PUSH").size(1, 1).rule("-")
    r.left()
    r.bold(True).text("repo:   ").bold(False).line(repo)
    r.bold(True).text("branch: ").bold(False).line(branch)
    r.bold(True).text("commits:").bold(False).line(f" {count}")
    r.rule("-")
    # First line of each commit message, a few of them
    for commit in commits[:8]:
        first = commit.get("message", "").splitlines()[0] if commit.get("message") else ""
        for i, row in enumerate(_wrap(first, 30)):
            r.line(("- " if i == 0 else "  ") + row)
    if count > len(commits):
        r.line(f"  ... and {count - len(commits)} more")
    r.rule("-")
    r.text("by ").line(actor)
    r.line(when)
    r.cut()
    return r


def _wrap(text, width):
    words, lines, current = text.split(), [], ""
    for word in words:
        if len(current) + len(word) + 1 > width:
            lines.append(current)
            current = word
        else:
            current = f"{current} {word}".strip()
    if current:
        lines.append(current)
    return lines or [""]


def main(argv=None):
    parser = argparse.ArgumentParser(description="Print a receipt for every GitHub push.")
    sub = parser.add_subparsers(dest="cmd", required=True)
    watch = sub.add_parser("watch", help="watch a GitHub user and print their pushes")
    watch.add_argument("--user", required=True, help="GitHub username to watch")
    watch.add_argument("--token", help="GitHub token (else $GITHUB_TOKEN or gh auth token)")
    watch.add_argument("--ip", help="printer IP (otherwise read from the queue)")
    watch.add_argument("--queue", default=escpos.DEFAULT_QUEUE)
    watch.add_argument("--interval", type=int, default=60, help="seconds between checks")
    watch.add_argument("--once", action="store_true", help="check once and exit")
    watch.add_argument("--dry-run", action="store_true", help="print to the terminal, not the printer")
    args = parser.parse_args(argv)

    token = find_token(args.token)
    state_file = _cache_dir() / f"gitbon-{args.user}.id"
    last_id = state_file.read_text().strip() if state_file.exists() else None
    # On the very first run, don't dump the whole history - just remember where we are
    first_run = last_id is None
    etag = None

    ip = None
    if not args.dry_run:
        ip = escpos.resolve_ip(args.ip, args.queue)
        if not ip:
            print(escpos.msg("No printer IP (use --ip).", "Ingen printer-IP (brug --ip)."),
                  file=sys.stderr)
            return 1

    def check():
        nonlocal last_id, etag, first_run
        try:
            events, etag, interval = fetch_events(args.user, token, etag)
        except urllib.error.HTTPError as err:
            print(f"GitHub API error: {err.code} {err.reason}", file=sys.stderr)
            return max(args.interval, 60)
        except (urllib.error.URLError, OSError) as err:
            print(f"Network error: {err}", file=sys.stderr)
            return max(args.interval, 60)
        fresh = new_push_events(events, last_id)
        if fresh:
            last_id = str(max(int(e["id"]) for e in fresh))
            state_file.write_text(last_id)
            if first_run:
                # Remember the latest, but don't print the backlog
                print(escpos.msg(f"Watching {args.user} from now.",
                                 f"Følger {args.user} fra nu."))
            else:
                for event in fresh:
                    if args.dry_run:
                        p = event["payload"]
                        print(f"PUSH {event['repo']['name']} "
                              f"{p.get('ref','').replace('refs/heads/','')} "
                              f"({p.get('size', 0)} commits)")
                    else:
                        try:
                            escpos.print_receipt(ip, push_receipt(event))
                        except OSError as err:
                            print(f"Could not print: {err}", file=sys.stderr)
        first_run = False
        return max(args.interval, interval)

    wait = check()
    if args.once:
        return 0
    print(escpos.msg(f"Watching {args.user} every {wait}s. Ctrl+C to stop.",
                     f"Følger {args.user} hvert {wait}. sek. Ctrl+C for at stoppe."))
    try:
        while True:
            time.sleep(wait)
            wait = check()
    except KeyboardInterrupt:
        return 0


if __name__ == "__main__":
    sys.exit(main())
