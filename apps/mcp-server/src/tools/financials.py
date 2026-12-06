"""Fundamentals tools (valuation, ratios, statements, dividends) backed by Yahoo Finance."""

from typing import Annotated, Any, Literal

from fastmcp import Context
from fastmcp.exceptions import ToolError
from fastmcp.tools import tool
from mcp.types import ToolAnnotations
from pydantic import Field

from src.cache import get_ticker
from src.tools.common import (
    JapaneseEquityIdentifier,
    epoch_to_date,
    equity_header,
    equity_info,
    fetch,
    get_validated_equity,
    pick_fields,
    to_jsonable,
)


_VALUATION_FIELDS = {
    "market_cap": "marketCap",
    "enterprise_value": "enterpriseValue",
    "trailing_pe": "trailingPE",
    "forward_pe": "forwardPE",
    "peg_ratio": "trailingPegRatio",
    "price_to_book": "priceToBook",
    "price_to_sales": "priceToSalesTrailing12Months",
    "enterprise_to_revenue": "enterpriseToRevenue",
    "enterprise_to_ebitda": "enterpriseToEbitda",
    "trailing_eps": "trailingEps",
    "forward_eps": "forwardEps",
    "book_value_per_share": "bookValue",
    "beta": "beta",
}

_RATIO_FIELDS = {
    "gross_margin": "grossMargins",
    "ebitda_margin": "ebitdaMargins",
    "operating_margin": "operatingMargins",
    "profit_margin": "profitMargins",
    "return_on_equity": "returnOnEquity",
    "return_on_assets": "returnOnAssets",
    "revenue_growth": "revenueGrowth",
    "earnings_growth": "earningsGrowth",
    "earnings_quarterly_growth": "earningsQuarterlyGrowth",
    "debt_to_equity_pct": "debtToEquity",
    "current_ratio": "currentRatio",
    "quick_ratio": "quickRatio",
    "total_revenue": "totalRevenue",
    "ebitda": "ebitda",
    "net_income_to_common": "netIncomeToCommon",
    "operating_cash_flow": "operatingCashflow",
    "free_cash_flow": "freeCashflow",
    "total_cash": "totalCash",
    "total_debt": "totalDebt",
}

_DIVIDEND_FIELDS = {
    "dividend_rate": "dividendRate",
    "dividend_yield_pct": "dividendYield",
    "trailing_annual_dividend_rate": "trailingAnnualDividendRate",
    "five_year_avg_dividend_yield_pct": "fiveYearAvgDividendYield",
    "payout_ratio": "payoutRatio",
    "last_dividend_value": "lastDividendValue",
}


def _info_result(query: str, equity: dict[str, Any], fields: dict[str, str], notes: list[str]) -> dict[str, Any]:
    """Build a result from selected fields of an equity's Yahoo info record.

    Arguments:
        query (str): The identifier as the caller supplied it.
        equity (dict[str, Any]): Validated equity state.
        fields (dict[str, str]): Output key to Yahoo info key for the metrics to include.
        notes (list[str]): Unit and interpretation notes to attach to the result.

    Returns:
        dict[str, Any]: Company header, `financial_currency` (when known), `metrics` and `notes`.
    """
    result = equity_header(query, equity)
    info = equity_info(equity)
    financial_currency = info.get("financialCurrency")
    if isinstance(financial_currency, str) and financial_currency:
        result["financial_currency"] = financial_currency
    result["metrics"] = pick_fields(info, fields)
    result["notes"] = notes
    return result


@tool(
    annotations=ToolAnnotations(title="Get Valuation Metrics", readOnlyHint=True, openWorldHint=True),
    description=(
        "Return valuation multiples (P/E, P/B, P/S, EV/EBITDA), EPS, book value and beta for a Japanese listed "
        "equity."
    ),
    tags={"fundamentals"},
    timeout=30.0,
)
async def get_valuation_metrics(
    query: JapaneseEquityIdentifier,
    context: Context,
) -> dict[str, Any]:
    """Return valuation multiples, EPS, book value and beta.

    Arguments:
        query (str): Company name or Japan stock ticker, validated by the equity middleware.
        context (Context): Request context carrying the validated equity.

    Returns:
        dict[str, Any]: Company header, `metrics` and unit `notes`.
    """
    equity = await get_validated_equity(context)
    return _info_result(
        query,
        equity,
        _VALUATION_FIELDS,
        ["Monetary values are in the listing/financial currency (normally JPY, full yen, not millions)."],
    )


