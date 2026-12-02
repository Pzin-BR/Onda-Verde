# Algoritmos

## 1. Controle de um cruzamento (`phase_engine.py`)

Cada cruzamento tem uma via **principal (P)** e uma **transversal (T)** e percorre sempre, nesta ordem:

`P_GREEN → P_YELLOW → CLEAR1 → T_GREEN → T_YELLOW → CLEAR2 → …`  (CLEAR = entrelinha, todos vermelhos)

Padrão: verde P 25 s, verde T 18 s, amarelo 3 s, entrelinha 2 s (ciclo de 53 s). Tudo é configurável por cruzamento e validado
(amarelo 2–6 s, entrelinha 1–5 s, verde mínimo ≥ 4 s, retenção máxima ≥ verdes normais).

**Garantias** (válidas também com prioridade — verificadas por teste *fuzz* com janelas aleatórias):

| | Regra |
|---|---|
| G1 | Dois verdes conflitantes nunca coexistem; entre eles sempre há amarelo **e** entrelinha. A ordem do ciclo nunca muda. |
| G2 | Amarelo e entrelinha nunca são encurtados. |
| G3 | Nenhum verde é cortado antes do **verde mínimo**. |
| G4 | Nenhum verde é estendido além da **retenção máxima**. |
| G5 | Se a troca segura mais rápida possível não cabe no **prazo** do pedido, **não se força o verde**: emite `JANELA_PERDIDA`. |

**Prioridade.** O planejador entrega uma janela `[w_start, w_end]` para uma via `X`:
- verde atual é de `X`: estende-o até `w_end` (se couber na retenção máxima);
- verde atual é da via oposta: encerra-o **no último momento possível**, `w_start − (amarelo + entrelinha)` (respeitando G3),
  preservando o serviço normal à via oposta até o fim;
- sem pedido, vale o ciclo normal. Ao retirar o pedido, o verde estendido termina e o ciclo segue normalmente.

`min_time_until_green` calcula o menor tempo seguro até abrir o verde de `X` (usando o verde *mínimo* das fases intermediárias,
pois a prioridade pode cortá-las). O pedido traz também um **prazo** (`deadline`): o instante limite para o verde abrir até a
ambulância alcançar 120 m do cruzamento. Essa margem busca manter pelo menos 100 m de antecedência após a discretização de
0,1 s da simulação. Se `agora + menor_tempo > prazo`, a janela está perdida (sinalizada uma vez por transição).
(Antes da auditoria o critério era o *fim* da janela, largo demais: esperas reais ficavam sem registro.)
Mudanças de tempos de fase só entram em vigor no início do próximo ciclo.

## 2. Onda verde adaptativa (`wave.py`)

A cada passo, para cada ambulância COM onda verde e cada cruzamento ainda não passado cujo ETA ≤ 90 s (horizonte de coordenação):

1. **ETA cinemático** até o centro do cruzamento: `eta_kinematic(d, v, v_alvo, a)` — acelera de `v` até `v_alvo` com `a = 2,5 m/s²`
   e segue constante. Parada simulada soma o tempo restante; ambulância pausada não tem ETA (nenhuma janela é reservada e os
   semáforos voltam ao normal). É recalculado **do zero a cada passo**: qualquer mudança de posição, velocidade, parada ou
   retomada altera as janelas imediatamente. Não há tabela de tempos fixos.
2. **Janela**: começa no ETA até a posição a 120 m do cruzamento (ou imediatamente se a ambulância já estiver mais perto) e
   termina após a chegada prevista (`ETA + ta`, com `ta = 3 + 0,08·ETA` s). Os 20 m extras dão margem à discretização de 0,1 s
   para manter ao menos 100 m de antecedência. O ETA até essa posição usa a cinemática atual. O motor mantém amarelo, entrelinha,
   verde mínimo e retenção máxima: se a troca não couber com segurança até o prazo, sinaliza `JANELA_PERDIDA` e não força o verde.
