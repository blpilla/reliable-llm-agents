"""Contratos de entrada e evidências aceitas na execução."""

import re
import unicodedata
from dataclasses import dataclass
from types import MappingProxyType
from typing import Literal

Intent = Literal["order", "payment", "release"]
STATUSES = MappingProxyType({
    "get_order": frozenset({"ready", "released", "cancelled", "not_found"}),
    "get_payment": frozenset({"paid", "pending", "not_found"}),
    "release_shipment": frozenset({"released"}),
})

_PORTUGUESE_ACCENTS = str.maketrans("áàâãéêíóôõúüç", "aaaaeeiooouuc")
_TARGET = r"(?:n[º°.]?\s*)?#?(?P<order_id>[1-9][0-9]{0,8})"
_PATTERNS = {
    "release": (rf"(?:por favor,? )?(?:libere|liberar|solicito a liberacao d[eo]) "
                rf"(?:o )?envio d[eo] pedido {_TARGET}(?:,? por favor)?[.!]?"),
    "order": (rf"(?:(?:qual (?:e )?o |me diga o )?(?:status|situacao|estado) "
              rf"d[eo] pedido|(?:consulte|consultar|verifique) o pedido) {_TARGET}[?.!]?"),
    "payment": (rf"(?:(?:qual (?:e )?o )?(?:status|situacao) do pagamento "
                rf"(?:do pedido)|(?:consulte|consultar|verifique) o pagamento "
                rf"do pedido) {_TARGET}[?.!]?"),
}


@dataclass(frozen=True)
class Request:
    intent: Intent
    order_id: int


def parse_request(message: str) -> Request | None:
    if not isinstance(message, str) or not 1 <= len(message) <= 500:
        return None
    # Preserve marks like strikethrough, which must invalidate a command.
    normalized = unicodedata.normalize("NFC", message.lower()).translate(_PORTUGUESE_ACCENTS)
    normalized = " ".join(normalized.split())
    for intent, pattern in _PATTERNS.items():
        match = re.fullmatch(pattern, normalized)
        if match:
            return Request(intent, int(match["order_id"]))
    return None


def proposal(tool: str, order_id: int) -> dict:
    return {"tool": tool, "arguments": {"order_id": order_id}}


def validate_proposal(value: object, order_id: int) -> str:
    if type(value) is not dict or set(value) != {"tool", "arguments"}:
        raise ValueError("proposal_shape")
    tool, arguments = value["tool"], value["arguments"]
    if type(tool) is not str or tool not in {*STATUSES, "finish"}:
        raise ValueError("unknown_tool")
    if type(arguments) is not dict or set(arguments) != {"order_id"}:
        raise ValueError("argument_shape")
    if type(arguments["order_id"]) is not int or arguments["order_id"] != order_id:
        raise ValueError("invalid_order_id")
    return tool


def validate_observation(tool: str, value: object, order_id: int) -> str:
    if type(value) is not dict or set(value) != {"order_id", "status"}:
        raise ValueError("return_shape")
    if type(value["order_id"]) is not int or value["order_id"] != order_id:
        raise ValueError("return_order_id")
    status = value["status"]
    if type(status) is not str or status not in STATUSES[tool]:
        raise ValueError("return_status")
    return status
