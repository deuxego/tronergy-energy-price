"""Tronergy API client — single file, zero dependencies, Python 3.9+.

Covers the Tronergy relay API (https://docs.tronergy.io):

  * public pricing, no key:        price(), price_history(), cheapest_hours()
  * relays, x-api-key:             estimate(), execute(), delegate_energy(),
                                   sponsored_broadcast(), wait()
  * operations and batches:        get_operation(), list_operations(),
                                   submit_batch(), get_batch(), retry_batch()
  * account:                       balance(), modes()
  * live status:                   stream()   (Server-Sent Events)

    from tronergy import Tronergy
    tg = Tronergy("omk_1a2b3c4d.<secret>")
    print(tg.price()["priceTrx"])                       # keyless, live
    op = tg.delegate_energy("TJRabPrwbZy45sbavfcjinPJC18kjpRTv8", 65000)
    print(tg.wait(op["operationId"])["status"])

Every response is returned as the parsed JSON dict. Errors raise TronergyError
with .status, .code (the API's `error` string), .message, .hint, .details.

Docs: https://docs.tronergy.io  ·  Source: https://github.com/deuxego/tronergy-energy-price/tree/main/sdk
"""

from __future__ import annotations

import json
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from typing import Any, Dict, Iterator, List, Optional

__version__ = "1.0.0"

DEFAULT_BASE_URL = "https://apiv2.tronergy.io"
_PUBLIC_RATE = "/api/relayer_tron/public/rate"
_PUBLIC_HISTORY = "/api/relayer_tron/public/price-history"
_ESTIMATE = "/api/chain_relayers/portal/estimate"
_EXECUTE = "/api/chain_relayers/portal/execute"
_OPERATIONS = "/api/chain_relayers/portal/operations"
_BATCH = "/api/chain_relayers/portal/batch"
_STREAM = "/api/chain_relayers/portal/stream"
_MODES = "/api/chain_relayers/portal/providers"
_BALANCE = "/api/gas_tank/portal/balance"

FINAL_STATUSES = frozenset({"completed", "failed", "voided", "expired"})
MODES = ("delegate_energy", "sponsored_broadcast", "token_pay", "trx_fee_token_pay", "sunswap_swap")


class TronergyError(Exception):
    """An API error. `code` is the API's `error` string; match on it."""

    def __init__(self, status: int, code: str, message: str = "", hint: Optional[str] = None,
                 details: Any = None, body: Any = None):
        self.status = status
        self.code = code
        self.message = message or code
        self.hint = hint
        self.details = details
        self.body = body
        text = f"[{status}] {code}: {self.message}" if self.message else f"[{status}] {code}"
        if hint:
            text += f" — {hint}"
        super().__init__(text)


def _clean(d: Dict[str, Any]) -> Dict[str, Any]:
    """Drop None values so optional fields are simply omitted from the request body."""
    return {k: v for k, v in d.items() if v is not None}


