"""Shared definitions for read-only Yahoo Finance tools."""

import asyncio
import math
from collections.abc import Callable, Mapping
from datetime import date, datetime, timezone
from typing import Annotated, Any, TypeVar

import numpy as np
import pandas as pd
from fastmcp import Context
from fastmcp.exceptions import ToolError
from pydantic import Field


T = TypeVar("T")

JapaneseEquityIdentifier = Annotated[
    str,
    Field(
        description="Company name or Japan stock ticker, e.g. 'Toyota' or '7203'.",
        min_length=1,
    ),
]


async def get_validated_equity(context: Context) -> dict[str, Any]:
    """Return the equity data resolved by request middleware.

    Arguments:
        context (Context): Request context holding validated state.

    Returns:
        dict[str, Any]: The equity's "symbol", "name" and "info".

    Raises:
        ToolError: If no validated equity is present.
    """
    equity = await context.get_state("japanese_equity")
    if not isinstance(equity, dict):
        raise ToolError("Validated company data is unavailable. Please try again.")
    return equity


async def get_validated_equities(context: Context) -> list[dict[str, Any]]:
    """Return the equities resolved by request middleware for multi-company tools.

    Arguments:
        context (Context): Request context holding validated state.

    Returns:
        list[dict[str, Any]]: One "symbol"/"name"/"info" dict per requested company.

    Raises:
        ToolError: If no validated equities are present.
    """
    equities = await context.get_state("japanese_equities")
    if not isinstance(equities, list) or not all(isinstance(item, dict) for item in equities):
        raise ToolError("Validated company data is unavailable. Please try again.")
    return equities


async def fetch(label: str, func: Callable[..., T], *args: Any, **kwargs: Any) -> T:
    """Run a blocking yfinance call off the event loop and surface failures as ToolError.

    Arguments:
        label (str): Short description of the data, used in the error message.
        func (Callable[..., T]): Blocking function to run in a worker thread.
        *args (Any): Positional arguments for `func`.
        **kwargs (Any): Keyword arguments for `func`.

    Returns:
        T: Whatever `func` returns.

    Raises:
        ToolError: If `func` raises.
    """
    try:
        return await asyncio.to_thread(func, *args, **kwargs)
    except ToolError:
        raise
    except Exception as exc:
        raise ToolError(f"Failed to fetch {label}: {exc}") from exc


def to_jsonable(value: Any) -> Any:
    """Convert pandas/numpy/datetime values into JSON-safe Python values (NaN/inf become None).

    Arguments:
        value (Any): Scalar, container, DataFrame, Series or array to convert.

    Returns:
        Any: The value with containers converted recursively, dates as ISO strings, and
            non-finite numbers as None.
    """
    if value is None or isinstance(value, (bool, str)):
        return value
    if isinstance(value, Mapping):
        return {str(key): to_jsonable(item) for key, item in value.items()}
    if isinstance(value, pd.DataFrame):
        return frame_to_records(value)
    if isinstance(value, pd.Series):
        return {str(key): to_jsonable(item) for key, item in value.items()}
    if isinstance(value, np.ndarray):
        return [to_jsonable(item) for item in value.tolist()]
    if isinstance(value, (list, tuple, set)):
        return [to_jsonable(item) for item in value]
    if isinstance(value, np.generic):
        value = value.item()
    if pd.isna(value):
        return None
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    if isinstance(value, float):
        return value if math.isfinite(value) else None
    if isinstance(value, int):
        return value
    return str(value)


def frame_to_records(
    frame: pd.DataFrame | None,
    index_key: str | None = None,
    max_rows: int | None = None,
) -> list[dict[str, Any]]:
    """Convert a DataFrame to a list of records, keeping the index and dropping empty values.

    Arguments:
        frame (pd.DataFrame | None): Table to convert.
        index_key (str | None): Name for the index column in each record; defaults to the index name.
        max_rows (int | None): Keep only the first rows up to this count.

    Returns:
        list[dict[str, Any]]: One JSON-safe dict per row, without None values; empty for no data.
    """
    if frame is None or frame.empty:
        return []
    if max_rows is not None:
        frame = frame.head(max_rows)
    if isinstance(frame.index, pd.RangeIndex) and index_key is None:
        flat = frame.reset_index(drop=True)
    else:
        flat = frame.rename_axis(index_key or frame.index.name or "index").reset_index()
    records = []
    for row in flat.to_dict("records"):
        cleaned = {str(key): to_jsonable(value) for key, value in row.items()}
        records.append({key: value for key, value in cleaned.items() if value is not None})
    return records


def pick_fields(source: Mapping[str, Any], mapping: Mapping[str, str]) -> dict[str, Any]:
    """Select scalar, non-empty values from a source mapping under new names.

    Arguments:
        source (Mapping[str, Any]): Mapping to read from, e.g. Yahoo's info dict.
        mapping (Mapping[str, str]): Output key to source key.

    Returns:
        dict[str, Any]: `{output_key: value}` for string and numeric values only.
    """
    picked: dict[str, Any] = {}
    for output_key, source_key in mapping.items():
        value = to_jsonable(source.get(source_key))
        if isinstance(value, (str, int, float)) and not isinstance(value, bool) and value != "":
            picked[output_key] = value
    return picked


def epoch_to_iso(value: Any) -> str | None:
    """Convert a Unix timestamp in seconds to an ISO-8601 UTC string.

    Arguments:
        value (Any): Timestamp in seconds since the epoch.

    Returns:
        str | None: ISO-8601 UTC string, or None when `value` is not a number.
    """
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return datetime.fromtimestamp(value, tz=timezone.utc).isoformat()
    return None


def epoch_to_date(value: Any) -> str | None:
    """Convert a Unix timestamp in seconds to a UTC calendar date.

    Arguments:
        value (Any): Timestamp in seconds since the epoch.

    Returns:
        str | None: Date as YYYY-MM-DD, or None when `value` is not a number.
    """
    iso = epoch_to_iso(value)
    return iso[:10] if iso else None


def equity_info(equity: Mapping[str, Any]) -> Mapping[str, Any]:
    """Return the Yahoo info record of a validated equity.

    Arguments:
        equity (Mapping[str, Any]): Validated equity state.

    Returns:
        Mapping[str, Any]: The "info" mapping, or an empty dict when it is missing.
    """
    info = equity.get("info")
    return info if isinstance(info, Mapping) else {}


def equity_header(query: str, equity: Mapping[str, Any]) -> dict[str, Any]:
    """Build the identification fields included in every company-level result.

    Arguments:
        query (str): The identifier as the caller supplied it.
        equity (Mapping[str, Any]): Validated equity state.

    Returns:
        dict[str, Any]: Requested identifier, symbol, name, currency (when known) and Yahoo source URL.
    """
    symbol = equity.get("symbol", "")
    header: dict[str, Any] = {
        "requested_identifier": query,
        "symbol": symbol,
        "name": equity.get("name"),
    }
    currency = equity_info(equity).get("currency")
    if isinstance(currency, str) and currency:
        header["currency"] = currency
    header["source_url"] = f"https://finance.yahoo.com/quote/{symbol}"
    return header
