> **Relatório histórico da V6.** Os números e achados abaixo são de uma auditoria anterior e não descrevem a execução atual.
> Para os resultados verificados nesta auditoria, consulte [`../AUDITORIA_FINAL_TCC.md`](../AUDITORIA_FINAL_TCC.md).

# Auditoria técnica da V6 — relatório histórico

Escopo: código da V6 (≈ 3,3 mil linhas de Python de produção e ≈ 1,7 mil de testes; ≈ 0,9 mil de JavaScript). Método: execução da suíte, injeção de defeitos nos testes, simulação
aleatória em massa dos algoritmos (≈ 440 atendimentos com ações aleatórias do operador), varredura estática (vulture, ESLint),
execução em Python 3.10 e 3.12, e navegador real (Chromium) em 3 larguras de tela.

## Execução dos testes (números reais)

| Ambiente | Coletados | Aprovados | Reprovados | Ignorados |
|---|--:|--:|--:|--:|
| Baseline da V6 (antes das correções) — Python 3.12 | 73 | 73 | 0 | 0 |
| Final — Python 3.12, tudo | 117 | **117** | 0 | 0 |
| Final — Python 3.10, sem navegador | 114 | 114 | 0 | — |
| Final — Python 3.10, navegador | 3 | — | — | **3** (Chromium do Playwright não baixável nesse ambiente) |

Dependências: `requirements.txt` foi verificado num ambiente mínimo (Python 3.10, sem pytest/Playwright): login, simulação e PDF
funcionam. Nenhum teste "não descoberto" (teste automático varre os arquivos). Os 73 testes originais continuam passando; apenas 3 arquivos tiveram ajustes pontuais (remoção de asserções triviais, esperas do Playwright em forma de função por causa da CSP, fixture de servidor movido para o conftest.py).

## Problemas encontrados e corrigidos

| # | Gravidade | Problema | Correção | Verificação |
|---|---|---|---|---|
| 1 | **Alta** | Ambulância pausada/em parada simulada na aproximação do vermelho **furava a faixa** (até 21 m) e atravessava o cruzamento no vermelho; nenhum teste cobria | Limite da faixa vale sempre; frenagem de emergência quando há sinal fechado ou dentro do cruzamento | `test_pausa_ou_parada_…` (8), `test_pausado_…`, mutante detectado |
| 2 | **Alta** | `JANELA_PERDIDA` só era declarada se o verde não abrisse antes do **fim** da janela (larga): ≈ 1 % das passagens tinham parada sem explicação | `prazo` (ETA − v/2a) passado ao motor; perda atribuída ao veículo certo | propriedade "toda falha de onda tem janela perdida declarada" |
| 3 | Média | Antecedência do verde fixa (≈ 2,5 s) menor que o ponto de decisão de frear do motorista a 60–90 km/h | Antecedência = max(2, v/2a + 1) + 0,08·ETA | `test_antecedencia_do_verde_cresce_com_a_velocidade` |
| 4 | Média | Infração medida no **centro** do cruzamento (48 "passou no vermelho" falsos) | Luz registrada ao cruzar a **faixa de retenção** | `test_luz_da_passagem_e_a_da_faixa…` |
| 5 | Média | Amarelo na zona de dilema: a 90 km/h entrava no vermelho mesmo podendo parar | Para se dá para frear no limite e o amarelo não chega à faixa | `test_amarelo_na_zona_de_dilema…` |
| 6 | Média | Credenciais `admin/admin123` e PINs **exibidos na tela de login**; padrão inseguro único | Credenciais fora do frontend; modos `local`/`production`; produção exige senha ≥ 10 e não cria PINs; recusa iniciar fora de 127.0.0.1 em modo demo; troca de senha + aviso | `test_security.py` (17) |
| 7 | Média | Sem cabeçalhos de segurança/CSP, sessão sem validade, limite de tentativas só por IP, corpo sem limite | CSP sem inline/eval, X-Frame-Options, nosniff, cookie com validade, limite por IP e por conta, 256 KB | `test_security.py` |
| 8 | Média | Reinício apagava o ciclo ocioso com +7 dias (contra o requisito de não apagar registros); experimento "EXECUTANDO" ficava preso após queda | Retenção desligada por padrão; órfãos viram `FALHOU`; 1 experimento por vez | `test_reiniciar_nao_apaga…`, `test_experimento_preso…` |
| 9 | Média | Central ocultava o ciclo dos semáforos por padrão; faltavam eventos de solicitação de prioridade, parada/retomada no sinal, posição e alertas | Padrão "Todos os acontecimentos" + "Somente relevantes"; 4 novos tipos de evento; KPI de alertas; erro ao atravessar no vermelho | `test_eventos_de_solicitacao…`, `test_integracao_completa.py` |
| 10 | Média | Dados fictícios podiam ser confundidos com reais (mapa sem aviso) | Campo `georef`, selos, nota no mapa, dicas; migração de bancos antigos sem perda; ferramenta "Escolher no mapa" | `test_georreferencia…`, `test_migracao…` |
| 11 | Baixa | Menu mobile sem como fechar tocando fora; selo novo estourava a barra superior (+159 px, regressão minha) | Fundo clicável/Esc; selo curto em telas pequenas | `test_responsividade…` |
| 12 | Baixa | Código morto (`counts`, `latlon_polyline`, variáveis JS), pasta residual `{ondaverde`, `requirements.txt` misturando dev, sem `.env.example`/`pytest.ini` | Removidos/criados | vulture e ESLint limpos |
| 13 | Baixa | Teste frágil: antecedência × velocidade confundida pelo ETA; esperas do Playwright usavam `eval` (barrado pela CSP) | Testes corrigidos (justificativa nesta tabela e no texto abaixo); **CSP mantida ativa nos testes** | suíte final |

