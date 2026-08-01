"""Shared parsing helpers for the audit scripts."""

import json
from collections.abc import Iterator
from urllib.parse import urlsplit, urlunsplit

from bs4 import BeautifulSoup


def _walk_jsonld(value) -> Iterator[dict]:
    if isinstance(value, list):
        for item in value:
            yield from _walk_jsonld(item)
    elif isinstance(value, dict):
        graph = value.get("@graph")
        if graph is not None:
            if value.get("@type"):
                yield value
            yield from _walk_jsonld(graph)
        else:
            yield value


def jsonld_nodes(soup: BeautifulSoup) -> Iterator[dict]:
    """Yield JSON-LD nodes, including nodes nested inside @graph."""
    for script in soup.find_all("script", type="application/ld+json"):
        try:
            data = json.loads(script.string or script.get_text())
        except (TypeError, json.JSONDecodeError):
            continue
        yield from _walk_jsonld(data)


def jsonld_types(soup: BeautifulSoup) -> list[str]:
    """Return normalized @type values from all valid JSON-LD nodes."""
    types = []
    for node in jsonld_nodes(soup):
        value = node.get("@type", [])
        if isinstance(value, str):
            types.append(value)
        elif isinstance(value, list):
            types.extend(item for item in value if isinstance(item, str))
    return types


def fix_path_slashes(url: str) -> str:
    """Collapse repeated slashes in a URL path without damaging its scheme."""
    parts = urlsplit(url)
    path = parts.path
    while "//" in path:
        path = path.replace("//", "/")
    return urlunsplit((parts.scheme, parts.netloc, path, parts.query, parts.fragment))
