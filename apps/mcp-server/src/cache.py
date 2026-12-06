"""Short-lived cache of yfinance Ticker objects.

Equity validation and the tools that run afterwards both need the same Ticker. Reusing one instance
for a short time avoids refetching `info` and the lazily loaded statements on every tool call.
"""

import threading
import time

import yfinance as yf


_TTL_SECONDS = 60.0
_MAX_ENTRIES = 256

_lock = threading.Lock()
_tickers: dict[str, tuple[float, yf.Ticker]] = {}


def get_ticker(symbol: str) -> yf.Ticker:
    """Return a Ticker for a symbol, reusing a recent instance when available.

    Arguments:
        symbol (str): Yahoo Finance symbol, e.g. "7203.T".

    Returns:
        yf.Ticker: A cached instance younger than the cache TTL, or a newly created one.
    """
    now = time.monotonic()
    with _lock:
        entry = _tickers.get(symbol)
        if entry is not None and now - entry[0] < _TTL_SECONDS:
            return entry[1]

        ticker = yf.Ticker(symbol)
        _tickers[symbol] = (now, ticker)

        if len(_tickers) > _MAX_ENTRIES:
            for key in [k for k, (created, _) in _tickers.items() if now - created >= _TTL_SECONDS]:
                del _tickers[key]
            while len(_tickers) > _MAX_ENTRIES:
                del _tickers[min(_tickers, key=lambda k: _tickers[k][0])]
        return ticker
