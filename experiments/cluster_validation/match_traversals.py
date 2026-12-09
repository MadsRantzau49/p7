"""Step 2: map-match every traversal onto the OpenStreetMap road network with OSRM.

Needs a local OSRM server with the Porto extract (see README.md). For each traversal, the result is the
sequence of directed road segments (OSM node pairs) that the vehicle drove, with their lengths in metres.
"""

import json
from datetime import datetime

import httpx
from common import OSRM_URL, OUTPUT

RADIUS_M = 25  # GPS uncertainty allowed around each point when snapping to a road


def match(points: list[list]) -> dict:
    """Map-match one traversal and return the road segments it drove."""
    coordinates = ";".join(f"{lon:.6f},{lat:.6f}" for lon, lat, _ in points)
    timestamps = ";".join(str(int(datetime.fromisoformat(t).timestamp())) for _, _, t in points)
    radiuses = ";".join([str(RADIUS_M)] * len(points))
    response = httpx.get(
        f"{OSRM_URL}/match/v1/driving/{coordinates}",
        params={
            "timestamps": timestamps,
            "radiuses": radiuses,
            "annotations": "nodes,distance",
            "geometries": "geojson",
            "overview": "full",
            "gaps": "ignore",
            "tidy": "false",
        },
        timeout=60,
    )
    data = response.json()
    if data.get("code") != "Ok":
        return {"ok": False, "reason": data.get("code", "error")}

    edges: list[list] = []  # [from_node, to_node, metres], in driving order
    for matching in data["matchings"]:
        for leg in matching["legs"]:
            nodes, distances = leg["annotation"]["nodes"], leg["annotation"]["distance"]
            for (u, v), metres in zip(zip(nodes, nodes[1:], strict=False), distances, strict=True):
                if edges and edges[-1][0] == u and edges[-1][1] == v:
                    continue  # the same segment repeated at a leg boundary
                edges.append([u, v, metres])
    unmatched_at = [i for i, tracepoint in enumerate(data["tracepoints"]) if tracepoint is None]
    unmatched = len(unmatched_at)
    return {
        "ok": True,
        "matchings": len(data["matchings"]),
        "confidence": min(m["confidence"] for m in data["matchings"]),
        "unmatched_points": unmatched,
        "unmatched_at": unmatched_at,
        "points": len(data["tracepoints"]),
        "length_m": sum(e[2] for e in edges),
        "edges": edges,
        "geometry": [m["geometry"]["coordinates"] for m in data["matchings"]],
    }


def main() -> None:
    """Map-match every exported traversal."""
    traversals = json.loads((OUTPUT / "traversals.json").read_text())
    result = {}
    for name, items in traversals.items():
        result[name] = [match(t["points"]) for t in items]
        ok = [m for m in result[name] if m["ok"]]
        single = [m for m in ok if m["matchings"] == 1 and m["unmatched_points"] == 0]
        print(f"{name}: {len(items)} traversals, {len(ok)} matched, {len(single)} matched as one piece")
    (OUTPUT / "matches.json").write_text(json.dumps(result))


if __name__ == "__main__":
    main()
