# Testes automatizados

```bash
pip install -r requirements-dev.txt && playwright install chromium     # uma vez
python -m pytest tests -q                    # tudo (117)
python -m pytest tests -q -m "not browser"   # sem navegador (114)
python -m pytest tests -q -m browser         # só navegador (3; ~3 min)
```

`pytest.ini` mostra o motivo de qualquer teste ignorado (`-ra`). Os testes de navegador são pulados, com aviso, se o Playwright ou
o Chromium não estiverem instalados. Os demais usam tempo simulado (sem relógio real, sem servidor) e são determinísticos.

**Execução final (117 coletados):** Python 3.12 — 117 aprovados, 0 reprovados, 0 ignorados. Python 3.10 — 114 aprovados, 0
reprovados e os 3 de navegador **ignorados** (o Chromium do Playwright desse ambiente não pôde ser baixado; rodam no 3.12).

| Arquivo | Testes | O que cobre |
|---|--:|---|
| `test_phase_engine.py` | 19 | ciclo normal exato, alternância segura, **fuzz** de prioridade (8 sementes × 3000 s), verde mínimo/retenção máxima, janela impossível, retorno ao normal, validação de tempos |
| `test_vehicle_eta.py` | 9 | ETA cinemático e recálculo (velocidade, parada, pausa), parar no vermelho/retomar no verde, amarelo, integração com o motor |
| `test_wave.py` | 12 | onda verde COM × SEM, ordem dos eventos, volta ao normal, janela perdida, **duas ambulâncias** (nível, ETA, ordem, mesma via, rotas reais do seed) |
| `test_audit_regressions.py` | 25 | defeitos da auditoria (pausa na aproximação do vermelho, luz na faixa, dilema do amarelo, antecedência × velocidade, prazo/janela perdida, propriedade plano↔execução), novos eventos, painel = central, migração, retenção, georreferência, integridade referencial |
| `test_events_persistence.py` | 5 | todos os tipos de evento, persistência após reiniciar, atendimento órfão, dados de demonstração marcados, ausência de hardware |
| `test_api_realtime.py` | 13 | SSE da central e do painel, isolamento da equipe, permissões, CRUD e validações, filtros de eventos |
| `test_security.py` | 17 | modo local × produção, hash, sem credenciais no frontend/API, CSP e cabeçalhos, cookie, troca de senha, limite de tentativas, varredura de **todas** as rotas sem login, XSS, corpo gigante |
| `test_scenarios_reports.py` | 10 | experimento pareado e reprodutível, métricas conferidas contra o banco, avisos, relatórios CSV/PDF, histórico |
| `test_static_contract.py` | 4 | toda URL chamada pelo JS existe; páginas e scripts servidos; ids únicos; sem dependência externa além dos tiles |
| `test_e2e_browser.py` | 2 | central + painel atualizando sozinhos; responsividade (celular/tablet/desktop) e menu |
| `test_integracao_completa.py` | 1 | **cenário de 21 passos** (login → cadastro → ocorrência → onda verde → eventos → painel → conclusão → histórico → comparação → relatórios) |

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

Injetei 37 defeitos deliberados no código de produção (cópias descartáveis) e rodei os testes pertinentes: **35 foram detectados;
2 são equivalentes** (a alteração não muda o comportamento observável porque outro mecanismo já cobre: o *clamp* da faixa
quando a frenagem máxima já basta, e a limpeza imediata de prioridade, que o passo seguinte do planejador repete). Quatro
mutantes escaparam inicialmente por **fraqueza dos meus testes** (regra do amarelo, rota "real" mista, admin padrão em
produção mascarado por outra trava, troca de senha barrada pelo motivo errado); os testes foram reforçados e passaram a detectá-los.
