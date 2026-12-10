"""Serve the representative-route study: run searches, export the study, and analyse answers.

Run from the repository root:
    PYTHONPATH=backend/src:backend/tests python -m trajectory_builder.representative_study.server
The participant page it exports is a single HTML file that needs no server.
"""

import json
import logging
import os
from http import HTTPStatus
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit

from models.bounding_box import BoundingBox
from models.date_range import DateRange

from trajectory_builder.representative_study import sources
from trajectory_builder.representative_study.study import TaskLimits, analyse, build_search, build_study

UI_DIRECTORY = Path(__file__).parent / "ui"
MAX_BODY_BYTES = 256 * 1024**2
logger = logging.getLogger("RepresentativeStudy")


def run_search(request: dict) -> dict:
    """Find one search's subtrajectories and cluster them at each requested epsilon."""
    area_a = BoundingBox(*map(float, request["area_a"]))
    area_b = BoundingBox(*map(float, request["area_b"]))
    dates = DateRange(
        sources.parse_date(request.get("start_date")), sources.parse_date(request.get("end_date"))
    )
    query = {
        key: request.get(key)
        for key in (
            "source",
            "fixture",
            "area_a",
            "area_b",
            "start_date",
            "end_date",
            "start_time",
            "end_time",
        )
    }
    if request.get("source") == "fixture":
        subtrajectories = sources.from_fixture(request["fixture"], area_a, area_b)
    else:
        subtrajectories = sources.from_database(
            area_a,
            area_b,
            dates,
            sources.parse_time(request.get("start_time")),
            sources.parse_time(request.get("end_time")),
        )
    limits = TaskLimits(
        min_size=int(request.get("min_size", 3)),
        max_shown=int(request.get("max_shown", 150)),
        max_clusters=int(request.get("max_clusters", 5)),
        candidates=int(request.get("candidates", 4)),
        separation_m=float(request.get("separation_m", 20)),
    )
    epsilons = [float(epsilon) for epsilon in request["epsilons"]]
    return build_search(request["id"], request.get("label", ""), query, subtrajectories, epsilons, limits)


class StudyHandler(SimpleHTTPRequestHandler):
    """Serve the coordinator UI and its JSON API."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=UI_DIRECTORY, **kwargs)

    def end_headers(self):
        """Prevent stale study assets after the local server is restarted."""
        self.send_header("Cache-Control", "no-store")
        super().end_headers()

    def do_GET(self):
        """List the builder fixtures; everything else is a UI file."""
        if urlsplit(self.path).path == "/api/fixtures":
            self._send_json(HTTPStatus.OK, {"fixtures": sources.fixture_names()})
        else:
            super().do_GET()

    def do_POST(self):
        """Dispatch the coordinator's search, export and analysis requests."""
        actions = {
            "/api/search": run_search,
            "/api/study": lambda body: build_study(
                body.get("title", ""),
                body["searches"],
                bool(body.get("reveal_after_each", True)),
                {
                    float(epsilon): int(count)
                    for epsilon, count in (body.get("tasks_per_epsilon") or {}).items()
                },
            ),
            "/api/analyse": lambda body: analyse(body["study"], body["answers"]),
        }
        action = actions.get(urlsplit(self.path).path)
        if action is None:
            self.send_error(HTTPStatus.NOT_FOUND)
            return
        try:
            result = action(self._read_json())
        except (KeyError, TypeError, ValueError) as error:
            message = f"Missing field {error}" if isinstance(error, KeyError) else str(error)
            self._send_json(HTTPStatus.BAD_REQUEST, {"error": message})
            return
        except Exception as error:  # Usually the database being unreachable; show it in the UI.
            logger.exception("Study request failed")
            self._send_json(HTTPStatus.INTERNAL_SERVER_ERROR, {"error": f"{type(error).__name__}: {error}"})
            return
        self._send_json(HTTPStatus.OK, result)

    def _read_json(self) -> dict:
        length = int(self.headers.get("Content-Length", "0"))
        if not 0 < length <= MAX_BODY_BYTES:
            raise ValueError("Expected a JSON body up to 256 MiB")
        return json.loads(self.rfile.read(length).decode("utf-8"))

    def _send_json(self, status: HTTPStatus, data: dict):
        body = json.dumps(data, separators=(",", ":")).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


def run_server() -> None:
    """Run the local study server."""
    logging.basicConfig(level=logging.WARNING)
    port = int(os.getenv("PORT", "5175"))
    print(f"Representative route study on http://localhost:{port}")
    ThreadingHTTPServer(("127.0.0.1", port), StudyHandler).serve_forever()


if __name__ == "__main__":
    run_server()