@tool(
    annotations=ToolAnnotations(title="Get Key Ratios", readOnlyHint=True, openWorldHint=True),
    description=(
        "Return margins, returns, growth, liquidity, leverage and trailing cash-flow totals for a Japanese listed "
        "equity."
    ),
    tags={"fundamentals"},
    timeout=30.0,
)
async def get_key_ratios(
    query: JapaneseEquityIdentifier,
    context: Context,
) -> dict[str, Any]:
    """Return margins, returns, growth, liquidity, leverage and trailing cash-flow totals.

    Arguments:
        query (str): Company name or Japan stock ticker, validated by the equity middleware.
        context (Context): Request context carrying the validated equity.

    Returns:
        dict[str, Any]: Company header, `metrics` and unit `notes`.
    """
    equity = await get_validated_equity(context)
    return _info_result(
        query,
        equity,
        _RATIO_FIELDS,
        [
            "Margins, returns and growth are fractions (0.12 means 12%).",
            "debt_to_equity_pct is a percentage (112 means 112%).",
            "Monetary values are in the financial currency (normally JPY, full yen, not millions).",
        ],
    )


Statement = Literal["income", "balance_sheet", "cash_flow"]
Frequency = Literal["annual", "quarterly", "ttm"]

_SUMMARY_ITEMS: dict[str, list[str]] = {
    "income": [
        "Total Revenue",
        "Gross Profit",
        "Operating Income",
        "EBIT",
        "EBITDA",
        "Pretax Income",
        "Tax Provision",
        "Net Income",
        "Net Income Common Stockholders",
        "Basic EPS",
        "Diluted EPS",
        "Diluted Average Shares",
        "Research And Development",
        "Interest Expense",
    ],
    "balance_sheet": [
        "Total Assets",
        "Current Assets",
        "Cash And Cash Equivalents",
        "Cash Cash Equivalents And Short Term Investments",
        "Inventory",
        "Total Liabilities Net Minority Interest",
        "Current Liabilities",
        "Total Debt",
        "Long Term Debt",
        "Net Debt",
        "Stockholders Equity",
        "Total Equity Gross Minority Interest",
        "Working Capital",
        "Invested Capital",
        "Ordinary Shares Number",
    ],
    "cash_flow": [
        "Operating Cash Flow",
        "Investing Cash Flow",
        "Financing Cash Flow",
        "Free Cash Flow",
        "Capital Expenditure",
        "Depreciation And Amortization",
        "Cash Dividends Paid",
        "Repurchase Of Capital Stock",
        "Issuance Of Debt",
        "Repayment Of Debt",
        "End Cash Position",
    ],
}


def _fetch_statement(symbol: str, statement: str, frequency: str):
    """Fetch one financial statement for a symbol from Yahoo Finance.

    Arguments:
        symbol (str): Yahoo symbol, e.g. "7203.T".
        statement (str): "income", "balance_sheet" or "cash_flow".
        frequency (str): "annual", "quarterly" or "ttm".

    Returns:
        pd.DataFrame: Line items as rows and period-end dates as columns.
    """
    ticker = get_ticker(symbol)
    freq = {"annual": "yearly", "quarterly": "quarterly", "ttm": "trailing"}[frequency]
    if statement == "income":
        return ticker.get_income_stmt(freq=freq, pretty=True)
    if statement == "balance_sheet":
        return ticker.get_balance_sheet(freq=freq, pretty=True)
    return ticker.get_cash_flow(freq=freq, pretty=True)


@tool(
    annotations=ToolAnnotations(title="Get Financial Statements", readOnlyHint=True, openWorldHint=True),
    description=(
        "Return income statement, balance sheet or cash flow for a Japanese listed equity. Periods are labelled by "
        "period-end date; most Japanese companies have a fiscal year ending in March. Values are in the financial "
        "currency (normally JPY, full yen, not millions)."
    ),
    tags={"fundamentals"},
    timeout=45.0,
)
async def get_financial_statements(
    query: JapaneseEquityIdentifier,
    context: Context,
    statement: Annotated[Statement, Field(description="Which statement to return.")] = "income",
    frequency: Annotated[
        Frequency,
        Field(description="annual (fiscal years), quarterly, or ttm (trailing twelve months; not for balance_sheet)."),
    ] = "annual",
    periods: Annotated[int, Field(description="Maximum number of most recent periods to return.", ge=1, le=8)] = 4,
    detail: Annotated[
        Literal["summary", "full"],
        Field(description="summary returns key line items only; full returns every line item Yahoo provides."),
    ] = "summary",
) -> dict[str, Any]:
    """Return income statement, balance sheet or cash flow.

    Arguments:
        query (str): Company name or Japan stock ticker, validated by the equity middleware.
        context (Context): Request context carrying the validated equity.
        statement (str): Which statement to return.
        frequency (str): annual (fiscal years), quarterly, or ttm (trailing twelve months; not for balance_sheet).
        periods (int): Maximum number of most recent periods to return.
        detail (str): "summary" for key line items only, "full" for every line item Yahoo provides.

    Returns:
        dict[str, Any]: Company header, `statement`, `frequency` and `periods`, newest first, each with its
            period end and line items; an empty list with a message when no data exists.

    Raises:
        ToolError: If `ttm` is requested for a balance sheet or the data cannot be fetched.
    """
    if statement == "balance_sheet" and frequency == "ttm":
        raise ToolError("ttm is only available for income and cash_flow statements.")

    equity = await get_validated_equity(context)
    frame = await fetch("financial statements", _fetch_statement, equity["symbol"], statement, frequency)

    result = equity_header(query, equity)
    financial_currency = equity_info(equity).get("financialCurrency")
    if isinstance(financial_currency, str) and financial_currency:
        result["financial_currency"] = financial_currency
    result.update({"statement": statement, "frequency": frequency})

    if frame is None or frame.empty:
        result.update({"periods": [], "message": "No financial statement data is available for this company."})
        return result

    if detail == "summary":
        wanted = [item for item in _SUMMARY_ITEMS[statement] if item in frame.index]
        frame = frame.loc[wanted]

    columns = sorted(frame.columns, reverse=True)[:periods]
    result["periods"] = [
        {
            "period_end": column.strftime("%Y-%m-%d") if hasattr(column, "strftime") else str(column),
            "items": {
                str(item): converted
                for item, value in frame[column].items()
                if (converted := to_jsonable(value)) is not None
            },
        }
        for column in columns
    ]
    return result


