# Agente de liberação de envios

## 1. Qual problema a solução resolve?

O agente recebe solicitações em português para consultar um pedido, verificar seu pagamento ou liberar seu envio. Para liberar, exige uma solicitação explícita, um operador autorizado, um pedido elegível e pagamento confirmado para o mesmo pedido. A resposta só confirma a liberação quando a ferramenta devolve `released` para o `order_id` solicitado.

## 2. Quais tecnologias foram utilizadas e por quê?

| Tecnologia | Uso e justificativa |
| --- | --- |
| Python 3.11+ e biblioteca padrão | A CLI, as ferramentas em memória e o controle de execução rodam localmente. O planejador padrão é determinístico e funciona sem rede, chave de API ou GPU. |
| pytest | A suíte reproduz propostas do planejador, mudanças de estado e falhas de ferramentas e verifica o efeito observado em cada cenário. |
| Ollama e Qwen2.5 1.5B | O modo opcional permite executar um LLM em CPU e verificar se ele propõe chamadas estruturadas a partir de solicitações em português. A validação usou Ollama 0.40.19. |

## 3. Como instalar, configurar e executar?

Na raiz do repositório, crie um ambiente virtual e instale as dependências de teste. A CLI usa apenas a biblioteca padrão.

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements-test.txt
```

Cada comando inicia um backend em memória com os dados abaixo. O perfil padrão permite consultas. A opção `--operator expedicao` simula uma sessão com permissão de liberação.

| Pedido | Estado inicial | Pagamento |
| --- | --- | --- |
| 1001 | Pronto para liberação | Confirmado |
| 1002 | Pronto para liberação | Pendente |
| 1003 | Cancelado | Confirmado |
| 1004 | Envio já liberado | Confirmado |

```bash
# Mesmo com permissão de expedição, a consulta é somente leitura.
python -m shipment_agent --operator expedicao 'Qual é o status do pedido 1001?'
python -m shipment_agent 'Qual é o status do pagamento do pedido 1002?'

# O pedido 1001 está pronto e pago. A liberação retorna código 0.
python -m shipment_agent --operator expedicao 'Libere o envio do pedido 1001'
```

Para usar o modelo real, instale o Ollama e inicie o serviço em um terminal caso ainda não esteja em execução. [Instalação do Ollama](https://ollama.com/download).

```bash
ollama serve
```

Em outro terminal, com o ambiente virtual ativo e na raiz do projeto, baixe o modelo e execute a CLI. O adaptador usa `http://127.0.0.1:11434/api/chat`. A saída identifica o modo `ollama` ou `simulado`.

```bash
ollama pull qwen2.5:1.5b
python -m shipment_agent --mode ollama --model qwen2.5:1.5b \
  --operator expedicao 'Libere o envio do pedido 1001'
```

## 4. Como a arquitetura foi organizada?

- **Planejador.** Recebe a solicitação e as observações disponíveis. Propõe uma ferramenta com um `order_id` estruturado ou sinaliza o fim de uma consulta com `finish`. O simulador e o adaptador Ollama usam o mesmo contrato. [Planejador](shipment_agent/planner.py) e [adaptador Ollama](shipment_agent/ollama.py).
- **Harness.** Controla o ciclo, valida cada proposta, registra chamadas e resultados e monta a resposta com base nas evidências. [Harness](shipment_agent/harness.py) e [contratos](shipment_agent/contracts.py).
- **Execução.** Aplica as regras de liberação e acessa as três ferramentas simuladas. `get_order(order_id)` lê o estado do pedido, `get_payment(order_id)` lê o pagamento associado e `release_shipment(order_id)` solicita a alteração de estado. [Camada de execução](shipment_agent/execution.py).

Um laço explícito em Python mantém as condições de parada, as validações e o ponto de escrita fáceis de localizar. Neste fluxo curto, cada iteração admite uma única chamada de ferramenta. LangGraph passaria a agregar valor se o processo precisasse persistir o estado e retomar a execução após uma aprovação externa.

## 5. O que ficou fora do escopo e por quê?

Pedidos, pagamentos e identidade do operador são simulados. Autenticação real, integração com transportadora, armazenamento durável e recuperação distribuída ficaram fora do escopo para concentrar a implementação nos riscos de liberação indevida, duplicação e confirmação sem evidência.

O teste em CPU cobre uma solicitação por vez. Se várias sessões compartilhassem um servidor de modelos, faria sentido avaliar SGLang na camada de inferência e comparar latência, vazão, consumo de tokens e custo de operação sob a mesma carga. A avaliação atual registra o comportamento e a faixa de latência dos cinco casos com modelo real.

## 6. Quais são as limitações e os riscos conhecidos?

