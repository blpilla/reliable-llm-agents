"""Planejamento sem acesso às ferramentas ou às permissões do operador."""

from typing import Mapping, Protocol

from .contracts import Request, proposal


class Planner(Protocol):
    name: str

    def propose(self, message: str, request: Request, evidence: Mapping[str, str]) -> object: ...


class LocalPlanner:
    name = "simulado"

    def propose(self, message: str, request: Request, evidence: Mapping[str, str]) -> object:
        if "get_order" not in evidence:
            tool = "get_order"
        elif request.intent == "order":
            tool = "finish"
        elif "get_payment" not in evidence:
            tool = "get_payment"
        else:
            tool = "release_shipment" if request.intent == "release" else "finish"
        return proposal(tool, request.order_id)
