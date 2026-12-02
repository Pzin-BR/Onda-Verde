# Auditoria Técnica e Funcional Final — Onda Verde

## 1. Resumo executivo

O projeto é uma simulação web de prioridade semafórica para ambulâncias, sem ligação a hardware, GPS ou semáforos reais.
Foram analisados o backend Flask, o banco SQLite, os algoritmos de controle/rota, a interface, os relatórios, os testes e a
documentação relacionada.

Após corrigir falhas confirmadas e ajustar testes que estavam incompatíveis com os fluxos atuais, a suíte completa terminou
com **121 aprovados, 0 reprovados e 0 ignorados**, incluindo três testes no Chromium. Uma execução isolada dos testes sem
navegador terminou com **118 aprovados e 3 testes de navegador desmarcados**. O scanner `pip-audit` não encontrou
vulnerabilidades conhecidas nas dependências verificadas.

O resultado não certifica segurança ou operação em tráfego real. A validação do roteamento não consultou os serviços
Overpass ao vivo; usa dados determinísticos no limite externo para manter os testes reproduzíveis. Coordenadas seed
continuam aproximadas e devem ser conferidas antes de qualquer apresentação que as descreva como pontos exatos.

## 2. Ambiente e método

- Windows; Python **3.15.2**, pytest **9.2.0**, Playwright **1.65.3** e Chromium **159.0.8154.6**.
- Suíte completa da auditoria anterior: `.\.venv\Scripts\python.exe -m pytest tests -q --tb=short` — **121 passed in 143.03s**.
- Subconjunto não-browser nesta revisão: `.\.venv\Scripts\python.exe -m pytest tests -q -m "not browser" --tb=short` — **118 passed, 3 deselected in 91.94s**.
- Dependências: `.\.venv\Scripts\python.exe -m pip_audit --progress-spinner off` — **No known vulnerabilities found**.
- Diagnósticos Pylance do workspace: sem erros bloqueantes; somente avisos/hints de símbolos não acessados em alguns módulos e
  parâmetros fixture/teste. Verificações sintáticas de `ondaverde/app.py`, `ondaverde/seed.py` e
  `tests/test_audit_regressions.py` não encontraram erros.
- A primeira execução da suíte antes das correções teve **22 falhas, 95 aprovados e 3 ignorados**. A maior parte das falhas
  veio de testes desatualizados em relação a rotas, seletores e fluxos atuais; também foi reproduzido um overflow mobile
  real. A correção de segurança acrescentou uma asserção, elevando o total coletado para 121.
- Testes e experimento comparativo adicional usaram bancos temporários ou SQLite em memória. Não foram alterados banco de
  dados persistente, `.env` ou chave de sessão.

## 3. Tecnologias e estrutura analisadas

**Tecnologias identificadas:** Python, Flask, SQLite, Server-Sent Events, HTML/CSS/JavaScript, Leaflet, CARTO, OpenStreetMap
via Overpass, Dijkstra próprio, pytest, Playwright/Chromium, ReportLab e Matplotlib.

**Componentes principais examinados:**

- `ondaverde/`: aplicação/API, configuração, autenticação, banco e seed; motor de fases, onda verde, veículos, mundo e
  roteamento; gravação de eventos, métricas, experimentos e relatórios.
- `ondaverde/static/`: central de monitoramento, painel da ambulância, mapa, telas de cadastros/resultados e estilos
  responsivos.
- `tests/`: testes unitários, de API/persistência/segurança, rota e algoritmo, integração e navegador.
- `README.md`, `docs/ARQUITETURA.md`, `docs/ALGORITMOS.md` e `docs/TESTES.md`.

As funcionalidades anunciadas de simulação, prioridade, ETA, rotas, SSE, histórico, experimentos pareados e exportação
possuem implementação e cobertura automatizada. A documentação antiga de auditoria foi identificada como histórica e
rotulada como tal; os resultados atuais estão neste arquivo.

## 4. Testes executados

