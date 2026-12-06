"""Side-by-side comparison of Japanese listed equities."""

from typing import Annotated, Any, Literal

import pandas as pd
import yfinance as yf
from fastmcp import Context
from fastmcp.exceptions import ToolError
from fastmcp.tools import tool
from mcp.types import ToolAnnotations
from pydantic import Field

from src.tools.common import equity_info, fetch, get_validated_equities, pick_fields


_COMPARE_FIELDS = {
    "price": "regularMarketPrice",
    "market_cap": "marketCap",
    "trailing_pe": "trailingPE",
    "forward_pe": "forwardPE",
    "price_to_book": "priceToBook",
    "dividend_yield_pct": "dividendYield",
    "payout_ratio": "payoutRatio",
    "return_on_equity": "returnOnEquity",
    "profit_margin": "profitMargins",
    "revenue_growth": "revenueGrowth",
    "debt_to_equity_pct": "debtToEquity",
    "beta": "beta",
    "sector": "sector",
    "industry": "industry",
}


def _download_performance(symbols: list[str], period: str) -> dict[str, dict[str, float]]:
    """Download adjusted closes and compute total return and maximum drawdown per symbol.

    Arguments:
        symbols (list[str]): Yahoo symbols to download.
        period (str): Yahoo period string, e.g. "1y".

    Returns:
        dict[str, dict[str, float]]: `total_return_pct` and `max_drawdown_pct` per symbol; symbols with fewer
            than two closes are omitted.
    """
    data = yf.download(symbols, period=period, auto_adjust=True, progress=False, threads=True)
    closes = data["Close"] if not data.empty else pd.DataFrame()
    performance: dict[str, dict[str, float]] = {}
    for symbol in symbols:
        if symbol not in closes.columns:
            continue
        series = closes[symbol].dropna()
        if len(series) < 2:
            continue
        drawdown = series / series.cummax() - 1
        performance[symbol] = {
            "total_return_pct": round(float((series.iloc[-1] / series.iloc[0] - 1) * 100), 2),
            "max_drawdown_pct": round(float(drawdown.min() * 100), 2),
        }
    return performance


@tool(
    annotations=ToolAnnotations(title="Compare Equities", readOnlyHint=True, openWorldHint=True),
    description=(
        "Compare valuation, profitability and price performance of 2 to 5 Japanese listed equities side by side. "
        "Ratios like return_on_equity, profit_margin and revenue_growth are fractions; fields ending in _pct are "
        "percentages. Performance uses dividend- and split-adjusted closes over the period."
    ),
    tags={"company", "market-data"},
    timeout=60.0,
)
async def compare_equities(  # pylint: disable=unused-argument  # `queries` is consumed by the middleware
    queries: Annotated[
        list[str],
        Field(
            description="2 to 5 company names or Japan stock tickers, e.g. ['Toyota', '7267', 'Honda'].",
            min_length=2,
            max_length=5,
        ),
    ],
    context: Context,
    period: Annotated[
        Literal["1mo", "3mo", "6mo", "1y", "3y", "5y"],
        Field(description="Window for relative price performance."),
    ] = "1y",
) -> dict[str, Any]:
    """Compare valuation, profitability and price performance of 2 to 5 Japanese listed equities.

    Arguments:
        queries (list[str]): 2 to 5 company names or Japan stock tickers, validated by the equity middleware.
        context (Context): Request context carrying the validated equities.
        period (str): Window for relative price performance.

    Returns:
        dict[str, Any]: The `period` and one entry per distinct company with its symbol, name, comparison
            metrics and `performance`.

    Raises:
        ToolError: If fewer than two distinct companies are given or price data cannot be fetched.
    """
    equities = await get_validated_equities(context)

    unique: dict[str, dict[str, Any]] = {}
    for equity in equities:
        unique.setdefault(equity["symbol"], equity)
    if len(unique) < 2:
        raise ToolError("Provide at least two different companies to compare.")

    symbols = list(unique)
    performance = await fetch("price performance", _download_performance, symbols, period)

    return {
        "period": period,
        "companies": [
            {
                "symbol": symbol,
                "name": equity.get("name"),
                **pick_fields(equity_info(equity), _COMPARE_FIELDS),
                "performance": performance.get(symbol),
            }
            for symbol, equity in unique.items()
        ],
    }
