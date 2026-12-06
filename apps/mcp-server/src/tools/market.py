"""Market-level tools (no company argument): market summary, sectors, screener and search."""

from typing import Annotated, Any, Literal

import yfinance as yf
import yfinance.const as yf_const
from fastmcp.exceptions import ToolError
from fastmcp.tools import tool
from mcp.types import ToolAnnotations
from pydantic import Field

from src.cache import get_ticker
from src.tools.common import fetch, frame_to_records, pick_fields


_MARKET_SYMBOLS = [
    ("^N225", "Nikkei 225"),
    ("1306.T", "TOPIX ETF (Nomura 1306, TOPIX proxy)"),
    ("JPY=X", "USD/JPY"),
]


def _fetch_market_summary() -> list[dict[str, Any]]:
    """Fetch the latest level and daily change of each tracked market symbol.

    Arguments:
        None.

    Returns:
        list[dict[str, Any]]: One row per symbol with last, previous close, change and change percent, or an
            "error" entry when the quote is unavailable.
    """
    rows: list[dict[str, Any]] = []
    for symbol, label in _MARKET_SYMBOLS:
        row: dict[str, Any] = {"symbol": symbol, "name": label}
        try:
            info = get_ticker(symbol).fast_info
            last, previous = float(info["lastPrice"]), float(info["previousClose"])
            row.update(
                {
                    "last": round(last, 4),
                    "previous_close": round(previous, 4),
                    "change": round(last - previous, 4),
                    "change_pct": round((last / previous - 1) * 100, 2) if previous else None,
                }
            )
        except Exception:  # pylint: disable=broad-exception-caught
            row["error"] = "Quote unavailable."
        rows.append(row)
    return rows


@tool(
    annotations=ToolAnnotations(title="Get Market Summary", readOnlyHint=True, openWorldHint=True),
    description="Return the latest level and daily change of the Nikkei 225, a TOPIX proxy ETF and USD/JPY.",
    tags={"market"},
    timeout=45.0,
)
async def get_market_summary() -> dict[str, Any]:
    """Return the latest level and daily change of the Nikkei 225, a TOPIX proxy ETF and USD/JPY.

    Arguments:
        None.

    Returns:
        dict[str, Any]: `indices`, one row per tracked symbol.
    """
    return {"indices": await fetch("market summary", _fetch_market_summary)}


_SECTORS = {
    "basic-materials": "Basic Materials",
    "communication-services": "Communication Services",
    "consumer-cyclical": "Consumer Cyclical",
    "consumer-defensive": "Consumer Defensive",
    "energy": "Energy",
    "financial-services": "Financial Services",
    "healthcare": "Healthcare",
    "industrials": "Industrials",
    "real-estate": "Real Estate",
    "technology": "Technology",
    "utilities": "Utilities",
}
SectorKey = Literal[
    "basic-materials",
    "communication-services",
    "consumer-cyclical",
    "consumer-defensive",
    "energy",
    "financial-services",
    "healthcare",
    "industrials",
    "real-estate",
    "technology",
    "utilities",
]


def _japan_only(frame):
    """Keep only Tokyo-listed symbols from a Yahoo sector/industry table.

    Arguments:
        frame (pd.DataFrame | None): Table indexed by Yahoo symbol.

    Returns:
        pd.DataFrame | None: Rows whose symbol ends in ".T"; `frame` unchanged when it is None or empty.
    """
    if frame is None or frame.empty:
        return frame
    return frame[frame.index.astype(str).str.upper().str.endswith(".T")]


def _fetch_sector(sector: str, industry: str | None, limit: int) -> dict[str, Any]:
    """Fetch top Tokyo-listed companies for a sector or industry from Yahoo Finance.

    Arguments:
        sector (str): Yahoo sector key.
        industry (str | None): Yahoo industry key; when None, the sector's top companies are returned.
        limit (int): Maximum companies per list.

    Returns:
        dict[str, Any]: `top_companies` for a sector; also `top_performing_companies` and
            `top_growth_companies` for an industry.
    """
    if industry is None:
        data = yf.Sector(sector, region="JP")
        return {"top_companies": frame_to_records(_japan_only(data.top_companies), "symbol", limit)}
    data = yf.Industry(industry, region="JP")
    return {
        "top_companies": frame_to_records(_japan_only(data.top_companies), "symbol", limit),
        "top_performing_companies": frame_to_records(_japan_only(data.top_performing_companies), "symbol", limit),
        "top_growth_companies": frame_to_records(_japan_only(data.top_growth_companies), "symbol", limit),
    }