| Arquivo/módulo | Qtde. | Evidência principal |
|---|---:|---|
| `test_phase_engine.py` | 19 | Ciclo, alternância segura, verde mínimo/máximo, prioridades e fuzz de fases |
| `test_vehicle_eta.py` | 9 | ETA, aceleração/frenagem, pausa e comportamento nos sinais |
| `test_wave.py` | 12 | Coordenação, janela perdida, replanejamento e ambulâncias simultâneas |
| `test_audit_regressions.py` | 25 | Frenagem, dilema do amarelo, faixa de retenção, antecedência, eventos, georreferência e migração |
| `test_events_persistence.py` | 5 | Eventos, persistência, interrupção e dados demo |
| `test_api_realtime.py` | 13 | API/SSE, permissões, isolamento de equipe, CRUD e filtros |
| `test_security.py` | 18 | Sessões/cookies, autenticação, hash, autorização, entradas, XSS e limite de tentativas |
| `test_scenarios_reports.py` | 10 | Experimentos, métricas, reprodutibilidade, histórico, PDF e CSV |
| `test_static_contract.py` | 4 | Contratos de URL, recursos estáticos e identificadores |
| `test_e2e_browser.py` | 2 | Fluxo real no navegador e responsividade |
| `test_integracao_completa.py` | 1 | Fluxo integrado de chamado, atendimento, histórico, experimento e relatórios |
| `test_road_graph.py` | 1 | Busca/fallback e erros no limite Overpass |
| `test_route_planner.py` | 2 | Associação de nós do S8 e espera de cruzamento no Dijkstra |
| **Total** | **121** | **121 aprovados, 0 reprovados, 0 ignorados** |

### Fluxos observados no navegador

Os três testes browser passaram em Chromium. O fluxo automatizado cobre login, chamado e aceite pela equipe, atualização
dos painéis, rota/ETA, pausa e retomada, eventos de prioridade, chegada, seleção de hospital, conclusão, histórico,
experimento e exportações PDF/CSV. A responsividade foi verificada em 390, 820 e 1500 px, incluindo ausência de rolagem
horizontal e comportamento do menu.

Isso não equivale a uma inspeção manual exaustiva de cada formulário, a teste de acessibilidade ou a compatibilidade com
outros navegadores.

## 5. Testes não executados e motivos

- **Overpass e CARTO ao vivo:** não foram exercitados nesta auditoria. Os testes de integração substituem somente a fronteira
  de obtenção de ruas por grafo determinístico; executar contra serviços externos instáveis prejudicaria a reprodutibilidade.
  Portanto, não há evidência de disponibilidade atual desses provedores.
- **Python 3.10/3.12:** não foram reexecutados nesta auditoria; a evidência desta execução é Python 3.15.2.
- **Teste de mutação:** os números documentados em `docs/TESTES.md` são históricos e não foram repetidos.
- **Penetração/DAST, carga concorrente e acessibilidade:** não foram executados. O teste de dependências é um scanner de
  CVEs conhecidos, não uma auditoria dinâmica completa.
- **Hardware, GPS e trânsito real:** não se aplicam à implementação declaradamente simulada e não foram testados.
- **Exercício de contingência operacional em produção:** não realizado; não houve deploy nem uso de produção.

## 6. Bugs encontrados, gravidade e correções

