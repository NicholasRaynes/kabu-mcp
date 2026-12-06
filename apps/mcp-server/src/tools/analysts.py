"""Analyst and earnings tools backed by Yahoo Finance."""

from datetime import datetime
from typing import Annotated, Any
from zoneinfo import ZoneInfo

from fastmcp import Context
from fastmcp.tools import tool
from mcp.types import ToolAnnotations
from pydantic import Field

from src.cache import get_ticker
from src.tools.common import (
    JapaneseEquityIdentifier,
    equity_header,
    equity_info,
    fetch,
    frame_to_records,
    get_validated_equity,
    pick_fields,
    to_jsonable,
)


_JST = ZoneInfo("Asia/Tokyo")

_CONSENSUS_FIELDS = {
    "consensus_key": "recommendationKey",
    "consensus_mean": "recommendationMean",
    "analyst_count": "numberOfAnalystOpinions",
}


def _fetch_ratings(symbol: str):
    """Fetch analyst recommendation counts and price targets for a symbol from Yahoo Finance.

    Arguments:
        symbol (str): Yahoo symbol, e.g. "7203.T".

    Returns:
        tuple[pd.DataFrame, dict]: Monthly recommendation summary and analyst price targets.
    """
    ticker = get_ticker(symbol)
    return ticker.recommendations_summary, ticker.analyst_price_targets


@tool(
    annotations=ToolAnnotations(title="Get Analyst Ratings", readOnlyHint=True, openWorldHint=True),
    description=(
        "Return analyst rating counts by month and price targets for a Japanese listed equity. "
        "consensus_mean ranges from 1 (strong buy) to 5 (strong sell). Coverage is thin for small caps."
    ),
    tags={"analysts"},
    timeout=30.0,
)
async def get_analyst_ratings(
    query: JapaneseEquityIdentifier,
    context: Context,
) -> dict[str, Any]:
    """Return analyst rating counts by month and price targets.

    Arguments:
        query (str): Company name or Japan stock ticker, validated by the equity middleware.
        context (Context): Request context carrying the validated equity.

    Returns:
        dict[str, Any]: Company header, `consensus`, monthly `rating_counts` and `price_targets`, plus a
            message when no coverage data exists.
    """
    equity = await get_validated_equity(context)
    recommendations, targets = await fetch("analyst ratings", _fetch_ratings, equity["symbol"])

    result = equity_header(query, equity)
    result["consensus"] = pick_fields(equity_info(equity), _CONSENSUS_FIELDS)
    result["rating_counts"] = frame_to_records(recommendations)
    result["price_targets"] = {
        key: value for key, value in to_jsonable(targets or {}).items() if value is not None
    }
    if not result["consensus"] and not result["rating_counts"] and not result["price_targets"]:
        result["message"] = "No analyst coverage data is available for this company."
    return result


def _fetch_estimates(symbol: str):
    """Fetch analyst estimate tables for a symbol from Yahoo Finance.

    Arguments:
        symbol (str): Yahoo symbol, e.g. "7203.T".

    Returns:
        dict[str, pd.DataFrame]: Earnings and revenue estimates, EPS trend, EPS revisions and growth estimates,
            each indexed by period.
    """
    ticker = get_ticker(symbol)
    return {
        "earnings_estimate": ticker.earnings_estimate,
        "revenue_estimate": ticker.revenue_estimate,
        "eps_trend": ticker.eps_trend,
        "eps_revisions": ticker.eps_revisions,
        "growth_estimates": ticker.growth_estimates,
    }


