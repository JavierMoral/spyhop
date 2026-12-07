"""A fake JIRA Cloud server for a verify world.

It answers the REST calls that Spyhop makes, from the tickets in a JSON file
of the world, which it reads again on each request. The harness changes a
ticket in that file (see `world.move_ticket`). Each request goes to a log, so
the ledger can show that Spyhop only reads JIRA.

The search ignores most of the JQL: it gives each ticket, and Spyhop filters
the transitions itself. A `key in (...)` query, from the janitor, gives the
closed tickets of the list. Usage: fake_jira.py <world jira dir>.
"""

import json
import re
import sys
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlparse

ACCOUNT_ID = "verify-account"

CATEGORIES = {"To Do": "new", "In Progress": "indeterminate", "Done": "done"}


class Handler(BaseHTTPRequestHandler):
    directory: Path

    def do_GET(self) -> None:
        self._answer()

    def do_POST(self) -> None:
        self._answer()

    def do_PUT(self) -> None:
        self._answer()

    def do_DELETE(self) -> None:
        self._answer()

    def log_message(self, format: str, *args: Any) -> None:
        pass

    def _answer(self) -> None:
        url = urlparse(self.path)
        length = int(self.headers.get("Content-Length") or 0)
        body = json.loads(self.rfile.read(length)) if length else None

        with (self.directory / "requests.jsonl").open("a") as requests:
            requests.write(
                json.dumps(
                    {
                        "at": time.time(),
                        "method": self.command,
                        "path": url.path,
                        "jql": (body or {}).get("jql"),
                    }
                )
                + "\n"
            )

        tickets: dict[str, Any] = json.loads((self.directory / "tickets.json").read_text())
        status, payload = route(self.command, url.path, parse_qs(url.query), body, tickets)
        data = json.dumps(payload).encode()

        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)


def route(
    method: str, path: str, query: dict[str, list[str]], body: Any, tickets: dict[str, Any]
) -> tuple[int, Any]:
    if method == "GET" and path == "/rest/api/3/myself":
        return 200, {"accountId": ACCOUNT_ID, "displayName": "Verify", "timeZone": "UTC"}

    if method == "GET" and (match := re.fullmatch(r"/rest/api/3/project/(\w+)/statuses", path)):
        types = sorted({ticket["type"] for ticket in tickets.values()} | {"Task"})

        return 200, [
            {"name": name, "statuses": [{"name": status} for status in CATEGORIES]}
            for name in types
        ]

    if method == "POST" and path == "/rest/api/3/search/jql":
        return 200, {"issues": search(body["jql"], tickets), "isLast": True}

    if method == "GET" and (match := re.fullmatch(r"/rest/api/3/issue/([\w-]+)", path)):
        ticket = tickets.get(match[1])

        if ticket is None:
            return 404, {"errorMessages": ["Issue does not exist"]}

        return 200, {**issue(match[1], ticket), "names": {"description": "Description"}}

    if method == "GET" and (match := re.fullmatch(r"/rest/api/3/issue/([\w-]+)/changelog", path)):
        ticket = tickets.get(match[1])

        if ticket is None:
            return 404, {"errorMessages": ["Issue does not exist"]}

        return 200, {"values": ticket["histories"], "isLast": True}

    return 404, {"errorMessages": [f"the fake JIRA does not know {method} {path}"]}


def search(jql: str, tickets: dict[str, Any]) -> list[dict[str, Any]]:
    keys = re.match(r"key in \(([^)]*)\)", jql)

    if keys is None:
        return [issue(key, ticket) for key, ticket in tickets.items()]

    wanted = {key.strip() for key in keys[1].split(",")}

    return [
        issue(key, ticket)
        for key, ticket in tickets.items()
        if key in wanted and CATEGORIES[ticket["status"]] == "done"
    ]


def issue(key: str, ticket: dict[str, Any]) -> dict[str, Any]:
    return {
        "key": key,
        "fields": {
            "summary": ticket["summary"],
            "description": ticket["description"],
            "issuetype": {"name": ticket["type"]},
            "project": {"key": key.split("-")[0]},
            "status": {
                "name": ticket["status"],
                "statusCategory": {"key": CATEGORIES[ticket["status"]]},
            },
            "assignee": {"accountId": ACCOUNT_ID},
            "updated": ticket["updated"],
            "parent": None,
            "comment": {"comments": [], "total": 0},
        },
        "changelog": {"histories": ticket["histories"], "total": len(ticket["histories"])},
    }


def main(directory: Path) -> None:
    """Serves on a free port, and writes the port to <directory>/port once
    the server listens."""

    Handler.directory = directory
    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    partial = directory / "port.partial"
    partial.write_text(str(server.server_address[1]))
    partial.replace(directory / "port")
    server.serve_forever()


if __name__ == "__main__":
    main(Path(sys.argv[1]))
