import io
import json

from shipment_agent import ollama
from shipment_agent.__main__ import main


def test_status_cli(capsys):
    assert main(["--operator", "expedicao", "--json", "Qual é o status do pedido 1001?"]) == 0
    result = json.loads(capsys.readouterr().out)
    assert result["mode"] == "simulado"
    assert result["message"] == "Pedido 1001: pronto para liberação."
    assert [entry["tool"] for entry in result["history"] if entry["event"] == "call"] == ["get_order"]


def test_ollama_cli_with_simulated_http(monkeypatch, capsys):
    actions = iter(["get_order", "get_payment", "release_shipment"])
    expected_evidence = iter([{}, {"get_order": "ready"}, {"get_order": "ready", "get_payment": "paid"}])

    class FakeHttp:
        def open(self, request, timeout):
            assert request.full_url == "http://127.0.0.1:11434/api/chat"
            assert request.method == "POST"
            assert timeout == 30
            payload = json.loads(request.data)
            assert payload["model"] == "teste"
            assert payload["stream"] is False
            assert payload["format"]["properties"]["arguments"]["required"] == ["order_id"]
            user_input = json.loads(payload["messages"][1]["content"])
            assert user_input == {
                "solicitacao": "Libere o envio do pedido 1001",
                "observacoes_validadas": next(expected_evidence),
            }
            proposal = {"tool": next(actions), "arguments": {"order_id": 1001}}
            return io.BytesIO(json.dumps({
                "done": True, "message": {"content": json.dumps(proposal)},
            }).encode())

    monkeypatch.setattr(ollama, "build_opener", lambda _: FakeHttp())
    code = main(["--mode", "ollama", "--model", "teste", "--operator", "expedicao",
                 "--json", "Libere o envio do pedido 1001"])
    assert code == 0
    result = json.loads(capsys.readouterr().out)
    assert result["mode"] == "ollama"
    assert result["outcome"] == "confirmed"
    assert [entry["tool"] for entry in result["history"] if entry["event"] == "call"] == [
        "get_order", "get_payment", "release_shipment",
    ]
