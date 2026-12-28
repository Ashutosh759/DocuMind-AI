from uuid import UUID

import jwt
from jwt import PyJWKClient
from jwt.exceptions import PyJWKClientError, PyJWTError

from app.core.config import Settings


class TokenVerificationError(ValueError):
    """Raised when a Supabase access token is missing or invalid."""


class SupabaseTokenVerifier:
    def __init__(self, settings: Settings) -> None:
        if not settings.supabase_jwks_url or not settings.supabase_jwt_issuer:
            raise ValueError("Supabase JWT verification is not configured")
        self.issuer = settings.supabase_jwt_issuer
        self.client = PyJWKClient(
            settings.supabase_jwks_url,
            cache_jwk_set=True,
            lifespan=300,
            timeout=5,
        )

    def verify(self, token: str) -> UUID:
        if not token or len(token) > 16384:
            raise TokenVerificationError("Invalid access token")
        try:
            signing_key = self.client.get_signing_key_from_jwt(token)
            claims = jwt.decode(
                token,
                signing_key.key,
                algorithms=["ES256", "RS256"],
                audience="authenticated",
                issuer=self.issuer,
                options={"require": ["exp", "iat", "sub", "iss", "aud"]},
            )
            if claims.get("role") != "authenticated":
                raise TokenVerificationError("The token is not an authenticated user token")
            return UUID(str(claims["sub"]))
        except TokenVerificationError:
            raise
        except (PyJWTError, PyJWKClientError, KeyError, TypeError, ValueError) as exc:
            raise TokenVerificationError("The access token is invalid or expired") from exc