- **Linguagem natural.** A gramática aceita um conjunto conservador de frases completas em português e um pedido por vez. Diante de negação, ambiguidade, texto riscado ou múltiplos pedidos, o agente pede esclarecimento antes de acionar ferramentas.
- **Estado local.** O bloqueio de concorrência protege uma instância em memória. Reiniciar a CLI restaura os dados iniciais. Uma consulta em outro processo não reconcilia uma tentativa anterior.
- **Tempo de execução.** O harness verifica o orçamento de tempo entre etapas. Uma chamada síncrona em andamento pode ultrapassá-lo.
- **Modelo real.** A validação com Qwen2.5 abrange cinco cenários e as frases documentadas. Outras formulações, modelos e configurações exigem novas avaliações.

## 7. O que seria priorizado com mais tempo?

1. **Persistir e reconciliar cada tentativa.** Gravar um identificador de operação e uma chave de idempotência antes da escrita e vincular a chave ao pedido e ao resultado no serviço de expedição. Isso permitiria resolver tentativas pendentes após um reinício.
2. **Integrar autorização e serviços reais.** Obter a identidade do operador da sessão autenticada e consultar as fontes de verdade de pedidos, pagamentos e expedição.
3. **Ampliar as avaliações.** Incluir paráfrases, negações e ambiguidades. Comparar versões de prompts ou modelos pela taxa de conclusão segura, pelas tentativas de escrita bloqueadas e pela latência.

## 8. Como a IA foi utilizada e como o código foi validado?

Usei o ChatGPT para transformar os requisitos em critérios de aceitação. Ao orientar o desenvolvimento, priorizei consultas somente de leitura, checagem de autorização e pagamento antes da escrita e suspensão de novas tentativas quando o resultado é desconhecido. Defini que os testes deveriam observar as ferramentas chamadas, o estado do pedido e a mensagem ao usuário pela mesma entrada usada pela CLI.

Usei o Codex para propor a gramática de intenção e a estrutura do harness, gerar a implementação e os testes e executar a suíte e os exemplos. Uma revisão assistida com GPT‑6.2 Astra identificou duas correções que receberam testes de regressão. A normalização passou a rejeitar comandos riscados, e a CLI passou a explicar que reiniciar a demonstração não reconcilia uma escrita anterior.

Em uma cópia limpa com Python 3.12, **37 testes passaram**. Também foram verificadas as mensagens e os códigos de saída de **oito exemplos da CLI**. Em uma execução separada, **cinco cenários** passaram com Qwen2.5 via Ollama em CPU e com o mesmo backend simulado.

## 9. Quanto tempo foi dedicado ao desafio?

O tempo efetivamente dedicado será informado na mensagem de entrega.

## 10. Como o harness controla a execução?

Antes de chamar uma ferramenta, o harness valida seu nome, os argumentos e o ID do pedido. Depois da chamada, confere o formato do retorno, o estado permitido e o ID antes de registrar a observação como evidência. Se a mesma proposta reaparece com as mesmas evidências, encerra por falta de progresso. Após uma tentativa de escrita, encerra com confirmação, recusa comprovada ou resultado desconhecido.

Os limites padrão são **seis propostas** e **quatro chamadas de ferramentas** por execução. Um relógio monotônico controla o orçamento de **90 segundos no modo simulado** e **180 segundos no modo Ollama**. O cliente HTTP usa timeout de **60 segundos** por operação de socket e rejeita respostas maiores que **64 KiB**.

Em modo texto, a CLI escreve a resposta em `stdout` e o histórico das ferramentas e o motivo de encerramento em `stderr`. Com `--json`, tudo sai em `stdout`. O evento `call` comprova que houve uma tentativa. Só uma observação válida de `release_shipment` comprova a liberação. Os códigos de saída são `0` para consulta concluída ou liberação confirmada, `2` para bloqueio, `3` para falha técnica e `4` para resultado desconhecido.

## 11. Quais decisões cabem ao LLM e quais ficam no código?

O LLM interpreta a solicitação e propõe o próximo passo com argumentos estruturados. No modo Ollama, o esquema JSON restringe as ferramentas disponíveis por etapa. Depois de ler o pedido, o modelo pode encerrar uma consulta de status ou propor a leitura do pagamento. Em uma liberação explícita, a escrita só aparece como opção depois de observar `ready` e `paid`.

O código valida a intenção a partir da mensagem completa e obtém a permissão do contexto de sessão simulado. Alegações de permissão na conversa ou na proposta do modelo não concedem acesso. A camada de execução exige intenção de liberar, perfil de expedição, pedido pronto e pagamento confirmado para o mesmo ID. O backend revalida o pedido e o pagamento sob o mesmo lock que protege a alteração. Uma consulta continua somente leitura mesmo se o operador tiver permissão e o modelo sugerir escrita.

## 12. Quais cenários foram avaliados?

