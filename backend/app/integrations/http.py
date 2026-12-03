"""Shared outbound HTTP client (design §9.3). Every call has a timeout; POST is never retried."""

from __future__ import annotations

import logging
import time
import uuid
from typing import Any

import requests
from flask import g, has_request_context
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

from app.errors import UpstreamError

from .outbound_auth import NoAuth, OutboundAuth

log = logging.getLogger("app.integrations.http")


class HttpClient:
    def __init__(
        self,
        module: str,
        base_url: str,
        auth: OutboundAuth | None = None,
        *,
        timeout: tuple[float, float] = (3, 8),
        max_retries: int = 2,
        pool_maxsize: int = 10,
        session: requests.Session | None = None,
    ):
        self.module = module
        self.base_url = base_url.rstrip("/")
        self.auth = auth or NoAuth()
        self.timeout = timeout
        self.session = session or requests.Session()
        retry = Retry(
            total=max_retries,
            backoff_factor=0.3,
            status_forcelist=(502, 503, 504),
            allowed_methods=("GET",),  # PUT/POST nunca se reintentan solos (plan D7)
            raise_on_status=False,
        )
        adapter = HTTPAdapter(max_retries=retry, pool_maxsize=pool_maxsize)
        self.session.mount("http://", adapter)
        self.session.mount("https://", adapter)

    def request(
        self,
        method: str,
        path: str,
        *,
        json: Any = None,
        params: dict | None = None,
        template: str | None = None,
        headers: dict[str, str] | None = None,
    ) -> requests.Response:
        """Returns the response for any status < 500 (callers interpret 4xx). 5xx/timeouts raise UpstreamError."""
        if not self.base_url:
            # El servicio arranca aunque falte la URL de un vecino: solo falla (503) lo que lo necesita.
            raise UpstreamError(
                self.module,
                f"El módulo {self.module} todavía no está configurado en este entorno.",
                status=503,
                code="UPSTREAM_NOT_CONFIGURED",
            )
        url = f"{self.base_url}{path}"
        correlation_id = _correlation_id()
        for attempt in (1, 2):
            sent = {"Accept": "application/json", **(headers or {}), **self.auth.headers()}
            sent["X-Correlation-Id"] = correlation_id
            started = time.perf_counter()
            try:
                resp = self.session.request(
                    method, url, json=json, params=params, headers=sent, timeout=self.timeout
                )
            except requests.RequestException as e:
                log.warning(
                    "upstream_unreachable",
                    # "module" es un atributo reservado de LogRecord (KeyError → 500): usar "upstream".
                    extra={"upstream": self.module, "method": method, "path": template or path},
                )
                raise UpstreamError(
                    self.module,
                    status=504,
                    code="UPSTREAM_TIMEOUT",
                    detail=f"El módulo {self.module} no respondió a tiempo.",
                ) from e
            log.info(
                "upstream_call",
                extra={
                    "upstream": self.module,
                    "method": method,
                    "path": template or path,
                    "upstreamStatus": resp.status_code,
                    "durationMs": round((time.perf_counter() - started) * 1000, 1),
                },
            )
            if resp.status_code == 401:
                upstream_code = _problem_code(resp)
                if upstream_code == "INVALID_GATEWAY_SIGNATURE":
                    # Firma CORE↔vecino mal configurada: un token nuevo no lo arregla (plan D5).
                    raise UpstreamError(
                        self.module,
                        f"El gateway de CORE no pudo firmar la llamada al módulo {self.module}.",
                        code="UPSTREAM_GATEWAY_SIGNATURE_INVALID",
                        upstream_status=401,
                        upstream_code=upstream_code,
                    )
                if attempt == 1:
                    self.auth.on_unauthorized()
                    if method.upper() == "GET":  # PUT/POST nunca se repiten solos (plan D6)
                        continue
            if resp.status_code >= 500:
                raise UpstreamError(self.module, upstream_status=resp.status_code)
            return resp
        raise AssertionError("unreachable")  # pragma: no cover

    def rejected(self, resp: requests.Response) -> UpstreamError:
        """Build the error for an unexpected 4xx (our bug or bad config)."""
        return UpstreamError(
            self.module,
            f"El módulo {self.module} rechazó la solicitud.",
            code="UPSTREAM_REJECTED",
            upstream_status=resp.status_code,
            upstream_code=_problem_code(resp),
        )


def _correlation_id() -> str:
    """El del request si hay uno; si no (hilos, CLI) uno nuevo (plan D12)."""
    if has_request_context() and getattr(g, "correlation_id", None):
        return str(g.correlation_id)
    return str(uuid.uuid4())


def _problem_code(resp: requests.Response) -> str | None:
    """`code` del problem+json del vecino; None si el cuerpo no es JSON o no lo trae."""
    try:
        body = resp.json()
    except ValueError:
        return None
    code = body.get("code") if isinstance(body, dict) else None
    return code if isinstance(code, str) else None
