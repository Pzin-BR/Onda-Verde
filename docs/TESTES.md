# Testes automatizados

```bash
pip install -r requirements-dev.txt && playwright install chromium     # uma vez
python -m pytest tests -q                    # tudo (121)
python -m pytest tests -q -m "not browser"   # sem navegador (118)
python -m pytest tests -q -m browser         # só navegador (3)
```

`pytest.ini` mostra o motivo de qualquer teste ignorado (`-ra`). Os testes de navegador são pulados, com aviso, se o Playwright ou
o Chromium não estiverem instalados. Os demais usam tempo simulado (sem relógio real, sem servidor) e são determinísticos.

**Execução da auditoria neste ambiente:** Python 3.15.2 — 121 aprovados, 0 reprovados e 0 ignorados; os três testes de
navegador rodaram em Chromium 159.0.8154.6. Os fluxos E2E usam um grafo determinístico no limite do serviço Overpass;
endpoints HTTP externos não foram parte dessa validação.

| Arquivo | Testes | O que cobre |
|---|--:|---|
| `test_phase_engine.py` | 19 | ciclo normal exato, alternância segura, **fuzz** de prioridade (8 sementes × 3000 s), verde mínimo/retenção máxima, janela impossível, retorno ao normal, validação de tempos |
| `test_vehicle_eta.py` | 9 | ETA cinemático e recálculo (velocidade, parada, pausa), parar no vermelho/retomar no verde, amarelo, integração com o motor |
| `test_wave.py` | 12 | onda verde COM × SEM, ordem dos eventos, volta ao normal, janela perdida, **duas ambulâncias** (nível, ETA, ordem, mesma via, rotas do seed) |
| `test_audit_regressions.py` | 25 | regressões de frenagem, luz na faixa, dilema do amarelo, antecedência, prazo/janela perdida, propriedade plano↔execução, novos eventos, painel = central, migração, retenção, georreferência e integridade referencial |
| `test_events_persistence.py` | 5 | todos os tipos de evento, persistência após reiniciar, atendimento órfão, dados de demonstração marcados, ausência de hardware |
| `test_api_realtime.py` | 13 | SSE da central e do painel, isolamento da equipe, permissões, CRUD e validações, filtros de eventos |
| `test_security.py` | 18 | modo local × produção, hash, sem credenciais no frontend/API, CSP e cabeçalhos, cookie, troca de senha, limite de tentativas, varredura de **todas** as rotas sem login, XSS, corpo gigante |
| `test_scenarios_reports.py` | 10 | experimento pareado e reprodutível, métricas conferidas contra o banco, avisos, relatórios CSV/PDF, histórico |
| `test_static_contract.py` | 4 | toda URL chamada pelo JS existe; páginas e scripts servidos; ids únicos; sem dependência externa além dos tiles |
| `test_e2e_browser.py` | 2 | fluxo real de chamado/aceite e atualizações nos painéis; responsividade (celular/tablet/desktop), navegação e menu |
| `test_integracao_completa.py` | 1 | fluxo integrado de login → cadastro → chamado/aceite → rota → onda verde → destino hospitalar → histórico → comparação → relatórios |
| `test_road_graph.py` | 1 | obtenção/fallback de rede viária e erros do Overpass |
| `test_route_planner.py` | 2 | associação de nós do S8 e Dijkstra com espera única por cruzamento |

## Requisitos do TCC × testes

| # | Requisito | Onde |
|---|---|---|
| 1–3 | Semáforos normais, alternância segura, nunca dois verdes | `test_phase_engine.py`, verificação a cada passo em `test_wave.py` |
| 4 | Algoritmo de onda verde | `test_wave.py`, `test_audit_regressions.py` |
| 5–6 | ETA e recálculo | `test_vehicle_eta.py`, `test_wave.py::test_recalcula_…` |
| 7–8 | Vermelho / liberação no verde | `test_vehicle_eta.py`, `test_audit_regressions.py` |
| 9 | Retorno ao ciclo normal | `test_phase_engine.py`, `test_wave.py` |
| 10 | Duas ambulâncias | `test_wave.py::test_duas_ambulancias_*` |
| 11–12 | Eventos e persistência | `test_events_persistence.py`, `test_audit_regressions.py` |
| 13–14 | Atualização da central e do painel | `test_api_realtime.py`, `test_e2e_browser.py`, `test_integracao_completa.py` |
| 15 | COM × SEM | `test_scenarios_reports.py` |

## Os testes realmente detectam defeitos? (verificação por mutação)

Registro histórico, não repetido nesta auditoria: foram injetados 37 defeitos deliberados no código de produção
(cópias descartáveis) e os testes pertinentes detectaram 35; 2 são equivalentes (a alteração não muda o comportamento observável
porque outro mecanismo já cobre: o *clamp* da faixa
quando a frenagem máxima já basta, e a limpeza imediata de prioridade, que o passo seguinte do planejador repete). Quatro
mutantes escaparam inicialmente por **fraqueza dos testes** (regra do amarelo, rota "real" mista, admin padrão em
produção mascarado por outra trava, troca de senha barrada pelo motivo errado); os testes foram reforçados e passaram a detectá-los.
