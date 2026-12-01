import pytest

from shipment_agent.execution import DemoBackend, Operator
from shipment_agent.harness import run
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
         "Consulte o estado antes de tentar novamente."),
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
