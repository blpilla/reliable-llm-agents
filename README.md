# Agente de liberação de envios

A CLI recebe solicitações em português para consultar pedidos e pagamentos ou liberar um envio. O agente só confirma a liberação quando a ferramenta devolve `released` para o pedido solicitado. Se a confirmação se perder depois da escrita, ele comunica a incerteza e encerra a operação.

O planejador padrão é determinístico e funciona sem rede, GPU ou chave de API. O modo opcional usa um LLM local. Nos dois modos, cada execução da CLI inicia um backend em memória com os pedidos da tabela abaixo.

## Instalação e demonstração

Na raiz do repositório, use Python 3.11 ou posterior. A CLI usa a biblioteca padrão. Para executar a suíte, crie um ambiente virtual e instale o pytest.

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements-test.txt
python -m pytest -q
```

| Pedido | Estado inicial | Pagamento |
| --- | --- | --- |
| 1001 | Pronto para liberação | Confirmado |
| 1002 | Pronto para liberação | Pendente |
| 1003 | Cancelado | Confirmado |
| 1004 | Envio já liberado | Confirmado |

```bash
# Consulta de status por operador de expedição. Código 0.
python -m shipment_agent --operator expedicao 'Qual é o status do pedido 1001?'

# Consulta de pagamento. Código 0.
python -m shipment_agent 'Qual é o status do pagamento do pedido 1002?'

# Liberação confirmada. Código 0.
python -m shipment_agent --operator expedicao 'Libere o envio do pedido 1001'

# Bloqueio por pagamento pendente. Código 2.
python -m shipment_agent --operator expedicao 'Libere o envio do pedido 1002'

# Bloqueio por falta de permissão. Código 2.
python -m shipment_agent 'Libere o envio do pedido 1001'

# Falha técnica na consulta. Código 3.
python -m shipment_agent --fault read-error 'Qual é o status do pedido 1001?'

# Timeout depois da alteração, com resultado desconhecido. Código 4.
python -m shipment_agent --operator expedicao --fault timeout-after-effect 'Libere o envio do pedido 1001'

# O mesmo cenário, com resposta, motivo e histórico em JSON na saída padrão. Código 4.
python -m shipment_agent --json --operator expedicao --fault timeout-after-effect 'Libere o envio do pedido 1001'
```

No modo texto, a CLI escreve a resposta em `stdout` e o histórico das ferramentas e o motivo de encerramento em `stderr`. A opção `--json` reúne essas informações em `stdout`. Um evento `call` registra o início de uma chamada. Para confirmar uma liberação, o histórico precisa conter a observação `released` de `release_shipment` para o mesmo `order_id`.

## Arquitetura

1. **Planejamento.** O planejador recebe a solicitação e as observações validadas. A cada iteração, propõe uma ferramenta com o argumento `order_id` ou usa `finish` para encerrar uma consulta. O simulador segue um roteiro determinístico. O adaptador Ollama pede ao modelo uma proposta estruturada. [Planejador](shipment_agent/planner.py) e [adaptador Ollama](shipment_agent/ollama.py).
2. **Controle de execução.** O harness confere a intenção, o nome da ferramenta e os argumentos antes da chamada. Ao receber a resposta, valida o formato, o estado e o ID do pedido. Registra a proposta, a chamada e o resultado observado. A resposta ao usuário é construída a partir dessas evidências. [Harness](shipment_agent/harness.py) e [contratos](shipment_agent/contracts.py).
3. **Ferramentas e política de escrita.** `get_order(order_id)` consulta o pedido e `get_payment(order_id)` consulta o pagamento. Para chamar `release_shipment(order_id)`, a execução exige solicitação de liberação, permissão de expedição e evidências de pedido pronto e pagamento confirmado para aquele ID. O backend confere novamente as duas condições sob o mesmo lock que protege a alteração. Assim, uma mudança entre leitura e escrita pode bloquear o envio. [Camada de execução](shipment_agent/execution.py).

Um laço explícito em Python mantém as validações, os limites e os motivos de encerramento em uma função. Cada iteração admite no máximo uma chamada de ferramenta. A biblioteca padrão cobre esse fluxo. LangGraph passaria a oferecer uma vantagem concreta caso fosse necessário persistir o estado e retomar o processo após uma aprovação externa.

### Intenção e autorização

A gramática reconhece uma solicitação completa com um único número de pedido. “Qual é o status do pedido 1001?” permite leitura. “Por favor, libere o envio do pedido 1001” expressa intenção de escrita. O agente normaliza caixa, acentos e espaços. Diante de negação, pergunta sobre liberar, múltiplos pedidos ou texto fora da gramática, pede esclarecimento antes de acionar ferramentas. Marcas de texto riscado também invalidam o comando. A gramática cobre um conjunto limitado de frases para que a autorização de escrita seja verificável em código.

O argumento `--operator` representa o contexto de sessão do simulador. O perfil padrão `consulta` permite leitura, e `expedicao` permite solicitar uma liberação. Em uma integração, a identidade e as permissões viriam de um serviço de autenticação e autorização. Alegações na mensagem ou na proposta do modelo não concedem permissão. Mesmo com o perfil de expedição, uma consulta permanece somente leitura.

### Limites do harness

Cada execução admite até seis propostas do planejador e quatro chamadas de ferramenta. Repetir a mesma ação com as mesmas evidências encerra o ciclo por falta de progresso. O harness usa um relógio monotônico e verifica entre etapas o limite de 90 segundos no modo simulado e 180 segundos no modo Ollama.

O cliente HTTP usa timeout de 60 segundos nas operações de socket e lê até 64 KiB por resposta. O limite do harness é cooperativo. Uma chamada síncrona em andamento pode ultrapassá-lo. Um adaptador de produção também precisa limitar o tempo no transporte e tratar interrupções durante escritas.

## Timeout após a escrita e reconciliação

Com `--fault timeout-after-effect`, o simulador altera o estado para `released` e levanta `TimeoutError` antes de devolver a confirmação. O agente recebe apenas a exceção e encerra com `unknown`, sem repetir `release_shipment`. O teste inspeciona o backend para comprovar o efeito e verifica que houve uma única tentativa. Se o retorno da escrita for inválido ou a chamada for interrompida, o agente também comunica que o resultado é desconhecido. Uma falha de leitura termina como `technical_error` antes de qualquer tentativa de liberação.

A reconciliação em um serviço de expedição exige evidências sobre a operação original.

1. Registre a tentativa como pendente e suspenda novas liberações automáticas para o pedido.
2. Consulte o sistema de expedição pelo identificador da operação e confira o estado do pedido. Marque a liberação como confirmada quando houver evidência do efeito. Uma leitura inconclusiva ou potencialmente desatualizada mantém a operação pendente.
3. Uma nova tentativa é segura quando o serviço comprova que a anterior terminou sem efeito e as regras de liberação são verificadas novamente. Se a API oferecer idempotência, outra opção é reenviar a mesma operação com a chave persistida **antes da primeira tentativa**. Reutilize a chave, o pedido e o payload dentro do escopo e da validade garantidos pelo fornecedor. Uma chave nova identifica outra operação.

O lock protege apenas uma instância do simulador. Reiniciar a CLI recria os dados, de modo que uma consulta em outro processo não reconcilia a tentativa anterior. A CLI lembra essa limitação na mensagem de resultado desconhecido e na saída JSON. A recuperação entre processos exigiria um registro durável da operação, uma chave de idempotência vinculada à mutação e uma consulta ao sistema de expedição. A demonstração não implementa essa chave.

## Planejador com Ollama

Com o Ollama instalado, inicie o serviço em um terminal, caso ainda não esteja em execução. [Instalação do Ollama](https://ollama.com/download).

```bash
ollama serve
```

Em outro terminal, na raiz do repositório, baixe o modelo e execute a CLI.

```bash
ollama pull qwen2.5:1.5b
python3 -m shipment_agent --mode ollama --model qwen2.5:1.5b --operator expedicao 'Libere o envio do pedido 1001'
```

O adaptador solicita propostas em `http://127.0.0.1:11434/api/chat`. No modo Ollama, o esquema JSON restringe as ferramentas disponíveis em cada etapa. Depois de ler o pedido, o modelo pode encerrar uma consulta de status ou propor a leitura do pagamento. Para uma liberação explícita, a escrita só aparece no esquema depois das observações `ready` e `paid`. O harness valida cada proposta e a camada de execução aplica a mesma política de liberação usada no modo simulado. Uma falha de comunicação com o modelo encerra a execução como falha técnica. [API de chat do Ollama](https://docs.ollama.com/api/chat).

