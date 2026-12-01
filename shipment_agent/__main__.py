"""Interface de linha de comando para a demonstração."""

import argparse
import json
import sys
from dataclasses import asdict

from .execution import DemoBackend, Operator
from .harness import Limits, run
from .ollama import OllamaPlanner
from .planner import LocalPlanner

_EXIT_CODES = {"read": 0, "confirmed": 0, "blocked": 2, "technical_error": 3, "unknown": 4}
_RESET_NOTICE = (
    "Uma nova execução da CLI reinicia os dados simulados e não reconcilia esta tentativa."
)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Agente local de pedidos e pagamentos.")
    parser.add_argument("message", metavar="SOLICITAÇÃO")
    parser.add_argument("--operator", choices=[item.value for item in Operator],
                        default=Operator.VIEWER.value, help="perfil simulado da sessão")
    parser.add_argument("--mode", choices=["simulado", "ollama"], default="simulado")
    parser.add_argument("--model", help="nome de um modelo instalado no Ollama local")
    parser.add_argument("--fault", choices=["timeout-after-effect", "read-error"],
                        help="injeta uma falha determinística no backend simulado")
    parser.add_argument("--json", action="store_true", help="resultado e histórico em JSON")
    args = parser.parse_args(argv)

    if args.mode == "ollama" and (not args.model or not args.model.strip()):
        parser.error("--mode ollama exige --model")
    if args.mode == "simulado" and args.model is not None:
        parser.error("--model exige --mode ollama")

    planner = OllamaPlanner(args.model) if args.mode == "ollama" else LocalPlanner()
    backend = DemoBackend(timeout_after_effect=args.fault == "timeout-after-effect",
                          fail_read=args.fault == "read-error")
    limits = Limits(seconds=180) if args.mode == "ollama" else Limits()
    result = run(args.message, Operator(args.operator), planner, backend, limits)
    if args.json:
        report = asdict(result)
        if result.outcome == "unknown":
            report["simulation_notice"] = _RESET_NOTICE
        print(json.dumps(report, ensure_ascii=False))
    else:
        print(f"Modo: {result.mode}\n{result.message}")
        if result.outcome == "unknown":
            print(_RESET_NOTICE)
        for entry in result.history:
            if entry.tool:
                print(f"{entry.event} {entry.tool}({entry.order_id}) {entry.detail}", file=sys.stderr)
        print(f"Encerramento: {result.outcome} / {result.reason}", file=sys.stderr)
    return _EXIT_CODES[result.outcome]


if __name__ == "__main__":
    raise SystemExit(main())
