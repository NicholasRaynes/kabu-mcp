"""Kabu MCP server entrypoint: authentication, tool registration and HTTP startup."""

import argparse
import os

from fastmcp import FastMCP
from fastmcp.server.auth import OAuthProxy
from fastmcp.server.auth.providers.jwt import JWTVerifier

from src.middleware import JapaneseEquityValidationMiddleware
from src.tools.analysts import get_analyst_estimates, get_analyst_ratings, get_earnings_calendar
from src.tools.company_profile import get_company_profile
from src.tools.comparison import compare_equities
from src.tools.financials import (
    get_dividends,
    get_financial_statements,
    get_key_ratios,
    get_valuation_metrics,
)
from src.tools.holders import get_holders, get_share_count_history
from src.tools.market import (
    get_market_summary,
    get_sector_overview,
    screen_japan_equities,
    search_equities,
)
from src.tools.news import search_news
from src.tools.quotes import get_price_history, get_quote

# Scopes advertised in protected-resource metadata and in the 401 challenge. They must match,
# otherwise VS Code sees a scope change and restarts the auth flow repeatedly. Not enforced on tokens.
OAUTH_SCOPES = ["openid", "email", "profile", "offline_access"]


class KabuOAuthProxy(OAuthProxy):
    """OAuth proxy that always advertises the same scopes in its 401 challenge."""

    def get_challenge_scopes(self, required_scopes: list[str] | None = None) -> list[str]:
        """Return the scopes to advertise in the 401 challenge.

        Arguments:
            required_scopes (list[str] | None): Scopes required by the endpoint, if it specifies any.

        Returns:
            list[str]: `required_scopes` when given, otherwise the server's OAUTH_SCOPES.
        """
        return list(OAUTH_SCOPES) if required_scopes is None else required_scopes


_supabase_auth_url = os.environ["SUPABASE_PROJECT_URL"].rstrip("/") + "/auth/v1"

# This server acts as the OAuth authorization server that MCP clients see (so clients display
# BASE_URL's host instead of the Supabase project domain) and delegates the actual sign-in to
# Supabase's OAuth Server using a pre-registered confidential OAuth app.
auth = KabuOAuthProxy(
    upstream_authorization_endpoint=f"{_supabase_auth_url}/oauth/authorize",
    upstream_token_endpoint=f"{_supabase_auth_url}/oauth/token",
    upstream_client_id=os.environ["SUPABASE_OAUTH_CLIENT_ID"],
    upstream_client_secret=os.environ["SUPABASE_OAUTH_CLIENT_SECRET"],
    token_verifier=JWTVerifier(
        jwks_uri=f"{_supabase_auth_url}/.well-known/jwks.json",
        issuer=_supabase_auth_url,
        algorithm=os.environ["SUPABASE_JWT_ALGORITHM"],
        audience="authenticated",
    ),
    base_url=os.environ["BASE_URL"],
    valid_scopes=OAUTH_SCOPES,
    forward_resource=False,  # Supabase Auth does not support RFC 8707 resource indicators
)

mcp = FastMCP(
    "Kabu MCP",
    instructions=(
        "Company-level tools accept Japanese listed equity company names or Japanese stock tickers only. "
        "Use a more specific name or ticker if a company name is ambiguous (search_equities can list candidates). "
        "Prices and financials are in JPY; fiscal years commonly end in March."
    ),
    auth=auth,
)

# Tools that take a single company name/ticker argument.
COMPANY_TOOLS = [
    search_news,
    get_company_profile,
    get_quote,
    get_price_history,
    get_valuation_metrics,
    get_key_ratios,
    get_financial_statements,
    get_dividends,
    get_analyst_ratings,
    get_analyst_estimates,
    get_earnings_calendar,
    get_holders,
    get_share_count_history,
]
# Tools that take a list of company names/tickers.
MULTI_COMPANY_TOOLS = [compare_equities]
# Market-level tools with no company argument.
MARKET_TOOLS = [get_market_summary, get_sector_overview, screen_japan_equities, search_equities]

mcp.add_middleware(
    JapaneseEquityValidationMiddleware(
        tool_argument_map={fn.__name__: "query" for fn in COMPANY_TOOLS},
        list_argument_map={fn.__name__: "queries" for fn in MULTI_COMPANY_TOOLS},
        exempt_tools={fn.__name__ for fn in MARKET_TOOLS},
    )
)
for fn in (*COMPANY_TOOLS, *MULTI_COMPANY_TOOLS, *MARKET_TOOLS):
    mcp.add_tool(fn)


def main() -> None:
    """Parse command-line options and run the server over streamable HTTP only (stdio is unsupported).

    Arguments:
        None.

    Returns:
        None: Blocks while the server runs.
    """
    parser = argparse.ArgumentParser(description="Kabu MCP server (streamable HTTP only)")
    parser.add_argument("--host", default="127.0.0.1", help="HTTP bind address (use 0.0.0.0 in containers)")
    parser.add_argument("--port", type=int, default=8000)
    args = parser.parse_args()

    mcp.run(transport="streamable-http", host=args.host, port=args.port)


if __name__ == "__main__":
    main()
