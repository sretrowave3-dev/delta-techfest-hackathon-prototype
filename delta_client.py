"""Async Delta Exchange REST API v2 client with HMAC-SHA256 request signing."""

from __future__ import annotations

import hashlib
import hmac
import json
import time
from typing import Any, Optional
from urllib.parse import urlencode

import httpx

from config import Settings


class DeltaAPIError(Exception):
    """Raised when Delta Exchange returns an error or network failure occurs."""

    def __init__(self, message: str, status_code: int = 502, details: Any = None) -> None:
        super().__init__(message)
        self.message = message
        self.status_code = status_code
        self.details = details


class DeltaSymbolNotFoundError(DeltaAPIError):
    """Raised when the requested trading symbol does not exist on Delta Exchange."""

    def __init__(self, symbol: str) -> None:
        super().__init__(
            message=f"Symbol '{symbol}' was not found on Delta Exchange.",
            status_code=404,
        )


class DeltaAuthMissingError(DeltaAPIError):
    """Raised when an authenticated operation is attempted without API credentials."""

    def __init__(self, action: str = "authenticated Delta API call") -> None:
        super().__init__(
            message=f"DELTA_API_KEY and DELTA_API_SECRET are required for {action}.",
            status_code=401,
        )


def generate_hmac_signature(
    method: str,
    path: str,
    query_string: str,
    payload: str,
    api_secret: str,
    timestamp: Optional[str] = None,
) -> tuple[str, str]:
    """Generate Delta Exchange v2 HMAC-SHA256 signature and timestamp.

    Signature pre-hash string order required by Delta Exchange:
        method + timestamp + path + query_string + payload
    where `query_string` includes the leading `?` when non-empty.
    """
    ts = timestamp or str(int(time.time()))
    signature_data = f"{method.upper()}{ts}{path}{query_string}{payload}"
    signature = hmac.new(
        api_secret.encode("utf-8"),
        signature_data.encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()
    return signature, ts


def serialize_payload(payload_dict: Optional[dict[str, Any]]) -> str:
    """Serialize request body with compact JSON separators to match HMAC signature."""
    if not payload_dict:
        return ""
    clean_dict = {k: v for k, v in payload_dict.items() if v is not None}
    return json.dumps(clean_dict, separators=(",", ":"))


def mask_api_key(api_key: str) -> str:
    """Return a safely masked representation of an API key for logs and UI previews."""
    key = api_key.strip()
    if not key:
        return "not-configured"
    if len(key) <= 6:
        return "*" * len(key)
    return f"{key[:4]}...{key[-4:]}"


class DeltaExchangeClient:
    """Asynchronous client for Delta Exchange India / Global REST v2 APIs."""

    def __init__(self, settings: Settings, transport: Optional[httpx.AsyncBaseTransport] = None) -> None:
        self.settings = settings
        self.base_url = settings.delta_base_url.rstrip("/")
        self._client = httpx.AsyncClient(
            base_url=self.base_url,
            timeout=httpx.Timeout(settings.http_timeout_seconds),
            headers={"Accept": "application/json", "User-Agent": "DeltaGuard/1.0"},
            transport=transport,
        )

    async def close(self) -> None:
        """Close the underlying HTTP connection pool."""
        await self._client.aclose()

    def build_signed_headers(
        self,
        method: str,
        path: str,
        query_string: str = "",
        payload_str: str = "",
        timestamp: Optional[str] = None,
    ) -> dict[str, str]:
        """Build Delta Exchange HMAC-SHA256 authentication headers."""
        if not self.settings.has_delta_credentials:
            raise DeltaAuthMissingError(f"{method.upper()} {path}")

        signature, ts = generate_hmac_signature(
            method=method,
            path=path,
            query_string=query_string,
            payload=payload_str,
            api_secret=self.settings.delta_api_secret,
            timestamp=timestamp,
        )
        headers = {
            "api-key": self.settings.delta_api_key,
            "timestamp": ts,
            "signature": signature,
        }
        if payload_str:
            headers["Content-Type"] = "application/json"
        return headers

    def preview_order_signature(
        self,
        order_payload: dict[str, Any],
        path: str = "/v2/orders",
        method: str = "POST",
    ) -> dict[str, Any]:
        """Build and optionally sign an order payload without submitting it."""
        payload_str = serialize_payload(order_payload)
        ts = str(int(time.time()))
        if self.settings.has_delta_credentials:
            signature, ts = generate_hmac_signature(
                method=method,
                path=path,
                query_string="",
                payload=payload_str,
                api_secret=self.settings.delta_api_secret,
                timestamp=ts,
            )
            return {
                "endpoint": f"{self.base_url}{path}",
                "method": method,
                "timestamp": ts,
                "api_key_masked": mask_api_key(self.settings.delta_api_key),
                "signature_hex": signature,
                "signed": True,
                "note": "Signed with configured DELTA_API_KEY / DELTA_API_SECRET using HMAC-SHA256.",
            }
        return {
            "endpoint": f"{self.base_url}{path}",
            "method": method,
            "timestamp": ts,
            "api_key_masked": "not-configured",
            "signature_hex": None,
            "signed": False,
            "note": (
                "Payload formatted for /v2/orders. Add DELTA_API_KEY & DELTA_API_SECRET in .env "
                "to attach live HMAC-SHA256 signature."
            ),
        }

    async def _request(
        self,
        method: str,
        path: str,
        params: Optional[dict[str, Any]] = None,
        json_body: Optional[dict[str, Any]] = None,
        authenticated: bool = False,
    ) -> Any:
        """Execute an HTTP request against Delta Exchange v2 API and unwrap `result`."""
        query_string = f"?{urlencode(params)}" if params else ""
        payload_str = serialize_payload(json_body)
        headers: dict[str, str] = {}

        if authenticated:
            headers = self.build_signed_headers(
                method=method,
                path=path,
                query_string=query_string,
                payload_str=payload_str,
            )
        elif payload_str:
            headers["Content-Type"] = "application/json"

        url = f"{path}{query_string}"
        try:
            response = await self._client.request(
                method=method.upper(),
                url=url,
                content=payload_str.encode("utf-8") if payload_str else None,
                headers=headers,
            )
        except httpx.TimeoutException as exc:
            raise DeltaAPIError(
                f"Delta Exchange request timed out for {path}: {exc}",
                status_code=504,
            ) from exc
        except httpx.RequestError as exc:
            raise DeltaAPIError(
                f"Network error contacting Delta Exchange ({self.base_url}{path}): {exc}",
                status_code=502,
            ) from exc

        try:
            data = response.json()
        except ValueError as exc:
            raise DeltaAPIError(
                f"Invalid JSON from Delta Exchange ({response.status_code}) at {path}",
                status_code=502,
            ) from exc

        if response.status_code == 404:
            raise DeltaAPIError(f"Resource not found on Delta Exchange: {path}", status_code=404, details=data)

        if response.status_code >= 400 or (isinstance(data, dict) and data.get("success") is False):
            err_msg = self._extract_error_message(data, response.status_code)
            raise DeltaAPIError(err_msg, status_code=response.status_code if response.status_code >= 400 else 400, details=data)

        if isinstance(data, dict) and "result" in data:
            return data["result"]
        return data

    @staticmethod
    def _extract_error_message(data: Any, status_code: int) -> str:
        if isinstance(data, dict):
            error = data.get("error")
            if isinstance(error, dict):
                code = error.get("code", "")
                msg = error.get("message") or error.get("context") or str(error)
                return f"Delta API error ({status_code}) [{code}]: {msg}"
            if error:
                return f"Delta API error ({status_code}): {error}"
            if data.get("message"):
                return f"Delta API error ({status_code}): {data['message']}"
        return f"Delta API request failed with status {status_code}"

    async def get_products(self, contract_types: Optional[str] = None) -> list[dict[str, Any]]:
        """Fetch live contract specifications from `GET /v2/products`."""
        params = {"contract_types": contract_types} if contract_types else None
        result = await self._request("GET", "/v2/products", params=params)
        return result if isinstance(result, list) else []

    async def get_product(self, symbol: str) -> dict[str, Any]:
        """Fetch a single product's margin & tick specification from `GET /v2/products/{symbol}`."""
        try:
            result = await self._request("GET", f"/v2/products/{symbol}")
        except DeltaAPIError as exc:
            if exc.status_code == 404:
                raise DeltaSymbolNotFoundError(symbol) from exc
            raise
        if not isinstance(result, dict) or not result:
            raise DeltaSymbolNotFoundError(symbol)
        return result

    async def get_tickers(self, contract_types: Optional[str] = None) -> list[dict[str, Any]]:
        """Fetch live tickers from `GET /v2/tickers`."""
        params = {"contract_types": contract_types} if contract_types else None
        result = await self._request("GET", "/v2/tickers", params=params)
        return result if isinstance(result, list) else []

    async def get_ticker(self, symbol: str) -> dict[str, Any]:
        """Fetch live ticker snapshot for a symbol from `GET /v2/tickers/{symbol}`."""
        try:
            result = await self._request("GET", f"/v2/tickers/{symbol}")
        except DeltaAPIError as exc:
            if exc.status_code == 404:
                raise DeltaSymbolNotFoundError(symbol) from exc
            raise
        if not isinstance(result, dict) or not result:
            raise DeltaSymbolNotFoundError(symbol)
        return result

    async def get_l2_orderbook(self, symbol: str) -> dict[str, Any]:
        """Fetch live Level-2 orderbook depth from `GET /v2/l2orderbook/{symbol}`."""
        try:
            result = await self._request("GET", f"/v2/l2orderbook/{symbol}")
        except DeltaAPIError as exc:
            if exc.status_code == 404:
                raise DeltaSymbolNotFoundError(symbol) from exc
            raise
        if not isinstance(result, dict):
            raise DeltaSymbolNotFoundError(symbol)
        return result

    async def get_margined_positions(self) -> list[dict[str, Any]]:
        """Fetch authenticated open margined positions from `GET /v2/positions/margined`."""
        result = await self._request("GET", "/v2/positions/margined", authenticated=True)
        return result if isinstance(result, list) else []

    async def place_order(self, order_payload: dict[str, Any]) -> dict[str, Any]:
        """Submit a real signed order to `POST /v2/orders`.

        Callers must enforce `DRY_RUN` checks before invoking this method.
        """
        result = await self._request(
            "POST",
            "/v2/orders",
            json_body=order_payload,
            authenticated=True,
        )
        return result if isinstance(result, dict) else {"result": result}
