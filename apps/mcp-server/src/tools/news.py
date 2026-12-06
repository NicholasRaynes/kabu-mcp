"""News tool backed by yfinance's Search."""

import re
from datetime import datetime, timezone
from typing import Annotated, Any

import yfinance as yf
from fastmcp.exceptions import ToolError
from fastmcp.tools import tool
from mcp.types import ToolAnnotations
from pydantic import Field

from src.tools.common import JapaneseEquityIdentifier


def _publish_time(item: dict[str, Any]) -> str | None:
    """Convert a news item's publish timestamp to an ISO-8601 UTC string.

    Arguments:
        item (dict[str, Any]): News item from Yahoo Finance search.

    Returns:
        str | None: ISO-8601 UTC string, or None when the item has no numeric `providerPublishTime`.
    """
    ts = item.get("providerPublishTime")
    if isinstance(ts, (int, float)):
        return datetime.fromtimestamp(ts, tz=timezone.utc).isoformat()
    return None


# Yahoo tags many loosely related articles, so over-fetch before filtering by headline.
_OVERFETCH = 50


def _fetch_news(query: str, limit: int, headline_only: bool) -> list[dict[str, Any]]:
    """Search Yahoo Finance news and normalize the articles.

    Arguments:
        query (str): Company name or ticker to search for.
        limit (int): Maximum number of articles to return.
        headline_only (bool): Keep only articles whose headline contains `query` as a whole word.

    Returns:
        list[dict[str, Any]]: Articles with title, publisher, link, publish time and related tickers.
    """
    count = max(limit, _OVERFETCH) if headline_only else limit
    search = yf.Search(query, max_results=0, news_count=count, enable_fuzzy_query=True)
    items = search.news
    if headline_only:
        pattern = re.compile(rf"\b{re.escape(query.strip())}\b", re.IGNORECASE)
        items = [item for item in items if pattern.search(item.get("title") or "")]
    return [
        {
            "title": item.get("title"),
            "publisher": item.get("publisher"),
            "link": item.get("link"),
            "published_at": _publish_time(item),
            "related_tickers": item.get("relatedTickers", []),
        }
        for item in items[:limit]
    ]


@tool(
    annotations=ToolAnnotations(title="Search News", readOnlyHint=True, openWorldHint=True),
    description="Search recent Yahoo Finance news for a company name or Japan stock ticker.",
    tags={"news"},
    timeout=30.0,
)
def search_news(
    query: JapaneseEquityIdentifier,
    limit: Annotated[int, Field(description="Maximum number of articles to return.", ge=1, le=10)] = 10,
    headline_only: Annotated[
        bool,
        Field(description="Only return articles whose headline contains the query (case-insensitive whole word)."),
    ] = True,
) -> list[dict[str, Any]]:
    """Search recent Yahoo Finance news for a company name or Japan stock ticker.

    Arguments:
        query (str): Company name or Japan stock ticker, validated by the equity middleware.
        limit (int): Maximum number of articles to return.
        headline_only (bool): Only return articles whose headline contains the query (case-insensitive whole word).

    Returns:
        list[dict[str, Any]]: Articles with title, publisher, link, publish time and related tickers.

    Raises:
        ToolError: If the news search fails.
    """
    try:
        return _fetch_news(query, limit, headline_only)
    except Exception as exc:
        raise ToolError(f"Failed to fetch news for '{query}': {exc}") from exc