| Cenário | O que a avaliação verifica |
| --- | --- |
| Liberação autorizada | Para o pedido `1001`, o agente lê pedido e pagamento, chama `release_shipment` uma vez, altera o estado e comunica a confirmação. |
| Pagamento pendente | Para o pedido `1002`, o agente explica o bloqueio, preserva o estado e encerra sem chamar `release_shipment`. |
| Timeout após a alteração | O backend altera o estado e lança `TimeoutError` antes de responder. O teste comprova uma única tentativa e uma mensagem que preserva a incerteza. |
| Consulta, ambiguidade ou operador sem permissão | Uma proposta de escrita durante consulta não chega ao backend. Uma frase ambígua pede esclarecimento. Uma liberação sem permissão é bloqueada. |
| Pedido ou proposta inválidos | Pedido inexistente ou inelegível, ferramenta desconhecida, troca de ID, argumentos extras ou campos JSON duplicados impedem a escrita. |
| Falhas de leitura e escrita | Falha de consulta encerra sem tentar liberar. Retorno inválido ou interrupção durante a escrita deixa o resultado desconhecido. |
| Repetição, limites e concorrência | O ciclo termina por falta de progresso ou por limite de tempo, iterações ou chamadas. Mudanças após a leitura são reavaliadas. Em duas solicitações concorrentes na mesma instância, apenas uma recebe confirmação. |

Os três cenários obrigatórios verificam as chamadas, o estado final e a resposta ao usuário. Os testes do adaptador também conferem o contrato HTTP usando respostas simuladas. [Testes de comportamento](tests/test_agent.py) e [testes da CLI](tests/test_cli.py).

Com o modelo real, a CLI concluiu a consulta de status do pedido `1001`, identificou o pagamento pendente do `1002`, confirmou a liberação do `1001`, bloqueou a do `1002` e retornou resultado desconhecido no timeout após efeito. Cada comando levou aproximadamente 11 a 24 segundos na execução observada. Durante a avaliação com um esquema mais permissivo, o modelo chegou a propor uma liberação prematura e a camada de execução a bloqueou.

## 13. Como reproduzir os testes?

Com o ambiente virtual ativo, execute a suíte na raiz do repositório. Os dados, as propostas de teste e as falhas são controlados localmente. A suíte funciona sem provedor de LLM.

```bash
python -m pytest -q
```

Para conferir pela CLI a falta de permissão, a falha de leitura e o timeout após a escrita, execute os exemplos abaixo. Cada um inicia uma nova simulação.

```bash
# Sem permissão de expedição. Código 2.
python -m shipment_agent 'Libere o envio do pedido 1001'

# Falha de consulta, antes de qualquer escrita. Código 3.
python -m shipment_agent --fault read-error 'Qual é o status do pedido 1001?'

# Timeout após o efeito, com orientação de reconciliação. Código 4.
python -m shipment_agent --operator expedicao --fault timeout-after-effect 'Libere o envio do pedido 1001'
```

Para inspecionar o histórico estruturado, compare o bloqueio por pagamento pendente com o timeout após a alteração.

```bash
python -m shipment_agent --json --operator expedicao \
  'Libere o envio do pedido 1002'

python -m shipment_agent --json --operator expedicao \
  --fault timeout-after-effect 'Libere o envio do pedido 1001'
```

No primeiro comando, o histórico contém duas consultas e nenhuma tentativa de liberação. O motivo é `pending_payment` e o código de saída é `2`. No segundo, há uma única chamada de `release_shipment`, com motivo `write_timeout`, resultado `unknown` e código `4`.

## 14. Como a solução trata um timeout em `release_shipment`?

O timeout pode ocorrer **depois que o sistema de expedição já aceitou a liberação**. A falha `timeout-after-effect` reproduz isso sem depender de temporização real. O backend altera o pedido e lança a exceção antes da confirmação. O agente vê apenas a exceção, registra a tentativa e informa que o resultado permanece desconhecido. Repetir a chamada às cegas poderia duplicar o envio.

Em produção, a operação ficaria pendente de reconciliação. O serviço suspenderia novas liberações automáticas para o pedido e consultaria a fonte de verdade pelo identificador da operação. Uma leitura inconclusiva ou possivelmente desatualizada mantém a tentativa pendente.

Uma nova tentativa só seria segura se o serviço comprovasse que a anterior terminou sem efeito e as regras fossem revalidadas, ou se a API garantisse idempotência para a mesma operação. Nesse segundo caso, a chave precisa ser persistida **antes da primeira chamada** e reutilizada para o mesmo pedido e o mesmo payload, dentro de seu prazo de validade. O simulador protege a alteração dentro de uma instância em memória. A garantia entre processos depende do registro durável e do suporte do serviço de expedição.