| # | Gravidade | Arquivo/local aproximado | Descrição e consequência | Correção/estado |
|---|---|---|---|---|
| 1 | Média | `ondaverde/app.py:99` | Cookie de sessão poderia ser emitido sem `Secure` em produção, permitindo envio em conexão HTTP caso o serviço fosse configurado incorretamente. | Produção agora exige `SESSION_COOKIE_SECURE`; regressão verifica o cookie de login em `tests/test_security.py:123`. **Corrigido.** |
| 2 | Média | `ondaverde/static/css/app.css:199,206` | Em viewport estreita, o grid e o cabeçalho do mapa podiam exceder a largura visível e esconder conteúdo. | Coluna do grid com largura mínima zero e cabeçalho/chip adaptáveis; teste browser em 390 px verifica overflow. **Corrigido.** |
| 3 | Média | `ondaverde/seed.py:91,112,119` | Coordenadas de semáforos seed, documentadas como aproximadas, eram rotuladas `REAL`; o mapa podia transmitir precisão não verificada. | Seeds e migração dos registros demo legados agora usam `APROXIMADO`; teste valida semáforos, rotas e snapshot. **Corrigido.** |
| 4 | Baixa | `tests/` (API, integração, navegador, ondas) | Contratos e seletores antigos provocavam falhas e não validavam o fluxo atual; havia também uma asserção sem poder de detecção (`... or True`). Isso reduzia a confiança na suíte. | Testes alinhados à API/fluxo atual, uso de grafo determinístico na fronteira Overpass e remoção da asserção vacuosa. **Corrigido.** |
| 5 | Baixa | `README.md`, instalação/testes | O comando `source` e o uso implícito do ambiente virtual não eram executáveis diretamente no PowerShell, dificultando seguir as instruções neste Windows. | Instruções separadas para PowerShell e Linux/macOS, sem exigir ativação no Windows. **Corrigido.** |
| 6 | Baixa | `ondaverde/static/js/common.js:21,89,250` | Não há segundo provedor de tiles CARTO; se o serviço cair, o mapa perde o fundo cartográfico. | **Permanece como limitação**; não adicionei novo provedor porque a solicitação proíbe funcionalidades novas. A API mostra erro se a chave estiver ausente. |

Não foi evidenciado defeito crítico ou alto nesta execução. O resultado não exclui problemas fora dos cenários cobertos.

## 7. Segurança

### Achado reportado

| # | Severity | File | Lines | Vulnerability | Confidence |
|---|----------|------|-------|---------------|------------|
| 1 | 🟡 MEDIUM | `ondaverde/app.py` | 99 | Cookie de sessão sem atributo `Secure` em produção; corrigido e coberto por regressão | 9/10 |

Foram verificados por testes armazenamento de senha/PIN como hash, proteção de rotas por perfil, sessões, cabeçalhos,
validação de entradas, CSRF por cabeçalho de requisição, XSS, tamanho máximo do corpo e limitação de tentativas de login.
O `pip-audit` não reportou CVEs conhecidos. Não foram expostos segredos.

**Limite:** a verificação de código e os testes automatizados não equivalem a pentest independente. O sistema continua sendo
uma aplicação acadêmica; não deve ser exposto à internet sem revisão de deployment, TLS, configuração de proxy e controles
adicionais.

## 8. Avaliação dos algoritmos

- **Motor de semáforos:** 19 testes passaram para transições, alternância, segurança entre vias, mínimos/máximos e prioridades.
  O teste de fuzz percorre sequências longas de solicitações; não é certificação de controlador físico.
- **Onda verde:** 12 testes passaram para ETA, atualização, janelas, prioridades simultâneas e passagem. O pedido abre a fase
  prevista a 120 m para manter ao menos 100 m de antecedência após a discretização; `test_prazo_da_onda_verde_e_quando_a_ambulancia_chega_a_120m`
  valida esse limite. Quando a troca segura não cabe no prazo, o motor não força o verde e registra janela perdida.
- **Veículos:** testes cobrem frenagem, parada na faixa, retomada, amarelo, pausa e chegada. Passagem inevitável por distância
  de frenagem é registrada como erro, não tratada como passagem segura.
- **Rotas:** testes cobrem Dijkstra, direção/ruas, S8 e espera única por cruzamento. A validação de integração usa dados de
  rua determinísticos; o acesso ao serviço Overpass real continua externo.

## 9. Frontend e integração

O fluxo central ↔ painel foi exercitado no Chromium, incluindo despacho/aceite, atualizações de estado, viagem, eventos e
conclusão. A central e o painel receberam dados consistentes na comparação do mesmo mundo. A responsividade foi testada nos
três tamanhos citados. Não foi declarada aprovação de telas ou interações não cobertas pelos testes de navegador.

O fluxo integrado também verificou persistência em banco temporário, histórico, métricas do experimento e assinaturas/
formatos PDF e CSV. Os relatórios passaram verificações de conteúdo/tipo e assinatura de arquivo; não foi feita revisão
visual de todas as páginas PDF.

## 10. Experimentos COM × SEM onda verde

Foi executado um experimento novo em SQLite **em memória**, com a configuração atual: 20 pares por rota, semente 2026,
velocidade 60 km/h. Isso gerou 60 pares (120 atendimentos simulados), sem usar nem alterar o banco persistente.

