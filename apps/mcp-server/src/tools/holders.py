"""Ownership and share-count tools backed by Yahoo Finance."""

from datetime import date, timedelta
from typing import Annotated, Any

from fastmcp import Context
from fastmcp.tools import tool
from mcp.types import ToolAnnotations
from pydantic import Field

from src.cache import get_ticker
from src.tools.common import (
    JapaneseEquityIdentifier,
    equity_header,
    fetch,
    frame_to_records,
    get_validated_equity,
    to_jsonable,
)


def _fetch_holders(symbol: str):
    """Fetch ownership tables for a symbol from Yahoo Finance.

    Arguments:
        symbol (str): Yahoo symbol, e.g. "7203.T".

    Returns:
        tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame]: Major holders breakdown, institutional holders
            and mutual fund holders.
    """
    ticker = get_ticker(symbol)
    return ticker.major_holders, ticker.institutional_holders, ticker.mutualfund_holders


@tool(
    annotations=ToolAnnotations(title="Get Holders", readOnlyHint=True, openWorldHint=True),
    description=(
        "Return ownership breakdown, top institutional holders and top mutual fund holders for a Japanese listed "
        "equity. Ownership percentages are fractions (0.09 means 9%). Coverage is often partial for Japanese "
        "companies."
    ),
    tags={"ownership"},
    timeout=45.0,
)
async def get_holders(
    query: JapaneseEquityIdentifier,
    context: Context,
    limit: Annotated[
        int,
        Field(description="Maximum number of institutional and mutual fund holders to return (each).", ge=1, le=25),
    ] = 10,
) -> dict[str, Any]:
    """Return ownership breakdown and top institutional and mutual fund holders.

    Arguments:
        query (str): Company name or Japan stock ticker, validated by the equity middleware.
        context (Context): Request context carrying the validated equity.
        limit (int): Maximum number of institutional and mutual fund holders to return (each).

    Returns:
        dict[str, Any]: Company header, `ownership_breakdown`, `institutional_holders` and
            `mutual_fund_holders`, plus a message when no data exists.
    """
    equity = await get_validated_equity(context)
    major, institutional, mutual_funds = await fetch("holders", _fetch_holders, equity["symbol"])

    result = equity_header(query, equity)
    breakdown: dict[str, Any] = {}
    if major is not None and not major.empty:
        breakdown = {
            key: value for key, value in to_jsonable(major.iloc[:, 0]).items() if value is not None
        }
    result["ownership_breakdown"] = breakdown
    result["institutional_holders"] = frame_to_records(institutional, max_rows=limit)
    result["mutual_fund_holders"] = frame_to_records(mutual_funds, max_rows=limit)
    if not breakdown and not result["institutional_holders"] and not result["mutual_fund_holders"]:
        result["message"] = "No holder data is available for this company."
    return result


def _fetch_shares(symbol: str, start: date):
    """Fetch shares-outstanding history from Yahoo Finance.

    Arguments:
        symbol (str): Yahoo symbol, e.g. "7203.T".
        start (date): First date to include.

    Returns:
        pd.Series | None: Shares outstanding indexed by date.
    """
    return get_ticker(symbol).get_shares_full(start=start)


@tool(
    annotations=ToolAnnotations(title="Get Share Count History", readOnlyHint=True, openWorldHint=True),
    description="Return month-end shares outstanding over time, useful for spotting buybacks or dilution.",
    tags={"ownership"},
    timeout=45.0,
)
async def get_share_count_history(
    query: JapaneseEquityIdentifier,
    context: Context,
    years: Annotated[int, Field(description="Number of years of history to return.", ge=1, le=10)] = 3,
) -> dict[str, Any]:
    """Return month-end shares outstanding over time.

    Arguments:
        query (str): Company name or Japan stock ticker, validated by the equity middleware.
        context (Context): Request context carrying the validated equity.
        years (int): Number of years of history to return.

    Returns:
        dict[str, Any]: Company header, latest share count and date, percent change over the period,
            notes and monthly `history`; or an empty history with a message when no data exists.
    """
    equity = await get_validated_equity(context)
    start = date.today() - timedelta(days=365 * years)
    shares = await fetch("share count history", _fetch_shares, equity["symbol"], start)

    result = equity_header(query, equity)
    if shares is None or shares.empty:
        result.update({"history": [], "message": "No share count history is available for this company."})
        return result

    shares = shares.dropna()
    monthly = shares.groupby([shares.index.year, shares.index.month]).last()
    history = [
        {"month": f"{year}-{month:02d}", "shares_outstanding": int(count)}
        for (year, month), count in monthly.items()
    ]
    first, last = history[0]["shares_outstanding"], history[-1]["shares_outstanding"]
    result.update(
        {
            "latest_shares_outstanding": int(shares.iloc[-1]),
            "latest_date": shares.index[-1].strftime("%Y-%m-%d"),
            "change_pct_over_period": round((last / first - 1) * 100, 2) if first else None,
            "notes": [
                "Yahoo share counts can be inconsistent between months (e.g. treasury share treatment); "
                "treat small swings with caution."
            ],
            "history": history,
        }
    )
    return result
