# Arquitetura

```
 navegador (central)      navegador (ambulância)
      │  REST + SSE             │  REST + SSE (só a própria ambulância)
      ▼                         ▼
  ┌────────────────── Flask (api.py, app.py) ───────────────────┐
  │ sessão/permissões · validação · SSE (estado 4 Hz + eventos) │
  └───────────────┬──────────────────────────────┬──────────────┘
                  │ comandos (lock)              │ leitura (snapshot, cache por versão)
                  ▼                              ▼
  ┌──────────────────────────── World (world.py) ───────────────────────────┐
  │ tempo simulado t · veículos ativos · prioridades · eventos · persistência│
  │   ┌─────────────┐  ┌──────────────┐  ┌──────────────────────────┐       │
  │   │ PhaseEngine │◄─┤ WavePlanner  │◄─┤ Vehicle (obedece à luz)  │       │
  │   │ 1 por cruz. │  │ ETA, janelas,│  │ cinemática + decisão de  │       │
  │   │ (segurança) │  │ política     │  │ parar/seguir             │       │
  │   └─────────────┘  └──────────────┘  └──────────────────────────┘       │
  └───────────────┬───────────────────────────────────────────────────────────┘
                  ▼
        Recorder → SQLite (WAL) + EventBus (tempo real)
```

## Princípios

- **O backend é a fonte da verdade.** O navegador só desenha o que o servidor envia; nenhuma luz, posição ou ETA é calculada
  na interface. Botões chamam a API; a API chama o `World`.
- **Funciona sem tela aberta.** Um laço em segundo plano (`Runner`, `app.py`) chama `World.step(0,1 s)` continuamente,
  multiplicando o tempo real pelo fator escolhido (0,5x a 10x).
- **Tempo simulado único.** Tudo depende de `World.t`, não do relógio. Por isso (a) o fator de velocidade é trivial,
  (b) os testes são determinísticos e (c) experimentos rodam sem esperar, com o *mesmo* código do modo ao vivo.
- **Um passo da simulação** (`World.step`): 1) `WavePlanner.update` (ETAs e pedidos de prioridade) → 2) `PhaseEngine.tick`
  (aplica, com segurança, e emite mudanças de fase) → 3) cada `Vehicle.step` (lê a luz resultante e decide) →
  4) passagens, telemetria, encerramentos.
- **Concorrência:** um `RLock` no `World` serializa laço, comandos da API e leitura de snapshot. SQLite com lock próprio.

## Tempo real (SSE)

`GET /api/stream` (Server-Sent Events) envia `estado` a cada 0,25 s e `evento` assim que ocorre; o navegador reconecta
sozinho e, se o SSE falhar, cai para *polling* de `/api/estado`. A equipe recebe só a própria ambulância e os próprios eventos.
O snapshot é compartilhado entre clientes enquanto `World.version` não muda.

## Banco de dados (SQLite)

`usuarios`, `ambulancias` (identificador + hash do PIN), `locais`, `semaforos` (+ tempos), `rotas` + `rota_semaforos`
(ordem, via de chegada, distância ao ponto anterior), `atendimentos` (resumo e métricas), `telemetria` (posição/velocidade a 1 Hz),
`etas`, `passagens` (ETA previsto×real, luz, espera, onda cumprida, janela perdida), `mudancas_fase`, `eventos`, `experimentos`.

- `demo=1` marca cadastros de demonstração; `atendimentos.origem_dado` separa `SIMULACAO` (ao vivo) de `EXPERIMENTO`.
- Experimentos gravam atendimentos/passagens/telemetria, mas **não** poluem o feed de eventos ao vivo (`eventos.origem`).
- Ao iniciar: atendimentos e experimentos que ficaram em andamento (queda do servidor) viram `INTERROMPIDO`/`FALHOU`. **Nada é
  apagado por padrão**; a retenção do ciclo ocioso é opcional (`ONDA_VERDE_RETENTION_DAYS`). Migrações só acrescentam colunas.