| Rota | Tempo médio SEM → COM (s) | Redução das médias | Redução pareada média | Tempo parado SEM → COM (s) | Paradas por atendimento SEM → COM | Onda cumprida SEM → COM | Janelas perdidas COM | Erro absoluto médio do ETA SEM → COM (s) |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| ROTA_A | 230,48 → 203,44 | 11,7% | 11,5% | 18,30 → 0,00 | 1,75 → 0,00 | 50,0% → 100% | 17 | 3,388 → 0,313 |
| ROTA_B | 182,14 → 160,09 | 12,1% | 11,4% | 15,45 → 0,03 | 1,30 → 0,10 | 53,3% → 96,7% | 13 | 3,318 → 0,293 |
| ROTA_C | 182,44 → 153,95 | 15,6% | 15,0% | 19,83 → 0,00 | 1,40 → 0,00 | 48,3% → 100% | 8 | 3,699 → 0,092 |

As percentagens descrevem somente esta configuração simulada, com fases iniciais pareadas. Não garantem ganho em todos os
cenários ou em tráfego real. Os testes verificam que as duas condições iniciais são iguais, métricas batem com os registros
do banco, a semente reproduz o experimento e os endpoints produzem CSV/PDF.

## 11. Limitações conhecidas e recomendações antes da apresentação

1. Conferir no mapa os dez pontos de semáforo seed. Manter `APROXIMADO` até confirmação e usar `REAL` apenas após verificação
   explícita das coordenadas.
2. Ensaiar a apresentação com conectividade normal e explicar que Overpass/CARTO são serviços externos; a falha HTTP 502 ou
   timeout do Overpass não pode ser eliminada pelo simulador. Verificar os provedores e cache antes da demonstração.
3. Executar novamente a suíte no Python mínimo suportado (3.10) se essa versão for usada na banca/ambiente de entrega.
4. Apresentar os parâmetros e a semente dos experimentos; descrever os resultados como simulação, sem prometer redução fixa
   ou superioridade em toda repetição.
5. Manter o sistema em ambiente local. Se houver demonstração remota, usar HTTPS e revisar secret, proxy, cookies e
   autenticação antes; não usar as credenciais de demonstração.
6. Preservar cópias do banco e dos resultados antes de qualquer limpeza ou nova execução; esta auditoria não apagou dados.

**Arquivos alterados nesta auditoria:** `.env.example`, `README.md`, `AUDITORIA_FINAL_TCC.md`, `docs/ALGORITMOS.md`, `docs/ARQUITETURA.md`,
`docs/AUDITORIA.md`, `docs/TESTES.md`, `ondaverde/app.py`, `ondaverde/seed.py`,
`ondaverde/static/css/app.css`, `tests/conftest.py`, `tests/test_api_realtime.py`,
`tests/test_audit_regressions.py`, `tests/test_e2e_browser.py`, `tests/test_events_persistence.py`,
`tests/test_integracao_completa.py`, `tests/test_scenarios_reports.py`, `tests/test_security.py` e
`tests/test_wave.py`. Nenhum commit foi criado.

## Revisão Final de Entrega

### Correções anteriores rechecadas

- Segurança: em produção, `SESSION_COOKIE_SECURE` continua obrigatório; o teste de login confere também o atributo `Secure`
  no cabeçalho do cookie.
- Georreferência: banco em memória confirmou **10/10 semáforos** `APROXIMADO` e as três rotas demo também `APROXIMADO`.
- Responsividade: o teste Chromium de 390 px verifica que não há rolagem horizontal; os testes de interface seguem passando.
- Onda verde: o teste confere abertura planejada a 120 m e distância mínima de 100 m no instante de abertura.

### Serviços externos e alternativas

| Serviço | Verificação ao vivo | Resultado |
|---|---|---|
| Overpass primário configurado | Consulta POST pequena e sintética (não foi extraída a rede viária de Bagé) | **HTTP 502** nesta tentativa |
| Primeiro espelho Overpass (`ovp.dresel.systems`) | Mesma consulta sintética, após falha do primário | **HTTP 200**, JSON válido |
| CARTO raster tile | Requisição de um tile, com chave configurada sem exibir seu valor | **HTTP 200**, `image/png` |