Os testes alterados/enfraquecidos nunca foram ajustados só para passar: os itens 1–5 foram **correções de produção** com testes novos
que falhavam antes; os ajustes de teste foram por erro do próprio teste (confundimento, expectativa errada, `eval`) e estão
justificados acima.

## Verificação dos algoritmos (simulação em massa)

≈ 440 atendimentos, 1 a 3 ambulâncias, velocidades 30–90 km/h, fases iniciais aleatórias, ações aleatórias do operador
(velocidade, pausa, parada): **0 conflitos de verde, 0 violações de amarelo/entrelinha/verde mínimo/retenção máxima, 0 atendimentos
não concluídos, 0 prioridades residuais**. Passagens no vermelho: 7 em ≈ 1,9 mil, todas classificadas como inevitáveis por distância
de frenagem (ambulância acelerada/pausada muito perto da faixa), registradas como erro.

## O que permanece / limitações

- Coordenadas de origem, destino e semáforos continuam sujeitas à conferência. O sistema oferece a ferramenta (Escolher no mapa + marcar "Real") para registrar pontos verificados.
- As rotas manuais dos experimentos ainda usam os pontos/distâncias cadastrados. Os atendimentos ao vivo obtêm trechos dirigíveis pelo Overpass e calculam o caminho mais rápido localmente; o mapa usa tiles CARTO e o movimento segue simulado, sem GPS.
- Cerca de 11 % das passagens COM têm janela perdida (estrutural: verde mínimo + amarelo + entrelinha); ≈ 10 % das passagens COM têm
  desaceleração forte mesmo sem parada total — a métrica "onda cumprida" (sem parar) não as mostra; o relatório explica.
- A suíte de navegador não rodou em Python 3.10 por falta do Chromium nesse ambiente (rodou no 3.12).
- Servidor de desenvolvimento do Flask; autenticação para escopo acadêmico (não para internet).
- A rede de ruas é consultada no Overpass e fica em cache por 24 horas no processo. Se o servidor não alcançar Overpass e ainda não houver dados em cache para a região, o cálculo informa a falha em vez de traçar um caminho fora das ruas.
