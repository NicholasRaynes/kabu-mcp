"""
Kabu MCP server entrypoint.
"""

import argparse
import os

from fastmcp import FastMCP
from fastmcp.server.auth import OAuthProxy
from fastmcp.server.auth.providers.jwt import JWTVerifier

from src.middleware import JapaneseEquityValidationMiddleware
from src.tools.company_profile import get_company_profile
from src.tools.news import search_news

# Scopes advertised in protected-resource metadata and in the 401 challenge. They must match,
# otherwise VS Code sees a scope change and restarts the auth flow repeatedly. Not enforced on tokens.
OAUTH_SCOPES = ["openid", "email", "profile", "offline_access"]


class KabuOAuthProxy(OAuthProxy):
    def get_challenge_scopes(self, required_scopes: list[str] | None = None) -> list[str]:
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
        "Tools accept Japanese listed equity company names or Japanese stock tickers only. "
        "Use a more specific name or ticker if a company name is ambiguous."
    ),
    auth=auth,
)
mcp.add_middleware(
    JapaneseEquityValidationMiddleware(
        tool_argument_map={
            "search_news": "query",
            "get_company_profile": "query",
        },
    )
)
mcp.add_tool(search_news)
mcp.add_tool(get_company_profile)


def main() -> None:
    """Run over streamable HTTP only (stdio is intentionally unsupported)."""
    parser = argparse.ArgumentParser(description="Kabu MCP server (streamable HTTP only)")
    parser.add_argument("--host", default="127.0.0.1", help="HTTP bind address (use 0.0.0.0 in containers)")
    parser.add_argument("--port", type=int, default=8000)
    args = parser.parse_args()

    mcp.run(transport="streamable-http", host=args.host, port=args.port)


if __name__ == "__main__":
    main()
