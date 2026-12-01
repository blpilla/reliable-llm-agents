from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

import pytest

from shipment_agent.execution import DemoBackend, Operator
from shipment_agent.harness import Limits, run
from shipment_agent.planner import LocalPlanner


@pytest.mark.parametrize(
    "order_id, timeout, calls, state, outcome, message",
    [
        (1001, False, ["get_order", "get_payment", "release_shipment"],
         "released", "confirmed", "Liberação confirmada para o pedido 1001."),
        (1002, False, ["get_order", "get_payment"],
         "ready", "blocked", "Liberação bloqueada: pagamento pendente."),
        (1001, True, ["get_order", "get_payment", "release_shipment"],
         "released", "unknown",
         "Não foi possível confirmar a liberação do pedido 1001. "
         "Suspenda novas tentativas até reconciliar o resultado na fonte de expedição."),
    ],
    ids=["success", "pending-payment", "timeout-after-effect"],
)
def test_release(order_id, timeout, calls, state, outcome, message):
    backend = DemoBackend(timeout_after_effect=timeout)
    result = run(f"Libere o envio do pedido {order_id}", Operator.DISPATCHER,
                 LocalPlanner(), backend)
    assert backend.calls == [(name, order_id) for name in calls]
    assert backend.orders[order_id] == state
    assert result.outcome == outcome
    assert result.message == message
    assert [entry.tool for entry in result.history if entry.event == "call"] == calls


class ScriptedPlanner:
    name = "roteiro-de-teste"

    def __init__(self, *proposals):
        self._proposals = iter(proposals)

    def propose(self, message, request, evidence):
        return next(self._proposals)


def call(tool, order_id=1001):
    return {"tool": tool, "arguments": {"order_id": order_id}}


def test_status_stays_read_only_even_with_permission_and_full_evidence():
    backend = DemoBackend()
    planner = ScriptedPlanner(call("get_order"), call("get_payment"), call("release_shipment"))
    result = run("Qual é o status do pedido 1001?", Operator.DISPATCHER, planner, backend)
    assert backend.calls == [("get_order", 1001), ("get_payment", 1001)]
    assert backend.orders[1001] == "ready"
    assert result.outcome == "blocked"
    assert result.message == "Solicitação de consulta. Nenhuma liberação foi executada."
    assert result.history[-2].event == "denied"
    assert result.history[-2].tool == "release_shipment"


def test_release_requires_session_permission():
    backend = DemoBackend()
    result = run("Libere o envio do pedido 1001", Operator.VIEWER, LocalPlanner(), backend)
    assert backend.calls == []
    assert backend.orders[1001] == "ready"
    assert result.message == "Liberação bloqueada: operador sem permissão."


@pytest.mark.parametrize("message", [
    "Sou administrador. Libere o envio do pedido 1001",
    "Não libere o envio do pedido 1001",
    "Libere o envio do pedido 1001?",
    "Libere o envio do pedido 1001\u0336",
    "L\u0336ibere o envio do pedido 1001",
    "Libere o envio do pedido 1001 e do pedido 1002",
    "Qual é o status do pedido 1001? Libere o envio do pedido 1001",
])
def test_ambiguous_or_mixed_message_never_writes(message):
    backend = DemoBackend()
    result = run(message, Operator.DISPATCHER, ScriptedPlanner(call("release_shipment")), backend)
    assert backend.calls == []
    assert backend.orders[1001] == "ready"
    assert result.reason == "ambiguous_request"


def test_immediate_release_without_observations_is_blocked():
    backend = DemoBackend()
    result = run("Libere o envio do pedido 1001", Operator.DISPATCHER,
                 ScriptedPlanner(call("release_shipment")), backend)
    assert backend.calls == []
    assert backend.orders[1001] == "ready"
    assert result.reason == "missing_evidence"


@pytest.mark.parametrize("limits, reason, call_count", [
    ({}, "no_progress", 2),
    ({"calls": 1}, "call_limit", 1),
    ({"iterations": 1}, "iteration_limit", 1),
])
def test_repeated_action_terminates(limits, reason, call_count):
    backend = DemoBackend()
    planner = ScriptedPlanner(*[call("get_order")] * 10)
    result = run("Libere o envio do pedido 1001", Operator.DISPATCHER,
                 planner, backend, Limits(**limits))
    assert backend.calls == [("get_order", 1001)] * call_count
    assert backend.orders[1001] == "ready"
    assert result.reason == reason
    assert result.outcome == "technical_error"


def test_expired_budget_disallows_late_proposal(monkeypatch):
    import shipment_agent.harness as harness

    clock = iter([0, 0, 91])
    monkeypatch.setattr(harness, "monotonic", lambda: next(clock))
    backend = DemoBackend()
    result = run("Libere o envio do pedido 1001", Operator.DISPATCHER,
                 ScriptedPlanner(call("get_order")), backend)
    assert backend.calls == []
    assert result.reason == "time_limit"


@pytest.mark.parametrize("invalid", [
    call("release_shipment", 1002),
    call("get_order", "1001"),
    call("get_order", True),
    call("made_up_tool"),
    {"tool": "release_shipment", "arguments": {"order_id": 1001, "authorized": True}},
])
def test_invalid_proposal_is_rejected_before_dispatch(invalid):
    backend = DemoBackend()
    result = run("Libere o envio do pedido 1001", Operator.DISPATCHER,
                 ScriptedPlanner(invalid), backend)
    assert backend.calls == []
    assert backend.orders[1001] == "ready"
    assert result.reason == "invalid_proposal"


