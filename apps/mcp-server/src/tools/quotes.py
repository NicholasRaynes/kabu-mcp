"""Quote and price-history tools backed by Yahoo Finance."""

from datetime import date
from typing import Annotated, Any, Literal

import pandas as pd
from fastmcp import Context
from fastmcp.exceptions import ToolError
from fastmcp.tools import tool
from mcp.types import ToolAnnotations
from pydantic import Field

from src.cache import get_ticker
from src.tools.common import (
    JapaneseEquityIdentifier,
    epoch_to_iso,
    equity_header,
    equity_info,
    fetch,
    get_validated_equity,
    pick_fields,
)


_QUOTE_FIELDS = {
    "previous_close": "regularMarketPreviousClose",
    "open": "regularMarketOpen",
    "day_high": "regularMarketDayHigh",
    "day_low": "regularMarketDayLow",
    "change": "regularMarketChange",
    "change_pct": "regularMarketChangePercent",
    "volume": "regularMarketVolume",
    "average_volume_3m": "averageVolume",
    "average_volume_10d": "averageVolume10days",
    "fifty_two_week_high": "fiftyTwoWeekHigh",
    "fifty_two_week_low": "fiftyTwoWeekLow",
    "fifty_two_week_change_pct": "fiftyTwoWeekChangePercent",
    "fifty_day_average": "fiftyDayAverage",
    "two_hundred_day_average": "twoHundredDayAverage",
    "market_cap": "marketCap",
    "shares_outstanding": "sharesOutstanding",
    "exchange": "exchange",
    "market_state": "marketState",
}


@tool(
    annotations=ToolAnnotations(title="Get Quote", readOnlyHint=True, openWorldHint=True),
    description=(
        "Return the latest price, day and 52-week ranges, volume and market cap for a Japanese listed equity. "
        "Prices are in JPY. Fields ending in `_pct` are percentages (0.78 means 0.78%)."
    ),
    tags={"market-data"},
    timeout=30.0,
)
async def get_quote(
    query: JapaneseEquityIdentifier,
    context: Context,
) -> dict[str, Any]:
    """Return the latest price, day and 52-week ranges, volume and market cap.

    Arguments:
        query (str): Company name or Japan stock ticker, validated by the equity middleware.
        context (Context): Request context carrying the validated equity.

    Returns:
        dict[str, Any]: Company header, `price`, `market_time` and the quote fields Yahoo provides.
    """
    equity = await get_validated_equity(context)
    info = equity_info(equity)

    quote = equity_header(query, equity)
    price = info.get("regularMarketPrice", info.get("currentPrice"))
    if isinstance(price, (int, float)):
        quote["price"] = price
    if (market_time := epoch_to_iso(info.get("regularMarketTime"))) is not None:
        quote["market_time"] = market_time
    quote.update(pick_fields(info, _QUOTE_FIELDS))
    return quote


PricePeriod = Literal["5d", "1mo", "3mo", "6mo", "1y", "2y", "5y", "10y", "ytd", "max"]
PriceInterval = Literal["5m", "15m", "1h", "1d", "1wk", "1mo"]
_DAILY_OR_LONGER = {"1d", "1wk", "1mo"}


def _fetch_history(
    symbol: str,
    period: str,
    interval: str,
    start: date | None,
    end: date | None,
    adjusted: bool,
) -> pd.DataFrame:
    """Fetch OHLCV price history for a symbol from Yahoo Finance.

    Arguments:
        symbol (str): Yahoo symbol, e.g. "7203.T".
        period (str): Lookback window; ignored when `start` is given.
        interval (str): Bar size, e.g. "1d".
        start (date | None): Inclusive start date.
        end (date | None): Exclusive end date; only used with `start`.
        adjusted (bool): Adjust prices for splits and dividends.

    Returns:
        pd.DataFrame: Price bars indexed by timestamp.
    """
    ticker = get_ticker(symbol)
    if start is not None:
        return ticker.history(start=start, end=end, interval=interval, auto_adjust=adjusted)
    return ticker.history(period=period, interval=interval, auto_adjust=adjusted)


@tool(
    annotations=ToolAnnotations(title="Get Price History", readOnlyHint=True, openWorldHint=True),
    description="Return OHLCV price bars (JPY) for a Japanese listed equity, most recent last.",
    tags={"market-data"},
    timeout=45.0,
)
async def get_price_history(
    query: JapaneseEquityIdentifier,
    context: Context,
    period: Annotated[
        PricePeriod,
        Field(description="Lookback window. Ignored when start_date is provided."),
    ] = "1y",
    interval: Annotated[
        PriceInterval,
        Field(description="Bar size. Intraday intervals (5m, 15m, 1h) only cover recent history."),
    ] = "1d",
    start_date: Annotated[date | None, Field(description="Inclusive start date (YYYY-MM-DD).")] = None,
    end_date: Annotated[date | None, Field(description="Exclusive end date (YYYY-MM-DD). Defaults to today.")] = None,
    adjusted: Annotated[
        bool,
        Field(description="Adjust prices for stock splits and dividends. Set false for raw traded prices."),
    ] = True,
    limit: Annotated[int, Field(description="Maximum number of most recent bars to return.", ge=1, le=500)] = 100,
) -> dict[str, Any]:
    """Return OHLCV price bars (JPY) for a Japanese listed equity, most recent last.

    Arguments:
        query (str): Company name or Japan stock ticker, validated by the equity middleware.
        context (Context): Request context carrying the validated equity.
        period (str): Lookback window. Ignored when `start_date` is provided.
        interval (str): Bar size. Intraday intervals (5m, 15m, 1h) only cover recent history.
        start_date (date | None): Inclusive start date.
        end_date (date | None): Exclusive end date. Defaults to today.
        adjusted (bool): Adjust prices for stock splits and dividends; False for raw traded prices.
        limit (int): Maximum number of most recent bars to return.

    Returns:
        dict[str, Any]: Company header, `interval`, `adjusted`, `bar_count`, first and last date, percent
            change over the bars and `bars`; an empty list with a message when no data exists.

    Raises:
        ToolError: If `end_date` is not after `start_date` or the data cannot be fetched.
    """
    if start_date is not None and end_date is not None and end_date <= start_date:
        raise ToolError("end_date must be after start_date.")

    equity = await get_validated_equity(context)
    frame = await fetch(
        "price history",
        _fetch_history,
        equity["symbol"],
        period,
        interval,
        start_date,
        end_date,
        adjusted,
    )

    result = equity_header(query, equity)
    result.update({"interval": interval, "adjusted": adjusted})
    if frame is None or frame.empty:
        result.update({"bar_count": 0, "bars": [], "message": "No price data returned for this range and interval."})
        return result

    frame = frame.dropna(subset=["Close"]).tail(limit)
    daily = interval in _DAILY_OR_LONGER
    bars = [
        {
            "date": timestamp.strftime("%Y-%m-%d") if daily else timestamp.isoformat(),
            "open": round(float(row["Open"]), 4),
            "high": round(float(row["High"]), 4),
            "low": round(float(row["Low"]), 4),
            "close": round(float(row["Close"]), 4),
            "volume": int(row["Volume"]) if pd.notna(row["Volume"]) else None,
        }
        for timestamp, row in frame.iterrows()
    ]
    first_close, last_close = bars[0]["close"], bars[-1]["close"]
    result.update(
        {
            "bar_count": len(bars),
            "first_date": bars[0]["date"],
            "last_date": bars[-1]["date"],
            "change_pct_over_bars": round((last_close / first_close - 1) * 100, 2) if first_close else None,
            "bars": bars,
        }
    )
    return result