@tool(
    annotations=ToolAnnotations(title="Get Sector Overview", readOnlyHint=True, openWorldHint=True),
    description=(
        "Return top Tokyo-listed companies for a sector, or top / best-performing / fastest-growing ones for an "
        "industry. Market weight values are fractions (0.12 means 12%); ratings are Yahoo analyst consensus labels."
    ),
    tags={"market"},
    timeout=45.0,
)
async def get_sector_overview(
    sector: Annotated[SectorKey, Field(description="Yahoo Finance sector key.")],
    industry: Annotated[
        str | None,
        Field(
            description=(
                "Optional Yahoo industry key within the sector (e.g. 'semiconductors'). "
                "Omit to list the sector's top companies and its available industry keys."
            ),
            max_length=60,
        ),
    ] = None,
    limit: Annotated[int, Field(description="Maximum companies per list.", ge=1, le=25)] = 10,
) -> dict[str, Any]:
    """Return top Tokyo-listed companies for a sector, or top / best-performing / fastest-growing for an industry.

    Arguments:
        sector (str): Yahoo Finance sector key.
        industry (str | None): Optional Yahoo industry key within the sector. Omit to list the sector's top
            companies and its available industry keys.
        limit (int): Maximum companies per list.

    Returns:
        dict[str, Any]: `sector`, `sector_name`, `region`, `available_industries` or `industry`, and the
            company lists.

    Raises:
        ToolError: If `industry` is not valid for the sector or the data cannot be fetched.
    """
    available = list(yf_const.SECTOR_INDUSTY_MAPPING_LC.get(sector, []))
    if industry is not None:
        industry = industry.strip().lower()
        if industry not in available:
            raise ToolError(
                f"Unknown industry '{industry}' for sector '{sector}'. Valid industries: {sorted(available)}."
            )

    data = await fetch("sector overview", _fetch_sector, sector, industry, limit)
    result: dict[str, Any] = {"sector": sector, "sector_name": _SECTORS[sector], "region": "JP"}
    if industry is None:
        result["available_industries"] = sorted(available)
    else:
        result["industry"] = industry
    result.update(data)
    return result


_SCREEN_SORT_FIELDS = {
    "market_cap": "intradaymarketcap",
    "dividend_yield": "dividendyield",
    "pe": "peratio.lasttwelvemonths",
    "pb": "pricebookratio.quarterly",
    "roe": "returnonequity.lasttwelvemonths",
    "volume": "dayvolume",
}

_SCREEN_RESULT_FIELDS = {
    "name": "shortName",
    "price": "regularMarketPrice",
    "market_cap": "marketCap",
    "trailing_pe": "trailingPE",
    "forward_pe": "forwardPE",
    "price_to_book": "priceToBook",
    "dividend_yield_pct": "dividendYield",
    "fifty_two_week_change_pct": "fiftyTwoWeekChangePercent",
    "volume": "regularMarketVolume",
    "analyst_rating": "averageAnalystRating",
}


def _run_screen(
    filters: list[tuple[str, str, float | str]],
    sort_field: str,
    ascending: bool,
    limit: int,
    offset: int,
) -> dict[str, Any]:
    """Run a Yahoo Finance equity screen restricted to Japan-listed equities.

    Arguments:
        filters (list[tuple[str, str, float | str]]): (operator, field, value) clauses combined with AND.
        sort_field (str): Yahoo screener field to sort by.
        ascending (bool): Sort ascending when True, descending otherwise.
        limit (int): Maximum number of results.
        offset (int): Number of results to skip.

    Returns:
        dict[str, Any]: `total_matches` and `results`, one entry per matching quote.
    """
    clauses = [
        yf.EquityQuery("eq", ["region", "jp"]),
        yf.EquityQuery("is-in", ["exchange", "JPX"]),
    ]
    for operator, field, value in filters:
        clauses.append(yf.EquityQuery(operator, [field, value]))
    response = yf.screen(
        yf.EquityQuery("and", clauses),
        size=limit,
        offset=offset,
        sortField=sort_field,
        sortAsc=ascending,
    )
    quotes = response.get("quotes", []) if isinstance(response, dict) else []
    return {
        "total_matches": response.get("total") if isinstance(response, dict) else None,
        "results": [
            {"symbol": quote.get("symbol"), **pick_fields(quote, _SCREEN_RESULT_FIELDS)} for quote in quotes
        ],
    }