O roteador tem três espelhos configurados e reutiliza cache de ruas por até 24 h; o teste unitário simula HTTP 502 do primário
e confirma tentativa do primeiro espelho. Se todos os provedores falharem e não houver cache para a região, o sistema informa
a falha em vez de inventar uma rota. No CARTO, **não há provedor alternativo de tiles**: sem chave, a API de configuração
responde 503; se o servidor de tiles ficar indisponível após carregar o mapa, o fundo cartográfico pode ficar vazio. Os
elementos simulados do mapa não substituem o basemap como alternativa offline. Nenhuma nova funcionalidade foi adicionada
para ocultar essa dependência.

### Fluxo, dados e relatórios

- A suíte completa foi executada novamente nesta revisão final: **121 passed, 0 failed, 0 skipped** em 110,30 s.
  Inclui os três testes Chromium: fluxo de ocorrência da chamada à finalização, atualização da central e painel da equipe,
  eventos, histórico, experimento e download de PDF/CSV. Os fluxos de rota usam grafo determinístico na fronteira Overpass.
- Os testes comparam os dados da central e do painel para o mesmo estado do mundo; verificam persistência/eventos e conferem
  métricas e exportações com os registros do banco. O teste integrado validou PDF e CSV reais gerados pelo aplicativo.
- Os experimentos atuais foram repetidos em SQLite em memória: 20 pares por rota, semente 2026 e 60 km/h. Médias SEM/COM e
  reduções documentadas nas três rotas foram reproduzidas exatamente; os dados persistentes não foram alterados.

### Ambiente limpo, dependências e configuração

- Criei um venv temporário vazio, instalei `requirements.txt` sem erro e iniciei `run.py` na porta local 5578 com banco
  temporário. Login e endpoints de configuração/estado responderam HTTP 200; o estado retornou os dez semáforos aproximados,
  recursos estáticos responderam HTTP 200 e o evento `SISTEMA_INICIADO` foi persistido.
- O startup emitiu o aviso informativo do Flask de que `python-dotenv` não está instalado; a aplicação tem parser próprio
  para `.env`, e o startup/endpoints foram bem-sucedidos. O aviso do servidor de desenvolvimento também é esperado para uso
  local, não para produção. Nenhuma dependência obrigatória faltou.
- Os arquivos essenciais conferidos (`README.md`, `.env.example`, manifests, `run.py`, `pytest.ini`, aplicação, roteador,
  Leaflet/Chart.js e teste de integração) estavam presentes. O `.env.example` tem senha, secret e chave CARTO vazios; nenhum
  valor secreto foi copiado para o relatório.
- A instrução de instalação foi ajustada para comandos explícitos de PowerShell e Linux/macOS, evitando o comando `source`
  em instruções de Windows. O `pip-audit` da revisão anterior não encontrou vulnerabilidades conhecidas.
- A instância de revisão usou apenas banco temporário; servidor de revisão foi encerrado após o teste e os dados temporários
  serão removidos. Nenhum banco do usuário foi apagado ou alterado.

### Atenção manual e prontidão

1. A tentativa externa mostrou que o Overpass primário está respondendo 502 neste momento; o primeiro espelho respondeu 200.
   Antes da banca, confirmar conectividade e que a busca regional de ruas de Bagé funciona/cacheia. A consulta pequena não
   prova que o extrato completo da cidade será servido.
2. Confirmar que a chave CARTO da máquina de apresentação está configurada e que um tile carrega; se o CARTO cair, o projeto
   não tem outro provedor de mapa.
3. Conferir visualmente no mapa os pontos aproximados antes de apresentá-los como localização precisa. Não marcar como `REAL`
   sem validação.
4. A suíte final foi executada em Python 3.15.2; Python 3.10 e 3.12 não foram repetidos nesta revisão.

**Conclusão:** há evidência suficiente para considerar o projeto **pronto para uma demonstração acadêmica local**, com
conexão funcional e a chave CARTO configurada nesta máquina. Não está comprovada disponibilidade contínua dos serviços
externos, nem é um sistema de controle de tráfego real ou pronto para produção.