class Tronergy:
    def __init__(self, api_key: Optional[str] = None, base_url: str = DEFAULT_BASE_URL,
                 timeout: float = 30.0, max_retries: int = 2, user_agent: Optional[str] = None):
        self.api_key = api_key
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout
        self.max_retries = max_retries
        self.user_agent = user_agent or f"tronergy-python/{__version__}"

    # ------------------------------------------------------------------ transport

    def _headers(self, auth: bool, json_body: bool) -> Dict[str, str]:
        h = {"accept": "application/json", "user-agent": self.user_agent}
        if json_body:
            h["content-type"] = "application/json"
        if auth:
            if not self.api_key:
                raise TronergyError(0, "MISSING_API_KEY",
                                    "This call needs an API key. Create one at tronergy.io and pass it to Tronergy('omk_...'." )
            h["x-api-key"] = self.api_key
        return h

    def _url(self, path: str, params: Optional[Dict[str, Any]] = None) -> str:
        url = self.base_url + path
        if params:
            q = {k: v for k, v in params.items() if v is not None}
            if q:
                url += "?" + urllib.parse.urlencode(q)
        return url

    def _request(self, method: str, path: str, *, params: Optional[Dict[str, Any]] = None,
                 body: Optional[Dict[str, Any]] = None, auth: bool = True,
                 idempotent: bool = False) -> Any:
        """One API call with retry on 429 / 5xx. Retries on POST only when idempotent."""
        url = self._url(path, params)
        data = json.dumps(body).encode() if body is not None else None
        attempt = 0
        while True:
            req = urllib.request.Request(url, data=data, method=method,
                                         headers=self._headers(auth, body is not None))
            try:
                with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                    raw = resp.read()
                    return json.loads(raw) if raw else {}
            except urllib.error.HTTPError as e:
                raw = e.read()
                e.close()
                try:
                    payload = json.loads(raw) if raw else {}
                except ValueError:
                    payload = {"error": f"HTTP_{e.code}", "message": raw[:200].decode("utf-8", "replace")}
                # 429 means the request was rejected before doing anything, so any method may retry.
                # 5xx retries only for GET, or for POSTs that carry an idempotency key.
                retryable = e.code == 429 or (e.code >= 500 and (method == "GET" or idempotent))
                if retryable and attempt < self.max_retries:
                    wait = _retry_after(e.headers.get("Retry-After"), attempt)
                    time.sleep(wait)
                    attempt += 1
                    continue
                raise TronergyError(e.code, payload.get("error") or payload.get("code") or f"HTTP_{e.code}",
                                    payload.get("message", ""), payload.get("hint"),
                                    payload.get("details"), payload) from None
            except urllib.error.URLError as e:
                if attempt < self.max_retries and (method == "GET" or idempotent):
                    time.sleep(1.0 + attempt)
                    attempt += 1
                    continue
                raise TronergyError(0, "NETWORK_ERROR", str(e.reason)) from None

    # ------------------------------------------------------------------ public pricing (no key)

    def price(self, energy: int = 65000) -> Dict[str, Any]:
        """Live price for `energy` units. Keyless. e.g. price()["priceTrx"] -> '1.485299'."""
        return self._request("GET", _PUBLIC_RATE, params={"energy": energy}, auth=False)

    def price_history(self, hours: int = 48, energy: int = 65000) -> Dict[str, Any]:
        """Hourly price points for the last `hours` (1-168). Keyless."""
        return self._request("GET", _PUBLIC_HISTORY, params={"hours": hours, "energy": energy}, auth=False)

    def cheapest_hours(self, hours: int = 168, energy: int = 65000) -> Dict[str, Any]:
        """Summarise price_history: average per UTC hour, cheapest 2-hour window, dearest hour."""
        hist = self.price_history(hours=hours, energy=energy)
        buckets: Dict[int, List[float]] = {}
        for p in hist.get("points", []):
            if p.get("priceTrx") is None:
                continue
            # a `carried` point repeats the previous quote; it is not an observation
            if (p.get("basis") or "quote") != "quote":
                continue
            buckets.setdefault(int(str(p["time"])[11:13]), []).append(float(p["priceTrx"]))
        hourly = [{"utc_hour": h, "avg_trx": round(sum(v) / len(v), 6), "points": len(v)}
                  for h, v in sorted(buckets.items())]
        if not hourly:
            return {"hourly": [], "cheapest_hour": None, "cheapest_window": None, "dearest_hour": None}
        cheapest = min(hourly, key=lambda x: x["avg_trx"])
        dearest = max(hourly, key=lambda x: x["avg_trx"])
        by_hour = {x["utc_hour"]: x["avg_trx"] for x in hourly}
        windows = []
        for h in sorted(by_hour):
            if (h + 1) % 24 in by_hour:
                pair = (by_hour[h] + by_hour[(h + 1) % 24]) / 2
                windows.append({"from_utc": f"{h:02d}:00", "to_utc": f"{(h + 2) % 24:02d}:00",
                                "avg_trx": round(pair, 6)})
        window = min(windows, key=lambda w: w["avg_trx"]) if windows else None
        return {"energy": energy, "hours": hours, "hourly": hourly,
                "cheapest_hour": cheapest, "cheapest_window": window, "dearest_hour": dearest}

    # ------------------------------------------------------------------ relays (key required)

    def modes(self) -> Dict[str, Any]:
        """Chains and relay modes enabled for your account."""
        return self._request("GET", _MODES)

    def estimate(self, mode: str = "delegate_energy", payload: Optional[Dict[str, Any]] = None,
                 environment: str = "sandbox") -> Dict[str, Any]:
        """Quote a relay without submitting it. For delegate_energy the response may include
        quoteId + quoteExpiresAt (about 30 s) which execute() accepts to lock the price."""
        return self._request("POST", _ESTIMATE, auth=True,
                             body={"chain": "tron", "mode": mode, "payload": payload or {},
                                   "environment": environment})

    def execute(self, mode: str, payload: Dict[str, Any], environment: str = "sandbox",
                idempotency_key: Optional[str] = None, quote_id: Optional[str] = None,
                user_address: Optional[str] = None, priority: Optional[str] = None,
                sync: bool = False, sync_timeout_ms: Optional[int] = None) -> Dict[str, Any]:
        """Submit a relay. `idempotency_key` is generated once per relay if omitted; reuse it
        only to retry the same relay. 202 = accepted, 200 = key already used (same operation)."""
        body = _clean({"chain": "tron", "mode": mode, "payload": payload,
                       "idempotencyKey": idempotency_key or str(uuid.uuid4()),
                       "environment": environment, "quoteId": quote_id,
                       "userAddress": user_address, "priority": priority,
                       "sync": True if sync else None, "syncTimeoutMs": sync_timeout_ms})
        return self._request("POST", _EXECUTE, body=body, auth=True, idempotent=True)

    def delegate_energy(self, target_address: str, energy_amount: int, environment: str = "sandbox",
                        duration_seconds: int = 3600, **kw: Any) -> Dict[str, Any]:
        """Rent `energy_amount` of energy to `target_address` for `duration_seconds` (3600 = 1h)."""
        return self.execute("delegate_energy",
                            {"target_address": target_address, "energy_amount": energy_amount,
                             "duration_seconds": duration_seconds},
                            environment=environment, **kw)

    def sponsored_broadcast(self, signed_tx: Dict[str, Any], environment: str = "sandbox",
                            **kw: Any) -> Dict[str, Any]:
        """Relay a user-signed transaction; Tronergy pays energy and bandwidth."""
        return self.execute("sponsored_broadcast", {"signed_tx": signed_tx},
                            environment=environment, **kw)

    def submit_batch(self, mode: str, items: List[Dict[str, Any]], environment: str = "sandbox",
                     priority: Optional[str] = None,
                     batch_idempotency_key: Optional[str] = None) -> Dict[str, Any]:
        """Submit up to 25 items by default (account limit may be 100) of one mode."""
        body = _clean({"chain": "tron", "mode": mode, "environment": environment,
                       "priority": priority,
                       "batchIdempotencyKey": batch_idempotency_key or str(uuid.uuid4()),
                       "items": items})
        return self._request("POST", _BATCH, body=body, auth=True, idempotent=True)

    def get_batch(self, batch_id: str) -> Dict[str, Any]:
        return self._request("GET", f"{_BATCH}/{urllib.parse.quote(batch_id)}")

    def retry_batch(self, batch_id: str) -> Dict[str, Any]:
        """Re-run items whose latest operation failed, expired or voided. Max 3 tries per item."""
        return self._request("POST", f"{_BATCH}/{urllib.parse.quote(batch_id)}/retry",
                             auth=True, idempotent=True)

    # ------------------------------------------------------------------ operations

    def get_operation(self, operation_id: str) -> Dict[str, Any]:
        return self._request("GET", f"{_OPERATIONS}/{urllib.parse.quote(operation_id)}")

    def list_operations(self, page: int = 1, page_size: int = 20, status: Optional[str] = None,
                        mode: Optional[str] = None, environment: Optional[str] = None,
                        date_from: Optional[str] = None, date_to: Optional[str] = None) -> Dict[str, Any]:
        return self._request("GET", _OPERATIONS, params={
            "page": page, "pageSize": page_size, "status": status, "mode": mode,
            "environment": environment, "dateFrom": date_from, "dateTo": date_to})

    def wait(self, operation_id: str, timeout: float = 120.0, interval: float = 2.0) -> Dict[str, Any]:
        """Poll until the operation is completed, failed, voided or expired. Returns the operation."""
        deadline = time.monotonic() + timeout
        delay = interval
        while True:
            op = self.get_operation(operation_id)["operation"]
            if op.get("status") in FINAL_STATUSES:
                return op
            if time.monotonic() + delay > deadline:
                raise TimeoutError(f"operation {operation_id} still {op.get('status')} after {timeout}s")
            time.sleep(delay)
            delay = min(delay * 1.5, 10.0)

    def stream(self, operation_id: str, timeout: float = 300.0) -> Iterator[Dict[str, Any]]:
        """Yield status events for one operation over Server-Sent Events. Stops after a final event.
        Opens the stream, so read the operation once with get_operation() to catch up."""
        req = urllib.request.Request(
            self._url(_STREAM, {"operationId": operation_id}),
            headers=dict(self._headers(True, False), accept="text/event-stream"), method="GET")
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            for raw in resp:
                line = raw.decode("utf-8", "replace").strip()
                if not line.startswith("data:"):
                    continue                      # ":heartbeat" comments and blank lines
                event = json.loads(line[5:].strip())
                yield event
                if str(event.get("id", "")).rsplit(".", 1)[-1] in FINAL_STATUSES:
                    return

    # ------------------------------------------------------------------ account

    def balance(self, environment: str = "live", chain: str = "tron") -> Dict[str, Any]:
        """Prepaid balance: available, inflight, total in TRX decimal strings."""
        return self._request("GET", _BALANCE, params={"chain": chain, "environment": environment})


def _retry_after(header: Optional[str], attempt: int) -> float:
    if header:
        try:
            return max(0.0, min(float(header), 30.0))
        except ValueError:
            pass
    return 1.0 * (2 ** attempt)