@tool(
    annotations=ToolAnnotations(title="Get Analyst Estimates", readOnlyHint=True, openWorldHint=True),
    description=(
        "Return consensus EPS and revenue estimates, estimate trends/revisions and growth estimates. "
        "Periods: 0q = current quarter, +1q = next quarter, 0y = current fiscal year, +1y = next fiscal year. "
        "Growth values are fractions (0.07 means 7%)."
    ),
    tags={"analysts"},
    timeout=45.0,
)
async def get_analyst_estimates(
    query: JapaneseEquityIdentifier,
    context: Context,
) -> dict[str, Any]:
    """Return consensus EPS and revenue estimates, estimate trends/revisions and growth estimates.

    Arguments:
        query (str): Company name or Japan stock ticker, validated by the equity middleware.
        context (Context): Request context carrying the validated equity.

    Returns:
        dict[str, Any]: Company header and one list of per-period records for each estimate table, plus a
            message when no estimates exist.
    """
    equity = await get_validated_equity(context)
    tables = await fetch("analyst estimates", _fetch_estimates, equity["symbol"])

    result = equity_header(query, equity)
    for name, frame in tables.items():
        result[name] = frame_to_records(frame, index_key="period")
    if not any(result[name] for name in tables):
        result["message"] = "No analyst estimates are available for this company."
    return result


def _fetch_calendar(symbol: str, limit: int):
    """Fetch the earnings calendar and earnings-date history for a symbol from Yahoo Finance.

    Arguments:
        symbol (str): Yahoo symbol, e.g. "7203.T".
        limit (int): Maximum number of earnings events to request.

    Returns:
        tuple[dict, pd.DataFrame | None]: Upcoming calendar entries and earnings dates with EPS data.
    """
    ticker = get_ticker(symbol)
    return ticker.calendar, ticker.get_earnings_dates(limit=limit)


@tool(
    annotations=ToolAnnotations(title="Get Earnings Calendar", readOnlyHint=True, openWorldHint=True),
    description=(
        "Return upcoming and past earnings dates with EPS estimate, reported EPS and surprise for a Japanese "
        "listed equity. Dates are Japan (JST) calendar dates. Surprise is a percentage. Upcoming dates may be "
        "Yahoo estimates."
    ),
    tags={"analysts"},
    timeout=45.0,
)
async def get_earnings_calendar(
    query: JapaneseEquityIdentifier,
    context: Context,
    limit: Annotated[
        int,
        Field(description="Maximum number of earnings events (upcoming and past combined).", ge=1, le=25),
    ] = 8,
) -> dict[str, Any]:
    """Return upcoming and past earnings dates with EPS estimate, reported EPS and surprise.

    Arguments:
        query (str): Company name or Japan stock ticker, validated by the equity middleware.
        context (Context): Request context carrying the validated equity.
        limit (int): Maximum number of earnings events (upcoming and past combined).

    Returns:
        dict[str, Any]: Company header, `next_earnings_dates`, `revenue_forecast_next_period` (when known),
            `upcoming` events sorted by date and `past` events, as returned by Yahoo.
    """
    equity = await get_validated_equity(context)
    calendar, earnings = await fetch("earnings calendar", _fetch_calendar, equity["symbol"], limit)

    result = equity_header(query, equity)
    calendar = calendar if isinstance(calendar, dict) else {}
    next_dates = [value for value in to_jsonable(calendar.get("Earnings Date") or []) if value]
    if next_dates:
        result["next_earnings_dates"] = next_dates
    forecasts = {
        key: value
        for key, value in {
            "revenue_estimate_low": calendar.get("Revenue Low"),
            "revenue_estimate_average": calendar.get("Revenue Average"),
            "revenue_estimate_high": calendar.get("Revenue High"),
        }.items()
        if to_jsonable(value) is not None
    }
    if forecasts:
        result["revenue_forecast_next_period"] = to_jsonable(forecasts)

    upcoming: list[dict[str, Any]] = []
    past: list[dict[str, Any]] = []
    if earnings is not None and not earnings.empty:
        today = datetime.now(_JST).date()
        for timestamp, row in earnings.iterrows():
            event_date = timestamp.tz_convert(_JST).date() if timestamp.tzinfo else timestamp.date()
            event = {"date": event_date.isoformat()}
            event.update(
                {
                    key: value
                    for key, value in {
                        "eps_estimate": to_jsonable(row.get("EPS Estimate")),
                        "reported_eps": to_jsonable(row.get("Reported EPS")),
                        "surprise_pct": to_jsonable(row.get("Surprise(%)")),
                    }.items()
                    if value is not None
                }
            )
            (upcoming if event_date >= today and "reported_eps" not in event else past).append(event)
    result["upcoming"] = sorted(upcoming, key=lambda event: event["date"])
    result["past"] = past
    return result