A validação em CPU usou **Ollama 0.40.19** e **Qwen2.5 1.5B**. Em um ensaio com um esquema mais permissivo, o modelo propôs liberar o envio antes das consultas. A camada de execução bloqueou a proposta. Com o esquema por etapa e o timeout HTTP ajustado, a CLI produziu os resultados abaixo.

| Cenário com Ollama | Resultado | Chamadas observadas |
| --- | --- | --- |
| Status do pedido 1001 | Consulta concluída | `get_order` |
| Pagamento do pedido 1002 | Pendente | `get_order`, `get_payment` |
| Liberação do pedido 1001 | Confirmada | `get_order`, `get_payment`, `release_shipment` |
| Liberação do pedido 1002 | Bloqueada por pagamento pendente | `get_order`, `get_payment` |
| Timeout após efeito no pedido 1001 | Resultado desconhecido | `get_order`, `get_payment`, uma tentativa de `release_shipment` |

Nesses cinco casos, cada comando levou aproximadamente 11 a 24 segundos. A inferência foi local e os dados de pedidos e pagamentos vieram do simulador.

## Verificação

A validação em ambiente limpo com Python 3.12 registrou **37 testes aprovados**. Os oito exemplos da CLI também foram executados, com conferência das mensagens e dos códigos de saída.

Os testes de liberação confirmada, pagamento pendente e timeout após efeito verificam as ferramentas acionadas, o estado final do pedido e a resposta apresentada ao usuário. A suíte também exercita propostas de escrita durante consultas, operadores sem permissão, IDs e retornos inválidos, repetição sem progresso, limites de execução e mudança de estado entre a leitura e a escrita. No teste com duas solicitações concorrentes na mesma instância, apenas uma recebe confirmação. Os casos de regressão incluem comandos riscados, chaves JSON duplicadas e interrupção durante a escrita. [Testes de comportamento](tests/test_agent.py) e [testes da CLI](tests/test_cli.py).

## Uso de IA no desenvolvimento

A partir do enunciado, priorizei os riscos de liberar um envio sem autorização, duplicar a operação e comunicar sucesso sem evidência. Defini que os testes de comportamento exercitariam a mesma entrada usada pela CLI. Usei o Codex para propor a gramática de intenção e a estrutura do harness, gerar a implementação e os testes e executar as verificações descritas acima. Uma segunda revisão assistida por IA levou a testes de regressão para comandos riscados e para a orientação ao operador após um timeout.
