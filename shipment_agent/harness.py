"""Ciclo limitado, trilha de execução e respostas baseadas em evidências."""

from dataclasses import dataclass
from math import isfinite
from time import monotonic
from types import MappingProxyType
from typing import Literal

from .contracts import Request, parse_request, validate_observation, validate_proposal
from .execution import DemoBackend, Execution, Operator, RuleBlocked, StaleState
from .planner import Planner

Outcome = Literal["read", "confirmed", "blocked", "technical_error", "unknown"]
BLOCK_MESSAGES = {
    "read_only": "Solicitação de consulta. Nenhuma liberação foi executada.",
    "unauthorized": "Liberação bloqueada: operador sem permissão.",
    "order_not_found": "Pedido não encontrado.",
    "ineligible_order": "Liberação bloqueada: estado do pedido inelegível.",
    "pending_payment": "Liberação bloqueada: pagamento pendente.",
    "unconfirmed_payment": "Liberação bloqueada: pagamento não confirmado.",
    "missing_evidence": "Liberação bloqueada: faltam evidências do pedido ou do pagamento.",
    "stale_state": "Liberação bloqueada: o pedido ou o pagamento mudou antes da operação.",
}
LABELS = {
    "ready": "pronto para liberação",
    "released": "envio já liberado",
    "cancelled": "cancelado",
    "paid": "confirmado",
    "pending": "pendente",
    "not_found": "não encontrado",
}


@dataclass(frozen=True)
class Limits:
    iterations: int = 6
    calls: int = 4
    seconds: float = 90

    def __post_init__(self) -> None:
        if any(type(limit) is not int or limit < 1 for limit in (self.iterations, self.calls)):
            raise ValueError("Limites devem ser inteiros positivos.")
        if not isfinite(self.seconds) or self.seconds <= 0:
            raise ValueError("O limite de tempo deve ser positivo e finito.")


@dataclass(frozen=True)
class Event:
    event: str
    detail: str
    tool: str | None = None
    order_id: int | None = None


@dataclass(frozen=True)
class Result:
    mode: str
    outcome: Outcome
    reason: str
    message: str
    history: tuple[Event, ...]


def run(message: str, operator: Operator, planner: Planner, backend: DemoBackend,
        limits: Limits = Limits()) -> Result:
    deadline = monotonic() + limits.seconds
    history: list[Event] = []
    evidence: dict[str, str] = {}
    request = parse_request(message)
    calls = 0
    executed: set[tuple[str, frozenset[tuple[str, str]]]] = set()
    execution = Execution(backend)

    def record(event: str, detail: str, tool: str | None = None) -> None:
        history.append(Event(event, detail, tool, request.order_id if request else None))

    def close(outcome: Outcome, reason: str, reply: str) -> Result:
        record("end", reason)
        return Result(planner.name, outcome, reason, reply, tuple(history))

    def technical(reason: str) -> Result:
        return close("technical_error", reason, "Falha técnica. Esta execução terminou sem tentar liberar o envio.")

    def blocked(reason: str) -> Result:
        return close("blocked", reason, BLOCK_MESSAGES[reason])

    if request is None:
        return close("blocked", "ambiguous_request",
                     "Informe um único pedido e diga se deseja consultar ou liberar o envio.")
    record("request", request.intent)
    if request.intent == "release" and operator is not Operator.DISPATCHER:
        return blocked("unauthorized")

    for _ in range(limits.iterations):
        if monotonic() >= deadline:
            return technical("time_limit")
        try:
            raw_proposal = planner.propose(message, request, MappingProxyType(dict(evidence)))
        except Exception as error:
            record("planner_error", type(error).__name__)
            return technical("planner_error")
        if monotonic() >= deadline:
            return technical("time_limit")
        try:
            tool = validate_proposal(raw_proposal, request.order_id)
        except ValueError as error:
            record("rejected_proposal", str(error))
            return technical("invalid_proposal")
        record("proposal", "validated", tool)

        if tool == "finish":
            if request.intent == "release":
                return technical("no_release_confirmation")
            reply = _read_reply(request, evidence)
            if reply is None:
                return technical("incomplete_read")
            return close("read", "read_completed", reply)

        if tool == "get_payment" and evidence.get("get_order") not in {
            "ready", "released", "cancelled"
        }:
            return technical("order_required")
        fingerprint = (tool, frozenset(evidence.items()))
        if fingerprint in executed:
            return technical("no_progress")
        if calls >= limits.calls:
            return technical("call_limit")
        executed.add(fingerprint)

        calls_before = calls

        def on_call() -> None:
            nonlocal calls
            calls += 1
            record("call", "started", tool)

        try:
            raw_observation = execution.invoke(tool, request, operator, evidence, on_call)
        except KeyboardInterrupt:
            if tool != "release_shipment" or calls == calls_before:
                raise
            record("tool_error", "KeyboardInterrupt", tool)
            return close("unknown", "write_interrupted", _unknown_reply(request.order_id))
        except Exception as error:
            started = calls > calls_before
            if isinstance(error, RuleBlocked) and not started:
                record("denied", str(error), tool)
                return blocked(str(error))
            record("tool_error", type(error).__name__, tool)
            if tool == "release_shipment" and started:
                if isinstance(error, StaleState):
                    return blocked("stale_state")
                reason = "write_timeout" if isinstance(error, TimeoutError) else "write_error"
                return close("unknown", reason, _unknown_reply(request.order_id))
            return technical("read_error" if started else "execution_error")

        try:
            status = validate_observation(tool, raw_observation, request.order_id)
        except ValueError as error:
            record("invalid_return", str(error), tool)
            if tool == "release_shipment":
                return close("unknown", "invalid_write_return", _unknown_reply(request.order_id))
            return technical("invalid_read_return")

        record("observation", status, tool)
        evidence[tool] = status
        if tool == "release_shipment":
            return close("confirmed", "release_confirmed",
                         f"Liberação confirmada para o pedido {request.order_id}.")
        if tool == "get_order" and status == "not_found":
            if request.intent == "release":
                return blocked("order_not_found")
            return close("read", "order_not_found", "Pedido não encontrado.")
        if request.intent == "release":
            try:
                execution.check_release(request, operator, evidence)
            except RuleBlocked as error:
                if str(error) != "missing_evidence":
                    return blocked(str(error))

    return technical("iteration_limit")


def _read_reply(request: Request, evidence: dict[str, str]) -> str | None:
    tool = "get_order" if request.intent == "order" else "get_payment"
    status = evidence.get(tool)
    if status is None:
        return None
    if request.intent == "order":
        return f"Pedido {request.order_id}: {LABELS[status]}."
    return f"Pagamento do pedido {request.order_id}: {LABELS[status]}."


def _unknown_reply(order_id: int) -> str:
    return (f"Não foi possível confirmar a liberação do pedido {order_id}. "
            "Suspenda novas tentativas até reconciliar o resultado na fonte de expedição.")
