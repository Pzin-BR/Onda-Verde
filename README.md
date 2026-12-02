# Onda Verde — gerenciamento inteligente de semáforos com prioridade para ambulâncias

**Simulação computacional 100 % software.** Não há Arduino, ESP32, RFID, sensores, GPS ou qualquer hardware: o sistema
simula uma ambulância percorrendo uma rota enquanto um algoritmo de **onda verde adaptativa** coordena os semáforos dos
cruzamentos, sempre respeitando as regras de segurança do ciclo semafórico. A ambulância simulada **obedece aos semáforos
do backend**; por isso comparar **SEM × COM onda verde** tem significado: a diferença de tempo vem de quantas vezes ela
precisou parar.

> Tudo o que se move ou muda aqui é simulado. A rede de 10 cruzamentos, as rotas e as 3 ambulâncias iniciais são **dados de
> demonstração** (selo `DEMO`). Os cruzamentos seed usam coordenadas aproximadas de locais semaforizados documentados;
> não representam levantamento municipal. Veja [Dados reais × fictícios](#dados-reais--fictícios).

## Funcionalidades

- **Controle de semáforos** por cruzamento (via principal × transversal) com verde, amarelo, entrelinha (todos vermelhos),
  verde mínimo, retenção máxima e coordenação entre os cruzamentos de uma mesma rota.
- **Onda verde adaptativa:** ETA recalculado a cada passo, janelas de passagem, política para ambulâncias simultâneas,
  registro de janelas perdidas, encerramento da prioridade a cada passagem.
- **Central de monitoramento:** indicadores, mapa Leaflet/CARTO, semáforos ao vivo,
  atendimentos em andamento e **todos os acontecimentos em tempo real** com filtros.
- **Painel da ambulância** (interface separada): rota, posição, velocidade, ETA, próximos cruzamentos e situação da onda verde.
- **Cadastros:** ambulâncias (identificador digital + PIN), cruzamentos e tempos de fase, locais, rotas.
- **Histórico, resultados e relatórios:** experimentos pareados SEM × COM, gráficos, PDF e CSV.
- **Acesso por perfil:** operador/administrador × equipe da ambulância.

## Tecnologias

Python 3.10+ · Flask · SQLite · Server-Sent Events (tempo real) · HTML/CSS/JavaScript puro · Leaflet ·
Chart.js · ReportLab + Matplotlib (PDF) · pytest + Playwright (testes). Chart.js vem embutido (`ondaverde/static/vendor`).

## Arquitetura (resumo)

```
navegador (central / painel da ambulância) ── REST + SSE ──► Flask (api.py)
                                                              │
                                  World (world.py) ◄── fonte da verdade, tempo simulado
              ┌──────────────┬──────────────┴────────────┬─────────────┐
        PhaseEngine      WavePlanner                 Vehicle        Recorder → SQLite + eventos ao vivo
     (segurança, 1 por   (ETA, janelas,         (obedece à luz)
       cruzamento)        política)
```

O navegador só desenha o que o servidor envia. Um laço em segundo plano avança a simulação com ou sem tela aberta.
Detalhes em [`docs/ARQUITETURA.md`](docs/ARQUITETURA.md) e [`docs/ALGORITMOS.md`](docs/ALGORITMOS.md).

## Instalação

**Windows (PowerShell):**

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
```

**Linux/macOS:**

```sh
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
```

## Configuração

Copie `.env.example` para `.env` e configure a chave gratuita do CARTO em `ONDA_VERDE_CARTO_API_KEY`.
O roteador usa dados viários do OpenStreetMap e calcula o caminho localmente com Dijkstra; não usa uma API de rotas.

| Variável | Padrão | Função |
|---|---|---|
| `ONDA_VERDE_ENV` | `local` | `local` = demonstração neste computador; `production` = sem credenciais padrão |
| `ONDA_VERDE_ADMIN_PASSWORD` | — | senha do administrador na primeira execução (obrigatória em `production`, mínimo 10 caracteres) |
| `ONDA_VERDE_HOST` / `PORT` | `127.0.0.1` / `5000` | o modo local recusa iniciar fora de 127.0.0.1 |
| `ONDA_VERDE_DATA` | `data` | pasta do banco SQLite |
| `ONDA_VERDE_SECRET` | gerada em `data/secret.key` | chave de assinatura das sessões |
| `ONDA_VERDE_COOKIE_SECURE` | `0` local; `1` em `production` | em produção o atributo `Secure` é obrigatório; sirva somente por HTTPS |
| `ONDA_VERDE_RETENTION_DAYS` | `0` | `0` preserva registros; `N` habilita retenção do ciclo ocioso |
| `ONDA_VERDE_CARTO_API_KEY` | — | chave de basemaps CARTO usada para carregar os tiles no mapa |
| `ONDA_VERDE_OSM_OVERPASS_URL` | `https://overpass-api.de/api/interpreter` | serviço que fornece dados de ruas ao roteador; opcional |
| `ONDA_VERDE_OSM_TIMEOUT_S` | `25` | tempo por tentativa de obter os dados de ruas (há margem para a resposta do Overpass) |

A chave de basemaps é enviada ao navegador junto aos pedidos de tiles; ela não é uma senha privada. O mapa precisa de conexão
para carregar tiles CARTO. O roteador consulta ruas pelo Overpass e executa Dijkstra no servidor; a rede é mantida em cache
por 24 horas no processo. O traçado respeita a geometria e o sentido das ruas do OpenStreetMap.
## Execução

```bash
python run.py        # http://127.0.0.1:5000
```

No Windows PowerShell, sem ativar o ambiente virtual, use `.\.venv\Scripts\python.exe run.py`.
O banco é criado em `data/onda_verde.db` e **persiste entre reinicializações** (para zerar, apague a pasta `data/`).
Bancos de versões anteriores são migrados automaticamente, sem perda de dados.

## Acesso ao sistema

**Credenciais de DEMONSTRAÇÃO — valem somente no ambiente local (`ONDA_VERDE_ENV=local`) e na primeira criação do banco:**

| Perfil | Usuário | Senha / PIN |
|---|---|---|
| Operador / Administrador | `admin` | `admin123` |
| Equipe da ambulância | `AMB-01` / `AMB-02` / `AMB-03` | `1111` / `2222` / `3333` |

Troque a senha do administrador em **Alterar senha** (menu lateral); o sistema avisa enquanto a senha de demonstração estiver
em uso. Senhas e PINs são guardados apenas como *hash*. Em `production` essas credenciais não existem.

### Criar e acessar uma ambulância no Render

Em `ONDA_VERDE_ENV=production`, o sistema não cria automaticamente a ambulância `AMB-01` nem outra conta de demonstração.
Cada ambulância precisa ser cadastrada depois da primeira inicialização:

1. Abra a aplicação do Render e faça login com o administrador configurado por `ONDA_VERDE_ADMIN_USER` e
   `ONDA_VERDE_ADMIN_PASSWORD`.
2. No menu lateral, acesse **Ambulâncias**.
3. Clique em **Nova ambulância**.
4. Informe um identificador com 2 a 20 caracteres, por exemplo `AMB-01`.
5. Informe o nome e, opcionalmente, a placa.
6. Selecione o tipo da ambulância.
7. Informe um PIN numérico com 4 a 8 dígitos, por exemplo `1234`.
8. Clique em **Salvar**.

Depois faça logout e selecione a aba **Equipe da ambulância** na tela de login. Informe o mesmo identificador e PIN cadastrados.
Um login correto abre exclusivamente o painel de `/ambulancia`; o perfil de equipe não possui acesso administrativo.

Os PINs são armazenados como hash no SQLite. Para trocar o PIN, o administrador deve editar a ambulância e preencher o campo
PIN com o novo valor. Não use a senha administrativa no campo PIN.

**Operação da ambulância:**

1. O administrador acessa a **Central de monitoramento**.
2. Em **Enviar chamado à ambulância**, seleciona a ambulância cadastrada e o local.
3. O chamado é enviado e aparece no painel da equipe.
4. A equipe faz login e aceita ou recusa o chamado.
5. Após aceitar, a equipe acompanha rota, posição, velocidade, ETA e estado da onda verde.

## Como iniciar uma ocorrência

1. Entre como `admin` → **Central de monitoramento** → cartão **Enviar chamado à ambulância**.
2. Selecione a ambulância e o local cadastrado ou informe endereço e marque o ponto no mapa Leaflet. A base é definida pelo
   cadastro do tipo `BASE`; o algoritmo Onda Verde calcula o caminho de menor tempo estimado pelas ruas, considerando a
   espera dos semáforos somente quando o trajeto passa por eles.
3. Defina emergência (crítica/alta/média) e cenário (COM/SEM onda verde) → **Enviar chamado**. A equipe aceita o chamado no
   painel da ambulância; então o percurso é calculado e iniciado. A ambulância sai da base e segue ao chamado. Quando chegar,
   escolha entre **UPA** e **Santa Casa de Caridade**; o sistema calcula a continuação mais rápida. A velocidade exibida vem de
   um sensor simulado, que lê a velocidade instantânea calculada para a ambulância.
4. Acompanhe no mapa, nos semáforos e nos eventos. Use 2x/5x/10x para acelerar; **Pausar** e **Parada simulada**
   recalculam ETA e janelas na hora.

## Como funciona a onda verde (resumo)

A cada 0,1 s simulado, para cada cruzamento à frente (até 90 s de ETA): calcula o **ETA** a partir da posição, velocidade e
aceleração; programa o verde para abrir a 120 m do cruzamento, com margem para a ambulância ainda estar a pelo menos 100 m
quando a abertura é processada; e mantém a prioridade até a passagem, respeitando o limite de retenção máxima. O motor de fases só executa
uma troca se for segura (nunca viola amarelo, entrelinha ou verde mínimo). Se a troca segura não cabe no prazo, **não força o
verde** e registra *janela perdida*. Ao passar pelo cruzamento a prioridade dele termina; ao fim do atendimento tudo volta ao
ciclo normal. Com várias ambulâncias:
mesma via compartilha o verde; vias diferentes disputam por **nível de emergência → menor ETA → ordem de solicitação**.

## Como funciona a simulação

A ambulância tem cinemática (aceleração 2,5 m/s², frenagem 3 m/s², emergência 6 m/s²) e, a cada passo, lê a **luz real do
motor de fases** na via por onde chega: segue no verde, para na faixa de retenção no vermelho (e retoma quando abre), decide
parar ou atravessar no amarelo conforme a distância de frenagem. O movimento é interpolado sobre a geometria das ruas do
OpenStreetMap. Não há dados de trânsito em tempo real nem GPS: posição, velocidade, distância percorrida/restante e ETA são
calculados pelo simulador e enviados ao vivo.

## Como visualizar resultados

**Resultados e estatísticas** → *Experimento comparativo*: escolha rota, repetições e semente. Cada repetição sorteia a fase
inicial dos semáforos e roda a mesma rota SEM e COM onda verde **a partir do mesmo estado inicial** (comparação pareada).
Veja gráficos, tabela por repetição e exporte **PDF/CSV**. Os resultados nunca são pré-fabricados: vêm das simulações
executadas. Números de referência e definições das métricas: [`docs/ALGORITMOS.md`](docs/ALGORITMOS.md).

## Dados reais × fictícios

- Os dez cruzamentos do seed usam nomes de locais semaforizados documentados em Bagé, mas suas coordenadas são **aproximadas**
  a partir de referências públicas próximas. A interface identifica essa condição com `APROXIMADO`; base, hospitais e ocorrência
  continuam sendo pontos de demonstração `FICTÍCIO`.
- As rotas cadastradas continuam como referências para experimentos. No atendimento, o algoritmo Dijkstra pesquisa o menor tempo estimado no grafo de ruas OpenStreetMap, respeitando vias de mão única e limites de velocidade conhecidos. Uma rota pode evitar semáforos; só há espera simulada nos cruzamentos semaforizados que o caminho realmente atravessa.
- O mapa usa Leaflet/CARTO e os dados de rua vêm do OpenStreetMap via Overpass. O algoritmo de busca é próprio e executado no servidor; a rede viária é reutilizada por 24 horas no processo. Posições de origem e destino precisam ficar a até 50 m de uma rua mapeada.
- Não há dados de trânsito em tempo real, GPS ou detecção automática de bloqueios. A equipe pode recalcular a sugestão a partir da posição atual.
- A Prefeitura divulgou cruzamentos para implantação no Centro e a instalação concluída de três semáforos adicionais; as
  referências estão nos comunicados de [implantação no Centro](https://www.bage.rs.gov.br/noticias/municipio-comprara-seis-semaforos-de-ultima-geracao-para-area-central)
  e [instalação dos três pontos](https://www.jornalminuano.com.br/noticia/2025/03/09/instalacao-de-semaforos-em-tres-cruzamentos-da-cidade-e-concluida).
  Há ferramentas para conferir e ajustar as posições no mapa:
  1. *Rotas e semáforos → Locais*: crie origem/destino; **Escolher no mapa**, clique sobre o ponto real (use o zoom) e, depois de
     conferir, marque **Real — conferida no mapa**.
  2. *Cruzamentos*: crie cada cruzamento real da rota do mesmo modo, com os nomes das ruas e os tempos de fase.
  3. *Rotas*: monte a rota (ordem dos cruzamentos, via de chegada, **Sugerir distâncias pelo mapa**; ajuste se a rua for curva).
  Uma rota só é exibida como **real** se origem, destino e **todos** os cruzamentos forem reais; o movimento e os semáforos
  continuam simulados. Rotas de experimento salvas manualmente preservam suas distâncias cadastradas.
- O mapa precisa de conexão para carregar tiles CARTO. A primeira busca de ruas e novas regiões também precisam alcançar o serviço Overpass; o cálculo do caminho é local e não usa um serviço de roteamento.

## Testes

**Windows PowerShell (sem ativar o ambiente virtual):**

```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements-dev.txt
.\.venv\Scripts\python.exe -m playwright install chromium
.\.venv\Scripts\python.exe -m pytest tests -q
```

**Linux/macOS, depois de ativar `.venv`:**

```sh
python -m pip install -r requirements-dev.txt
python -m playwright install chromium
python -m pytest tests -q                 # 121 testes; -m "not browser" exclui os 3 de navegador
```

Resultado da execução auditada: ver [`AUDITORIA_FINAL_TCC.md`](AUDITORIA_FINAL_TCC.md) e [`docs/TESTES.md`](docs/TESTES.md).

## Estrutura

```
run.py  .env.example  requirements.txt  requirements-dev.txt  pytest.ini
ondaverde/   phase_engine.py  wave.py  vehicle.py  world.py  geo.py        núcleo (algoritmos e simulação)
             database.py  recorder.py  metrics.py  experiments.py  reports.py  seed.py   dados e resultados
             api.py  app.py  config.py                                       servidor, API, segurança
             static/  (login, central, painel da ambulância; vendor/ = Chart.js)
tests/       121 testes · docs/  ARQUITETURA · ALGORITMOS · TESTES · AUDITORIA
```

## Limitações

- Simulação: sem tráfego comum; o ETA assume via livre; sem GPS nem semáforos reais.
- Autenticação adequada a TCC/laboratório (sessão assinada, hash, limite de tentativas, CSP, proteção CSRF), **não** a exposição
  na internet. O servidor é o de desenvolvimento do Flask.
- Novos tempos de fase valem a partir do próximo ciclo; o deslocamento inicial do ciclo só vale ao reiniciar o servidor.
- Uma ambulância só **não consegue parar** no vermelho se estiver mais perto da faixa que a distância de frenagem (p. ex.
  acelerada ou pausada muito perto); isso é registrado como evento de **erro** (limite físico do veículo simulado).

## DEPLOY NO RENDER

### Ambiente local

O arquivo `.env.example` configura o ambiente local. Execute `python run.py`; o modo local cria credenciais de demonstração
somente quando o banco ainda não possui usuários. O banco local fica em `data/onda_verde.db`.

### Render gratuito

1. No GitHub, mantenha a branch implantável como `main` e envie o repositório atualizado.
2. No Render, escolha **New > Blueprint** e conecte o repositório. O arquivo `render.yaml` cria o Web Service.
3. Cadastre manualmente as variáveis secretas solicitadas pelo Blueprint:
   - `ONDA_VERDE_ADMIN_PASSWORD`: senha forte, com pelo menos 10 caracteres.
   - `ONDA_VERDE_SECRET`: uma chave hexadecimal aleatória.
4. Cadastre os comandos:
   - Build: `pip install -r requirements.txt`
   - Start: `gunicorn --workers 1 --threads 8 --bind 0.0.0.0:$PORT wsgi:app`
5. Defina o Health Check Path como `/health`.
6. Os logs ficam disponíveis na página **Logs** do serviço no Render.

A configuração começa sem Persistent Disk. Neste plano, o SQLite pode ser perdido em reinícios ou novos deploys; os dados
não têm garantia de persistência. Não use o diretório `/var/data` sem montar um disco nele.

### Render pago com Persistent Disk

1. Crie um Persistent Disk no Web Service e monte-o em `/var/data`.
2. Cadastre `ONDA_VERDE_DATA=/var/data`.
3. Garanta que a variável `ONDA_VERDE_SECRET` permaneça definida ou que o mesmo disco preserve `/var/data/secret.key`.
4. Use o mesmo nome de serviço e caminho em todos os deploys.
5. Faça backup periódico do arquivo `onda_verde.db` e de seus arquivos auxiliares WAL/SHM antes de operações críticas.

### Variáveis relevantes no Render

| Variável | Valor recomendado |
|---|---|
| `ONDA_VERDE_ENV` | `production` |
| `ONDA_VERDE_HOST` | `0.0.0.0` |
| `ONDA_VERDE_ADMIN_PASSWORD` | segredo cadastrado no painel |
| `ONDA_VERDE_SECRET` | segredo cadastrado no painel |
| `ONDA_VERDE_COOKIE_SECURE` | `1` |
| `ONDA_VERDE_DATA` | `/var/data` somente com Persistent Disk |

Para gerar `ONDA_VERDE_SECRET`, execute localmente:

```sh
python -c "import secrets; print(secrets.token_hex(32))"
```

Cadastre o resultado inteiro como variável `ONDA_VERDE_SECRET` no painel **Environment** do Render. Esses são 64 caracteres
hexadecimais, não são necessários a cada reinício e não devem ser publicados em código ou commits.

O diretório alternativo pode ser informado por `ONDA_VERDE_DB`, mas no deploy normal use `ONDA_VERDE_DATA` para manter
juntos o banco e a chave secreta.

### Verificação e atualização

Após o deploy, abra `/health`; a resposta esperada é `{"status":"ok"}` com HTTP 200. Teste login, central, painel da
ambulância e a rota SSE `/api/stream`. Para atualizar, envie commits para `main` e use **Manual Deploy > Deploy latest commit**
no Render ou aguarde o deploy automático, se estiver habilitado.

### Criar a primeira conta de ambulância após o deploy

O primeiro ambiente de produção começa sem ambulâncias cadastradas. Entre com o administrador configurado por
`ONDA_VERDE_ADMIN_PASSWORD`, acesse **Ambulâncias**, clique em **Nova ambulância** e cadastre identificador e PIN numérico.
Depois faça logout, abra a aba **Equipe da ambulância** e use o identificador cadastrado.

Exemplo de cadastro:

| Campo | Valor |
|---|---|
| Identificador | `AMB-01` |
| Nome | `Ambulância 01` |
| Tipo | `USA` |
| PIN | `1234` |

No ambiente local, `AMB-01 / 1111`, `AMB-02 / 2222` e `AMB-03 / 3333` são contas de demonstração. Essas contas não são
criadas em produção e não devem ser utilizadas fora do ambiente local.

Se o login da equipe retornar “Credenciais inválidas”:

- Confirme que `ONDA_VERDE_ENV=production` está ativo.
- Confirme que a ambulância foi criada pelo administrador após o deploy.
- Confirme que o banco contém o cadastro e que a ambulância está ativa.
- Digite o identificador em maiúsculas, sem espaços, por exemplo `AMB-01`.
- Digite apenas o PIN numérico cadastrado.
- Verifique se o serviço perdeu o banco: sem Persistent Disk, cadastros e alterações podem desaparecer em reinícios.
- Configure `ONDA_VERDE_COOKIE_SECURE=1` e acesse o Render por HTTPS.

Para operar uma ambulância:

1. Entre como administrador.
2. Na Central, use **Enviar chamado à ambulância**.
3. Selecione a ambulância cadastrada e o local.
4. Entre como equipe da ambulância e aceite o chamado no painel.

### Cuidados operacionais

O Blueprint usa 1 worker, pois a simulação deve existir em um único processo com estado compartilhado. O SQLite está
configurado com WAL e timeout de 30 segundos, mas continua limitado em escrita concorrente. SSE mantém uma assinatura
por cliente e envia estados periódicos e heartbeats; proxy e rede devem preservar a resposta em streaming. SQLite sem
disco persistente não garante dados entre reinícios, enquanto SSE e simulação exigem o Web Service ativo; o plano gratuito
pode hibernar o serviço e interromper tanto as conexões quanto o motor local.