3. **Pedido** ao cruzamento: via por onde a rota chega + janela. O motor decide a execução (seção 1).
4. **Passagem**: registra luz, espera, ETA previsto×real; encerra a prioridade **daquele** cruzamento (`PRIORIDADE_ENCERRADA`) e
   recalcula os seguintes. Ao terminar o atendimento todos os pedidos caem e o sistema volta a NORMAL.

**Coordenação entre cruzamentos da rota:** todos os cruzamentos dentro do horizonte (ETA ≤ 90 s) são tratados juntos no
mesmo passo, cada um cortando a via oposta no último momento seguro.

**Várias ambulâncias no mesmo cruzamento:**
- mesma via → sem conflito, janelas unidas, todas passam no mesmo verde;
- vias diferentes → só há conflito se as janelas (mais a folga de troca `amarelo + entrelinha + verde mínimo`) se sobrepõem;
  caso contrário são atendidas em sequência;
- conflito → vence, em ordem: **nível de emergência** (crítica > alta > média) → **menor ETA** → **ordem de solicitação**,
  com **histerese** (quem já tem a troca em andamento só perde para um nível estritamente maior). A perdedora recebe
  `PRIORIDADE_RECUSADA`, segue o ciclo normal e é atendida assim que a disputa se desfaz (ela não fica presa).

## 3. Ambulância simulada (`vehicle.py`)

Cinemática: aceleração 2,5 m/s², frenagem confortável 3 m/s² (emergência 6 m/s²). A cada passo (0,1 s) olha os cruzamentos
à frente (até 400 m) e, para cada luz **do motor de fases** na via por onde chega:

- verde → segue;
- amarelo → para se ainda consegue frear com conforto; na zona de dilema, **para** se ainda dá para parar frenando no limite e o
  amarelo não deve durar até a faixa (> 2 s); senão atravessa;
- vermelho → limita a velocidade ao perfil `v ≤ √(2·a·d)` e para 30 cm antes da faixa (8 m do centro), retomando quando abrir.

O limite da faixa vale **sempre**, inclusive quando a ambulância é pausada ou recebe parada simulada na aproximação (nesse caso
freia no limite de 6 m/s²; defeito encontrado na auditoria). Se a distância até a faixa é menor que a de frenagem máxima, o
cruzamento é marcado como **inevitável** e a passagem gera um evento de **erro**. A luz que vale para a passagem (infração ou
onda cumprida) é a vista ao cruzar a **faixa de retenção**, não a do centro do cruzamento.

Assim o tempo de viagem **emerge** do comportamento real dos semáforos (nada é animação independente).

## 4. Métricas e comparação (`metrics.py`, `experiments.py`)

- **Experimento pareado:** para cada repetição k, sorteia (semente reprodutível) a fase inicial de cada semáforo e executa a
  mesma rota **SEM** e **COM** onda verde a partir do **mesmo** estado inicial. A diferença é atribuível ao algoritmo.
- Definições: *tempo total* = duração do atendimento concluído; *tempo parado* = v < 0,3 m/s retida por semáforo ou parada
  simulada; *nº de paradas* = vezes que parou retida por semáforo; *espera média por parada* = tempo parado em semáforos ÷ paradas;
  *onda cumprida* (por cruzamento) = **verde ao cruzar a faixa e sem parar**; *janela perdida* = a troca segura mais rápida não cabe
  no prazo para abrir o verde até 120 m (a ambulância pode terminar em desaceleração ou parada); *erro do ETA* = ETA real − previsto, com previsão feita ~10 s antes da passagem;
  *redução* = (tempo_SEM − tempo_COM) / tempo_SEM × 100.
- Atendimentos interrompidos não entram nas médias; com poucos dados o sistema avisa (nunca inventa números).

Resultados atuais medidos em SQLite em memória isolado (rede demo atual, 60 km/h, **20 pares por rota, semente 2026**).
São métricas simuladas, não tempos de trânsito real:

| Rota | Tempo médio SEM → COM | Redução das médias | Redução pareada média | Tempo parado SEM → COM | Paradas/atendimento SEM → COM | Onda cumprida SEM → COM | Janelas perdidas COM | Erro absoluto médio do ETA SEM → COM |
|---|---|---:|---:|---|---|---|---:|---|
| ROTA_A | 230,48 → 203,44 s | 11,7 % | 11,5 % | 18,30 → 0,00 s | 1,75 → 0,00 | 50,0 % → 100 % (40/80 → 80/80) | 17 | 3,388 → 0,313 s |
| ROTA_B | 182,14 → 160,09 s | 12,1 % | 11,4 % | 15,45 → 0,03 s | 1,30 → 0,10 | 53,3 % → 96,7 % (32/60 → 58/60) | 13 | 3,318 → 0,293 s |
| ROTA_C | 182,44 → 153,95 s | 15,6 % | 15,0 % | 19,83 → 0,00 s | 1,40 → 0,00 | 48,3 % → 100 % (29/60 → 60/60) | 8 | 3,699 → 0,092 s |

O COM reduziu as médias de duração em 11,7–15,6 % nesta amostra, mas o resultado depende da fase inicial e dos parâmetros
simulados; não garante o mesmo ganho em toda execução. Algumas janelas perdidas não implicam parada: a primeira métrica verifica
se era possível abrir a fase no prazo; "onda cumprida" verifica passagem no verde sem parar.

**Resultados históricos da versão anterior (não usar como resultado atual):** rede de demonstração, 60 km/h, 20 repetições
pareadas por rota, semente 2026:

| Rota | Tempo SEM → COM | Redução (médias) | Redução pareada (média ± desvio; mín–máx) | Tempo parado | Paradas/atend. | Espera por parada | Onda cumprida SEM → COM | Janelas perdidas (COM) | Erro abs. do ETA COM (SEM) |
|---|---|---|---|---|---|---|---|---|---|
| ROTA_A | 156,7 → 122,6 s | **21,8 %** | 20,3 ± 11,2 % (0,9–39,6) | 23,1 → 0,0 s | 2,15 → 0,05 | 10,8 → 0,2 s | 55,0 % → 99,2 % (119/120) | 19 | 0,35 s (2,75 s) |
| ROTA_B | 153,6 → 123,7 s | **19,4 %** | 18,1 ± 10,7 % (0,0–33,8) | 19,6 → 0,0 s | 1,90 → 0,05 | 10,3 → 0,3 s | 43,8 % → 98,8 % (79/80) | 6 | 0,21 s (3,50 s) |
| ROTA_C | 99,1 → 72,3 s | **27,1 %** | 24,7 ± 13,5 % (0,0–49,5) | 18,2 → 0,0 s | 1,45 → 0,00 | 12,6 → 0,0 s | 45,0 % → 100 % (60/60) | 5 | 0,15 s (3,77 s) |

Leituras do conjunto histórico (não representam os resultados atuais da tabela acima):
- O ganho médio é de ≈ 19–27 %, mas varia muito entre repetições (desvio ≈ 11–14 pontos): quando a fase inicial já é favorável, o
  ganho é ≈ 0. É resultado **de simulação** e depende dos parâmetros (tempos de fase, distâncias, velocidade).
- O erro do ETA no cenário SEM é maior porque o ETA assume via livre e ali a ambulância para em vermelhos.
- **Janela perdida × desaceleração:** nas 260 passagens COM, as 230 sem janela perdida passaram **todas** sem desaceleração
  relevante; das 30 com janela perdida, 28 (93 %) terminaram em parada (2) ou desaceleração forte (26; velocidade mínima média de
  43 % da de cruzeiro) e só 2 passaram livres. "Onda cumprida" (sem parar) não captura essas desacelerações; por isso o número de
  janelas perdidas é maior que o de paradas. (Na V6 o critério antigo reportava 0 janelas perdidas: era permissivo demais.)
- A causa típica das janelas perdidas é estrutural: a via oposta acabou de abrir o verde e o **verde mínimo + amarelo + entrelinha**
  não cabem antes da chegada. O sistema respeita a segurança e registra, em vez de forçar o verde.