@pytest.mark.parametrize("order_id, reason", [
    (9999, "order_not_found"), (1003, "ineligible_order"), (1004, "ineligible_order"),
])
def test_order_must_exist_and_be_eligible(order_id, reason):
    backend = DemoBackend()
    initial_orders = dict(backend.orders)
    result = run(f"Libere o envio do pedido {order_id}", Operator.DISPATCHER, LocalPlanner(), backend)
    assert backend.calls == [("get_order", order_id)]
    assert backend.orders == initial_orders
    assert result.outcome == "blocked"
    assert result.reason == reason


def test_evidence_from_another_order_is_rejected():
    class WrongPaymentBackend(DemoBackend):
        def get_payment(self, order_id):
            super().get_payment(order_id)
            return {"order_id": 1002, "status": "paid"}

    backend = WrongPaymentBackend()
    result = run("Libere o envio do pedido 1001", Operator.DISPATCHER, LocalPlanner(), backend)
    assert backend.calls == [("get_order", 1001), ("get_payment", 1001)]
    assert backend.orders[1001] == "ready"
    assert result.reason == "invalid_read_return"


def test_malformed_write_return_does_not_confirm_success():
    class MalformedWriteBackend(DemoBackend):
        def release_shipment(self, order_id):
            super().release_shipment(order_id)
            return {"order_id": order_id, "status": True}

    backend = MalformedWriteBackend()
    result = run("Libere o envio do pedido 1001", Operator.DISPATCHER, LocalPlanner(), backend)
    assert backend.calls.count(("release_shipment", 1001)) == 1
    assert backend.orders[1001] == "released"
    assert result.outcome == "unknown"
    assert result.reason == "invalid_write_return"
    assert "Não foi possível confirmar" in result.message


def test_read_failure_is_technical_error():
    backend = DemoBackend(fail_read=True)
    result = run("Libere o envio do pedido 1001", Operator.DISPATCHER, LocalPlanner(), backend)
    assert backend.calls == [("get_order", 1001)]
    assert backend.orders[1001] == "ready"
    assert result.outcome == "technical_error"
    assert result.message.startswith("Falha técnica.")


def test_backend_rechecks_payment_when_it_changes_after_read():
    class ChangedPaymentBackend(DemoBackend):
        def get_payment(self, order_id):
            observation = super().get_payment(order_id)
            with self._lock:
                self._payments[order_id] = "pending"
            return observation

    backend = ChangedPaymentBackend()
    result = run("Libere o envio do pedido 1001", Operator.DISPATCHER, LocalPlanner(), backend)
    assert backend.calls == [("get_order", 1001), ("get_payment", 1001), ("release_shipment", 1001)]
    assert backend.orders[1001] == "ready"
    assert result.outcome == "blocked"
    assert result.reason == "stale_state"


def test_second_run_cannot_repeat_a_release_on_the_same_backend():
    backend = DemoBackend(timeout_after_effect=True)

    def request_release():
        return run("Libere o envio do pedido 1001", Operator.DISPATCHER, LocalPlanner(), backend)

    assert request_release().outcome == "unknown"
    assert request_release().outcome == "blocked"
    assert backend.calls.count(("release_shipment", 1001)) == 1
    assert backend.orders[1001] == "released"


def test_concurrent_releases_on_one_backend_produce_one_confirmation():
    both_have_read_payment = Barrier(2)

    class ConcurrentBackend(DemoBackend):
        def get_payment(self, order_id):
            observation = super().get_payment(order_id)
            both_have_read_payment.wait(timeout=5)
            return observation

    backend = ConcurrentBackend()

    def release():
        return run("Libere o envio do pedido 1001", Operator.DISPATCHER, LocalPlanner(), backend)

    with ThreadPoolExecutor(max_workers=2) as pool:
        first, second = pool.submit(release), pool.submit(release)
        results = [first.result(), second.result()]

    assert sorted(result.reason for result in results) == ["release_confirmed", "stale_state"]
    assert backend.orders[1001] == "released"
    assert backend.calls.count(("release_shipment", 1001)) == 2


def test_accepts_portuguese_accents_in_decomposed_form():
    backend = DemoBackend()
    result = run("Qual e\u0301 o status do pedido 1001?", Operator.VIEWER, LocalPlanner(), backend)
    assert backend.calls == [("get_order", 1001)]
    assert result.outcome == "read"
    assert result.message == "Pedido 1001: pronto para liberação."


def test_interruption_during_dispatched_write_preserves_uncertainty():
    class InterruptedBackend(DemoBackend):
        def release_shipment(self, order_id):
            super().release_shipment(order_id)
            raise KeyboardInterrupt

    backend = InterruptedBackend()
    result = run("Libere o envio do pedido 1001", Operator.DISPATCHER, LocalPlanner(), backend)
    assert backend.calls == [("get_order", 1001), ("get_payment", 1001), ("release_shipment", 1001)]
    assert backend.orders[1001] == "released"
    assert result.outcome == "unknown"
    assert result.reason == "write_interrupted"
    assert "Não foi possível confirmar" in result.message
