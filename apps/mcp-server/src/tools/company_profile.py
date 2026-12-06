"""Company profile tool backed by validated Yahoo Finance data."""

from typing import Any

from fastmcp import Context
from fastmcp.tools import tool
from mcp.types import ToolAnnotations

from src.tools.common import (
    JapaneseEquityIdentifier,
    equity_header,
    equity_info,
    get_validated_equity,
    pick_fields,
)


_PROFILE_FIELDS = {
    "country": "country",
    "exchange": "exchange",
    "sector": "sector",
    "industry": "industry",
    "website": "website",
    "city": "city",
    "state": "state",
    "employees": "fullTimeEmployees",
    "business_summary": "longBusinessSummary",
}


@tool(
    annotations=ToolAnnotations(title="Get Company Profile", readOnlyHint=True, openWorldHint=True),
    description="Return available company details for a Japanese listed equity.",
    tags={"company"},
    timeout=30.0,
)
async def get_company_profile(
    query: JapaneseEquityIdentifier,
    context: Context,
) -> dict[str, Any]:
    """Return available company details for a Japanese listed equity.

    Arguments:
        query (str): Company name or Japan stock ticker, validated by the equity middleware.
        context (Context): Request context carrying the validated equity.

    Returns:
        dict[str, Any]: Identifiers, source URL and the profile fields Yahoo provides (sector, industry,
            website, location, employees, business summary).
    """
    equity = await get_validated_equity(context)
    profile = equity_header(query, equity)
    profile.update(pick_fields(equity_info(equity), _PROFILE_FIELDS))
    return profile