@tool(
    annotations=ToolAnnotations(title="Screen Japanese Equities", readOnlyHint=True, openWorldHint=True),
    description=(
        "Screen Tokyo Stock Exchange listed equities by sector, size, valuation, dividend yield and profitability. "
        "All filters are optional and combined with AND. Results are paginated with limit and offset."
    ),
    tags={"market"},
    timeout=45.0,
)
async def screen_japan_equities(
    sector: Annotated[SectorKey | None, Field(description="Restrict to a Yahoo sector.")] = None,
    min_market_cap: Annotated[float | None, Field(description="Minimum market cap in JPY.", ge=0)] = None,
    max_market_cap: Annotated[float | None, Field(description="Maximum market cap in JPY.", ge=0)] = None,
    min_pe: Annotated[float | None, Field(description="Minimum trailing P/E.", ge=0)] = None,
    max_pe: Annotated[float | None, Field(description="Maximum trailing P/E.", ge=0)] = None,
    max_pb: Annotated[float | None, Field(description="Maximum price-to-book ratio.", ge=0)] = None,
    min_dividend_yield_pct: Annotated[
        float | None, Field(description="Minimum dividend yield in percent (3 means 3%).", ge=0, le=100)
    ] = None,
    min_roe_pct: Annotated[
        float | None,
        Field(description="Minimum trailing return on equity in percent (10 means 10%).", ge=-100, le=1000),
    ] = None,
    sort_by: Annotated[
        Literal["market_cap", "dividend_yield", "pe", "pb", "roe", "volume"],
        Field(description="Field to sort by."),
    ] = "market_cap",
    sort_order: Annotated[Literal["desc", "asc"], Field(description="Sort direction.")] = "desc",
    limit: Annotated[int, Field(description="Maximum number of results.", ge=1, le=25)] = 10,
    offset: Annotated[int, Field(description="Number of results to skip, for pagination.", ge=0, le=1000)] = 0,
) -> dict[str, Any]:
    """Screen Tokyo Stock Exchange listed equities by sector, size, valuation, dividend yield and profitability.

    Arguments:
        sector (str | None): Restrict to a Yahoo sector.
        min_market_cap (float | None): Minimum market cap in JPY.
        max_market_cap (float | None): Maximum market cap in JPY.
        min_pe (float | None): Minimum trailing P/E.
        max_pe (float | None): Maximum trailing P/E.
        max_pb (float | None): Maximum price-to-book ratio.
        min_dividend_yield_pct (float | None): Minimum dividend yield in percent (3 means 3%).
        min_roe_pct (float | None): Minimum trailing return on equity in percent (10 means 10%).
        sort_by (str): Field to sort by.
        sort_order (str): "desc" or "asc".
        limit (int): Maximum number of results.
        offset (int): Number of results to skip, for pagination.

    Returns:
        dict[str, Any]: `total_matches`, `results`, and the applied `limit`, `offset`, `sort_by` and
            `sort_order`.
    """
    filters: list[tuple[str, str, float | str]] = []
    if sector is not None:
        filters.append(("eq", "sector", _SECTORS[sector]))
    bounds = [
        ("gte", "intradaymarketcap", min_market_cap),
        ("lte", "intradaymarketcap", max_market_cap),
        ("gte", "peratio.lasttwelvemonths", min_pe),
        ("lte", "peratio.lasttwelvemonths", max_pe),
        ("lte", "pricebookratio.quarterly", max_pb),
        ("gte", "dividendyield", min_dividend_yield_pct),
        ("gte", "returnonequity.lasttwelvemonths", min_roe_pct),
    ]
    filters.extend((operator, field, value) for operator, field, value in bounds if value is not None)

    result = await fetch(
        "screener results",
        _run_screen,
        filters,
        _SCREEN_SORT_FIELDS[sort_by],
        sort_order == "asc",
        limit,
        offset,
    )
    result.update({"limit": limit, "offset": offset, "sort_by": sort_by, "sort_order": sort_order})
    return result


def _search_equities(query: str, limit: int) -> list[dict[str, Any]]:
    """Search Yahoo Finance for Tokyo-listed equities.

    Arguments:
        query (str): Company name fragment or ticker.
        limit (int): Maximum number of candidates to return.

    Returns:
        list[dict[str, Any]]: Candidates with symbol, name, short name, exchange, sector and industry.
    """
    quotes = yf.Search(query, max_results=25, news_count=0).quotes
    matches = [
        {
            "symbol": quote["symbol"],
            **pick_fields(
                quote,
                {
                    "name": "longname",
                    "short_name": "shortname",
                    "exchange": "exchange",
                    "sector": "sector",
                    "industry": "industry",
                },
            ),
        }
        for quote in quotes
        if quote.get("quoteType") == "EQUITY" and str(quote.get("symbol", "")).upper().endswith(".T")
    ]
    return matches[:limit]


@tool(
    annotations=ToolAnnotations(title="Search Japanese Equities", readOnlyHint=True, openWorldHint=True),
    description=(
        "Find candidate Tokyo-listed equities for a name or ticker, to disambiguate before calling company tools."
    ),
    tags={"market"},
    timeout=30.0,
)
async def search_equities(
    query: Annotated[
        str,
        Field(description="Company name fragment or ticker, e.g. 'Toyota'.", min_length=1, max_length=100),
    ],
    limit: Annotated[int, Field(description="Maximum number of candidates.", ge=1, le=10)] = 5,
) -> dict[str, Any]:
    """Find candidate Tokyo-listed equities for a name or ticker, to disambiguate before calling company tools.

    Arguments:
        query (str): Company name fragment or ticker, e.g. "Toyota".
        limit (int): Maximum number of candidates.

    Returns:
        dict[str, Any]: The `query` and `matches`, plus a message when nothing matches.
    """
    matches = await fetch("equity search", _search_equities, query.strip(), limit)
    result: dict[str, Any] = {"query": query, "matches": matches}
    if not matches:
        result["message"] = "No matching Tokyo-listed equities were found."
    return result