- Excluir ambulância/rota com histórico apenas as **inativa**, preservando a integridade do histórico.
- No atendimento ao vivo, o `RoutePlanner` pede ao Google Routes API o perfil `TRAFFIC_AWARE_OPTIMAL` diretamente entre
  origem e destino; semáforos não são waypoints obrigatórios. A geometria retornada guia a linha no Google Maps e a posição
  simulada do veículo. O perfil considera trânsito atual quando os dados estão disponíveis.
  Semáforos cadastrados só entram na onda verde quando ficam próximos do caminho escolhido, sem alterar esse caminho.
  As rotas persistidas continuam como referências/entradas de experimento. Durante qualquer trecho ativo, a central ou o
  painel da ambulância pode recalcular a sugestão desde a posição atual. O movimento continua simulado, sem velocidade de
  tráfego em tempo real. Configure `GOOGLE_MAPS_ROUTES_API_KEY` e `GOOGLE_MAPS_JS_API_KEY`; `ONDA_VERDE_ROUTING_PROVIDER=osrm`
  seleciona OSRM como alternativa sem trânsito Google.

## Eventos (central de monitoramento)

Todo acontecimento relevante gera um evento persistido (`eventos`) e entregue ao vivo (SSE): sistema iniciado/emergência/normal;
ambulância cadastrada/editada/excluída; atendimento iniciado/concluído/encerrado; deslocamento iniciado/pausado/retomado;
velocidade alterada; parada simulada; **posição atualizada (a cada 10 s simulados)**; ETA recalculado; **prioridade solicitada,
concedida, recusada e encerrada**; **ambulância parou/retomou no sinal**; mudança de cada semáforo (verde/amarelo/vermelho);
passagem pelo cruzamento; janela perdida; retenção máxima; configuração alterada; erros (inclusive passagem no vermelho por
falta de distância de frenagem e falhas do laço de simulação). A central exibe **todos** por padrão, com a opção
"Somente relevantes" (oculta o ciclo normal sem ambulância) e filtros por tipo, semáforo, ambulância, severidade e período.

## Dados reais × fictícios

`semaforos.georef` e `locais.georef` ∈ {`FICTICIO` (padrão), `APROXIMADO`, `REAL`}. `APROXIMADO` identifica coordenadas
derivadas de referências públicas, sem conferência precisa do ponto. Uma rota é `REAL` somente se origem, destino e todos
os cruzamentos são `REAL`; caso inclua coordenadas aproximadas, fica marcada `APROXIMADO`. O mapa, os selos e as dicas
exibem a proveniência; bancos antigos são migrados sem alterar cadastros personalizados.

## Segurança e permissões

| Ação | Operador/Admin | Equipe |
|---|:--:|:--:|
| Ver central, cadastros, resultados, relatórios | ✔ | — |
| Iniciar/controlar atendimento | qualquer ambulância | só a própria (sempre COM onda verde) |
| Cadastros, tempos de fase, rotas, experimentos, fator de simulação | ✔ | — |
| Ver o painel da ambulância | qualquer | só a própria |
| Controlar semáforos / algoritmo | **ninguém** (só o algoritmo) | — |

- **Modos:** `local` (demonstração; admin/ambulâncias de demonstração; só escuta em 127.0.0.1) e `production` (nenhuma credencial
  padrão; exige `ONDA_VERDE_ADMIN_PASSWORD` ≥ 10 caracteres; não cria ambulâncias de demonstração).
- Senhas e PINs apenas como *hash* (Werkzeug/scrypt); a API nunca devolve hash, senha ou PIN; o frontend não embute credenciais.
- Sessão assinada, `HttpOnly`, `SameSite=Lax`, com validade (8 h) e `Secure` opcional; troca de senha do administrador.
- Limite de 8 falhas de login por minuto por IP e por conta (zera após sucesso).
- Mutações exigem o cabeçalho `X-Requested-With` (CSRF); corpo limitado a 256 KB; entradas validadas (tipos, faixas, NaN/inf).
- Cabeçalhos: `Content-Security-Policy` (sem script inline nem `eval`), `X-Frame-Options: DENY`, `nosniff`, `Referrer-Policy`,
  `Cache-Control: no-store` nas respostas dinâmicas. Todo texto do usuário é escapado na interface.
- Teste que varre **todas** as rotas da API e exige 401 sem sessão (exceto login/logout/config/me).