def _fetch_dividends(symbol: str):
    """Fetch dividend and stock split history for a symbol from Yahoo Finance.

    Arguments:
        symbol (str): Yahoo symbol, e.g. "7203.T".

    Returns:
        tuple[pd.Series, pd.Series]: Dividends per share and split ratios, both indexed by date.
    """
    ticker = get_ticker(symbol)
    return ticker.dividends, ticker.splits


@tool(
    annotations=ToolAnnotations(title="Get Dividends", readOnlyHint=True, openWorldHint=True),
    description=(
        "Return dividend yield and payout, dividend history, annual totals and stock splits for a Japanese listed "
        "equity. Dividend amounts are per share in JPY. Japanese companies usually pay interim and final "
        "dividends."
    ),
    tags={"fundamentals"},
    timeout=30.0,
)
async def get_dividends(
    query: JapaneseEquityIdentifier,
    context: Context,
    limit: Annotated[
        int,
        Field(description="Maximum number of most recent individual dividend payments to return.", ge=1, le=60),
    ] = 12,
    annual_years: Annotated[
        int,
        Field(
            description="Number of most recent calendar years to include in the annual dividend totals.",
            ge=1,
            le=30,
        ),
    ] = 10,
) -> dict[str, Any]:
    """Return dividend yield and payout, dividend history, annual totals and stock splits.

    Arguments:
        query (str): Company name or Japan stock ticker, validated by the equity middleware.
        context (Context): Request context carrying the validated equity.
        limit (int): Maximum number of most recent individual dividend payments to return.
        annual_years (int): Number of most recent calendar years to include in the annual dividend totals.

    Returns:
        dict[str, Any]: Company header, `summary`, `notes`, `history`, `annual_totals` and `splits`, with a
            message when no dividend history exists.
    """
    equity = await get_validated_equity(context)
    info = equity_info(equity)
    dividends, splits = await fetch("dividend history", _fetch_dividends, equity["symbol"])

    result = equity_header(query, equity)
    summary = pick_fields(info, _DIVIDEND_FIELDS)
    if (ex_date := epoch_to_date(info.get("exDividendDate"))) is not None:
        summary["next_or_last_ex_dividend_date"] = ex_date
    result["summary"] = summary
    result["notes"] = [
        "dividend_yield_pct and five_year_avg_dividend_yield_pct are percentages (2.88 means 2.88%); "
        "payout_ratio is a fraction.",
        "annual_totals are grouped by calendar year of the ex-dividend date, not fiscal year.",
    ]

    if dividends is None or dividends.empty:
        result.update({"history": [], "annual_totals": [], "message": "No dividend history is available."})
    else:
        dividends = dividends[dividends > 0]
        result["history"] = [
            {"ex_date": timestamp.strftime("%Y-%m-%d"), "amount": round(float(amount), 4)}
            for timestamp, amount in dividends.tail(limit)[::-1].items()
        ]
        totals = dividends.groupby(dividends.index.year).sum().tail(annual_years)
        result["annual_totals"] = [
            {"year": int(year), "total": round(float(total), 4)} for year, total in totals[::-1].items()
        ]

    result["splits"] = (
        []
        if splits is None or splits.empty
        else [
            {"date": timestamp.strftime("%Y-%m-%d"), "ratio": round(float(ratio), 6)}
            for timestamp, ratio in splits[splits > 0][::-1].items()
        ]
    )
    return result
