"""Cross-tool request validation for Japanese equity identifiers."""

import asyncio
from collections.abc import Callable, Iterable
from typing import Any

from fastmcp.exceptions import ToolError
from fastmcp.server.middleware import Middleware, MiddlewareContext

from src.japanese_equity_validation import (
    EquityValidationError,
    EquityValidationUnavailable,
    JapaneseEquity,
    resolve_japanese_equity,
)


def _equity_state(equity: JapaneseEquity) -> dict[str, Any]:
    """Convert a verified equity into the dict stored in request state.

    Arguments:
        equity (JapaneseEquity): The verified equity.

    Returns:
        dict[str, Any]: Its "symbol", "name" and "info".
    """
    return {"symbol": equity.symbol, "name": equity.name, "info": equity.info}


class JapaneseEquityValidationMiddleware(Middleware):
    """Validate each tool's configured Japanese-equity argument(s).

    Every tool must be registered in exactly one of:
    - `tool_argument_map`: tool name -> name of a single string argument (state key `japanese_equity`).
    - `list_argument_map`: tool name -> name of a list-of-strings argument (state key `japanese_equities`).
    - `exempt_tools`: market-level tools that take no company identifier.
    Tools that are not registered are rejected.
    """

    def __init__(
        self,
        tool_argument_map: dict[str, str] | None = None,
        list_argument_map: dict[str, str] | None = None,
        exempt_tools: Iterable[str] = (),
        resolver: Callable[[str], JapaneseEquity] = resolve_japanese_equity,
        validation_timeout: float = 10.0,
        max_list_items: int = 5,
    ) -> None:
        """Configure which tools are validated and how.

        Arguments:
            tool_argument_map (dict[str, str] | None): Tool name to its single company argument name.
            list_argument_map (dict[str, str] | None): Tool name to its list-of-companies argument name.
            exempt_tools (Iterable[str]): Names of tools that skip validation.
            resolver (Callable[[str], JapaneseEquity]): Resolves one identifier to a verified equity.
            validation_timeout (float): Seconds allowed for each resolution.
            max_list_items (int): Maximum number of identifiers accepted by list-argument tools.

        Returns:
            None
        """
        self.tool_argument_map = tool_argument_map or {}
        self.list_argument_map = list_argument_map or {}
        self.exempt_tools = frozenset(exempt_tools)
        self.resolver = resolver
        self.validation_timeout = validation_timeout
        self.max_list_items = max_list_items

    async def _resolve(self, value: str) -> JapaneseEquity:
        """Resolve one identifier off the event loop, converting failures into tool errors.

        Arguments:
            value (str): Company name or stock ticker supplied by the caller.

        Returns:
            JapaneseEquity: The verified equity.

        Raises:
            ToolError: If validation fails, times out or the lookup is unavailable.
        """
        try:
            return await asyncio.wait_for(
                asyncio.to_thread(self.resolver, value),
                timeout=self.validation_timeout,
            )
        except (EquityValidationError, EquityValidationUnavailable) as exc:
            raise ToolError(str(exc)) from exc
        except TimeoutError as exc:
            raise ToolError("Japanese equity lookup timed out. Please try again.") from exc
        except Exception as exc:
            raise ToolError("Japanese equity lookup is temporarily unavailable.") from exc

    async def on_call_tool(self, context: MiddlewareContext, call_next):
        """Validate the tool call's company argument(s), store the result in state, then run the tool.

        Arguments:
            context (MiddlewareContext): The tool call being processed.
            call_next (Callable): Continues to the next middleware or the tool itself.

        Returns:
            Any: The tool result produced by `call_next`.

        Raises:
            ToolError: If an argument is invalid or the tool has no validation policy.
        """
        tool_name = context.message.name
        if tool_name in self.exempt_tools:
            return await call_next(context)

        arguments = context.message.arguments or {}
        ctx = context.fastmcp_context

        if (argument_name := self.tool_argument_map.get(tool_name)) is not None:
            value = arguments.get(argument_name)
            if not isinstance(value, str):
                raise ToolError("Provide a Japanese equity company name or stock ticker.")
            equity = await self._resolve(value)
            if ctx:
                await ctx.set_state("japanese_equity", _equity_state(equity))

        elif (argument_name := self.list_argument_map.get(tool_name)) is not None:
            values = arguments.get(argument_name)
            if (
                not isinstance(values, list)
                or not values
                or len(values) > self.max_list_items
                or not all(isinstance(item, str) for item in values)
            ):
                raise ToolError(
                    f"Provide between 1 and {self.max_list_items} Japanese equity company names or stock tickers."
                )
            # Resolve sequentially: concurrent cold-start lookups race inside yfinance's cookie/crumb setup.
            equities = []
            for item in values:
                equities.append(await self._resolve(item))
            if ctx:
                await ctx.set_state("japanese_equities", [_equity_state(equity) for equity in equities])

        else:
            raise ToolError("Tool is not configured with a Japanese-equity validation policy.")

        return await call_next(context)
