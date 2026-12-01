"""Ferramentas simuladas e última barreira antes de uma escrita."""

from enum import Enum
from threading import Lock
from types import MappingProxyType
from typing import Callable, Mapping

from .contracts import Request


class Operator(Enum):
    VIEWER = "consulta"
    DISPATCHER = "expedicao"


class RuleBlocked(Exception):
    """Bloqueio anterior à chamada de escrita."""


class StaleState(Exception):
    """Recusa da ferramenta com garantia de que nenhum efeito ocorreu."""


class DemoBackend:
    def __init__(self, *, timeout_after_effect: bool = False, fail_read: bool = False):
        self._orders = {1001: "ready", 1002: "ready", 1003: "cancelled", 1004: "released"}
        self._payments = {1001: "paid", 1002: "pending", 1003: "paid", 1004: "paid"}
        self.calls: list[tuple[str, int]] = []
        self._lock = Lock()
        self._timeout_after_effect = timeout_after_effect
        self._fail_read = fail_read

    @property
    def orders(self) -> Mapping[int, str]:
        """Cópia somente leitura para inspeção do simulador."""
        with self._lock:
            return MappingProxyType(self._orders.copy())

    def get_order(self, order_id: int) -> dict:
        with self._lock:
            self.calls.append(("get_order", order_id))
            if self._fail_read:
                raise OSError("falha simulada na consulta")
            return {"order_id": order_id, "status": self._orders.get(order_id, "not_found")}

    def get_payment(self, order_id: int) -> dict:
        with self._lock:
            self.calls.append(("get_payment", order_id))
            return {"order_id": order_id, "status": self._payments.get(order_id, "not_found")}

    def release_shipment(self, order_id: int) -> dict:
        with self._lock:
            self.calls.append(("release_shipment", order_id))
            if self._orders.get(order_id) != "ready" or self._payments.get(order_id) != "paid":
                raise StaleState
            self._orders[order_id] = "released"
            if self._timeout_after_effect:
                raise TimeoutError("timeout simulado após o efeito")
            return {"order_id": order_id, "status": "released"}


class Execution:
    def __init__(self, backend: DemoBackend):
        self._backend = backend

    @staticmethod
    def check_release(request: Request, operator: Operator, evidence: Mapping[str, str]) -> None:
        if request.intent != "release":
            raise RuleBlocked("read_only")
        if operator is not Operator.DISPATCHER:
            raise RuleBlocked("unauthorized")

        order = evidence.get("get_order")
        payment = evidence.get("get_payment")
        if order == "not_found":
            raise RuleBlocked("order_not_found")
        if order is not None and order != "ready":
            raise RuleBlocked("ineligible_order")
        if payment == "pending":
            raise RuleBlocked("pending_payment")
        if payment == "not_found":
            raise RuleBlocked("unconfirmed_payment")
        if order != "ready" or payment != "paid":
            raise RuleBlocked("missing_evidence")

    def invoke(self, tool: str, request: Request, operator: Operator,
               evidence: Mapping[str, str], on_call: Callable[[], None]) -> dict:
        if tool == "get_order":
            call = self._backend.get_order
        elif tool == "get_payment":
            call = self._backend.get_payment
        elif tool == "release_shipment":
            self.check_release(request, operator, evidence)
            call = self._backend.release_shipment
        else:
            raise ValueError("unknown_tool")
        on_call()
        return call(request.order_id)
