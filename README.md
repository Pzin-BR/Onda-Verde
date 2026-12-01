# Onda Verde — gerenciamento inteligente de semáforos com prioridade para ambulâncias

**Simulação computacional 100 % software.** Não há Arduino, ESP32, RFID, sensores, GPS ou qualquer hardware: o sistema
simula uma ambulância percorrendo uma rota enquanto um algoritmo de **onda verde adaptativa** coordena os semáforos dos
cruzamentos, sempre respeitando as regras de segurança do ciclo semafórico. A ambulância simulada **obedece aos semáforos
do backend**; por isso comparar **SEM × COM onda verde** tem significado: a diferença de tempo vem de quantas vezes ela
precisou parar.

> Tudo o que se move ou muda aqui é simulado. A rede de 9 cruzamentos, as rotas e as 3 ambulâncias iniciais são **dados de
> demonstração** (selo `DEMO`). Os cruzamentos seed usam coordenadas aproximadas de locais semaforizados documentados;
> não representam levantamento municipal. Veja [Dados reais × fictícios](#dados-reais--fictícios).

## Funcionalidades

- **Controle de semáforos** por cruzamento (via principal × transversal) com verde, amarelo, entrelinha (todos vermelhos),
  verde mínimo, retenção máxima e coordenação entre os cruzamentos de uma mesma rota.
- **Onda verde adaptativa:** ETA recalculado a cada passo, janelas de passagem, política para ambulâncias simultâneas,
  registro de janelas perdidas, encerramento da prioridade a cada passagem.
- **Central de monitoramento:** indicadores, Google Maps, semáforos ao vivo,
  atendimentos em andamento e **todos os acontecimentos em tempo real** com filtros.
- **Painel da ambulância** (interface separada): rota, posição, velocidade, ETA, próximos cruzamentos e situação da onda verde.
- **Cadastros:** ambulâncias (identificador digital + PIN), cruzamentos e tempos de fase, locais, rotas.
- **Histórico, resultados e relatórios:** experimentos pareados SEM × COM, gráficos, PDF e CSV.
- **Acesso por perfil:** operador/administrador × equipe da ambulância.

## Tecnologias

Python 3.10+ · Flask · SQLite · Server-Sent Events (tempo real) · HTML/CSS/JavaScript puro · Google Maps Platform ·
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

```bash
python -m venv .venv && source .venv/bin/activate        # Windows: .venv\Scripts\activate
pip install -r requirements.txt                          # execução (Flask, ReportLab, Matplotlib)
```

## Configuração

Copie `.env.example` para `.env`. O Google Maps é o provedor padrão; configure as duas chaves abaixo antes de abrir a central.
Principais variáveis:

| Variável | Padrão | Função |
|---|---|---|
| `ONDA_VERDE_ENV` | `local` | `local` = demonstração neste computador; `production` = **sem credenciais padrão** |
| `ONDA_VERDE_ADMIN_PASSWORD` | — | senha do administrador na 1ª execução (**obrigatória** em `production`, mín. 10 caracteres) |
| `ONDA_VERDE_HOST` / `PORT` | `127.0.0.1` / `5000` | o modo local **recusa** iniciar fora de 127.0.0.1 |
| `ONDA_VERDE_DATA` | `data` | pasta do banco SQLite (persistente) |
| `ONDA_VERDE_SECRET` | gerada em `data/secret.key` | chave de assinatura das sessões |
| `ONDA_VERDE_COOKIE_SECURE` | `0` | `1` se servir por HTTPS |
| `ONDA_VERDE_RETENTION_DAYS` | `0` | `0` = **nunca apagar** registros; `N` apaga só o ciclo ocioso mais antigo que N dias |
| `GOOGLE_MAPS_ROUTES_API_KEY` | — | chave privada no servidor; habilite Routes API e faturamento no Google Cloud |
| `GOOGLE_MAPS_JS_API_KEY` | — | chave da página; restrinja por HTTP referrer e à Maps JavaScript API |
| `ONDA_VERDE_ROUTING_PROVIDER` | `google` | `google` usa `TRAFFIC_AWARE_OPTIMAL`; `osrm` é alternativa sem dados de tráfego Google |

Configure as duas chaves no arquivo `.env` (copiado de `.env.example`). Restrinja a chave Routes API à Routes API e a chave
do navegador à Maps JavaScript API e aos domínios que servirão a aplicação. A API Google requer um projeto com faturamento
habilitado; consulte os limites e preços do Google Maps Platform antes de uso contínuo.

## Execução

```bash
python run.py        # http://127.0.0.1:5000
```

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

## Como iniciar uma ocorrência

1. Entre como `admin` → **Central de monitoramento** → cartão **Enviar chamado à ambulância**.
2. Selecione a ambulância e o local cadastrado ou informe endereço e marque o ponto no Google Maps. A base é definida pelo
   cadastro do tipo `BASE`; o Google Routes calcula a rota com `TRAFFIC_AWARE_OPTIMAL`. Os semáforos não são paradas obrigatórias.
3. Defina emergência (crítica/alta/média) e cenário (COM/SEM onda verde) → **Enviar chamado**. A equipe aceita o chamado no
   painel da ambulância; então o percurso é calculado e iniciado. A ambulância sai da base e segue ao chamado. Quando chegar,
   escolha entre **UPA** e **Santa Casa de Caridade**; o sistema calcula a continuação mais rápida. A velocidade exibida vem de
   um sensor simulado, que lê a velocidade instantânea calculada para a ambulância.
4. Acompanhe no mapa, nos semáforos e nos eventos. Use 2x/5x/10x para acelerar; **Pausar** e **Parada simulada**
   recalculam ETA e janelas na hora.

## Como funciona a onda verde (resumo)

A cada 0,1 s simulado, para cada cruzamento à frente (até 90 s de ETA): calcula o **ETA** a partir da posição, velocidade e
aceleração; pede que o verde esteja aberto quando a ambulância alcançar metade da distância restante, para o tráfego à frente
ter tempo de escoar; e mantém a prioridade até a passagem, respeitando o limite de retenção máxima. O motor de fases só executa
uma troca se for segura (nunca viola amarelo, entrelinha ou verde mínimo). Se a troca segura não cabe no prazo, **não força o
verde** e registra *janela perdida*. Ao passar pelo cruzamento a prioridade dele termina; ao fim do atendimento tudo volta ao
ciclo normal. Com várias ambulâncias:
mesma via compartilha o verde; vias diferentes disputam por **nível de emergência → menor ETA → ordem de solicitação**.

## Como funciona a simulação

A ambulância tem cinemática (aceleração 2,5 m/s², frenagem 3 m/s², emergência 6 m/s²) e, a cada passo, lê a **luz real do
motor de fases** na via por onde chega: segue no verde, para na faixa de retenção no vermelho (e retoma quando abre), decide
parar ou atravessar no amarelo conforme a distância de frenagem. O movimento é interpolado sobre a geometria viária retornada
pelo Google Routes, passando pelos semáforos que ficam junto ao caminho calculado. Eles podem coordenar a onda verde, mas não desviam a
ambulância. Não há GPS: posição, velocidade, distância percorrida/restante e ETA são calculados pelo simulador e enviados ao vivo.

## Como visualizar resultados

**Resultados e estatísticas** → *Experimento comparativo*: escolha rota, repetições e semente. Cada repetição sorteia a fase
inicial dos semáforos e roda a mesma rota SEM e COM onda verde **a partir do mesmo estado inicial** (comparação pareada).
Veja gráficos, tabela por repetição e exporte **PDF/CSV**. Os resultados nunca são pré-fabricados: vêm das simulações
executadas. Números de referência e definições das métricas: [`docs/ALGORITMOS.md`](docs/ALGORITMOS.md).

## Dados reais × fictícios

- Os nove cruzamentos do seed usam nomes de locais semaforizados documentados em Bagé, mas suas coordenadas são **aproximadas**
  a partir de referências públicas próximas. A interface identifica essa condição com `APROXIMADO`; base, hospitais e ocorrência
  continuam sendo pontos de demonstração `FICTÍCIO`.
- As rotas cadastradas não determinam o caminho do atendimento. Para cada trecho, o Google Routes API calcula o caminho com
  `TRAFFIC_AWARE_OPTIMAL`, que usa trânsito atual quando disponível; semáforos não são paradas obrigatórias. A onda verde considera apenas os semáforos
  encontrados junto à geometria escolhida. A equipe pode recalcular a sugestão a partir da posição atual.
- O trânsito do Google influencia a rota e a duração prevista quando há dados disponíveis. O simulador não modela
  congestionamentos na velocidade do veículo; aceleração, deslocamento e semáforos continuam simulados. Incidentes e bloqueios
  específicos ainda podem exigir atualização manual da equipe.
- O serviço recebe as coordenadas de origem e destino. O modo Google exige `GOOGLE_MAPS_ROUTES_API_KEY` e conexão. Como
  alternativa, `ONDA_VERDE_ROUTING_PROVIDER=osrm` usa a URL configurada em `ONDA_VERDE_ROUTING_URL`, sem dados de trânsito
  Google. Se o roteador configurado estiver indisponível, uma nova rota é recusada em vez de desenhar atalhos em linha reta.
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
- O mapa e o roteador Google precisam de conexão. Para iniciar um atendimento, o servidor também precisa alcançar o serviço
  de rotas configurado.

## Testes

```bash
pip install -r requirements-dev.txt      # + pytest e playwright
playwright install chromium              # só para os 3 testes de navegador
python -m pytest tests -q                # 117 testes (ou: -m "not browser" para 114, sem navegador)
```

Resultado da execução final: ver [`docs/AUDITORIA.md`](docs/AUDITORIA.md) e [`docs/TESTES.md`](docs/TESTES.md).

## Estrutura

```
run.py  .env.example  requirements.txt  requirements-dev.txt  pytest.ini
ondaverde/   phase_engine.py  wave.py  vehicle.py  world.py  geo.py        núcleo (algoritmos e simulação)
             database.py  recorder.py  metrics.py  experiments.py  reports.py  seed.py   dados e resultados
             api.py  app.py  config.py                                       servidor, API, segurança
             static/  (login, central, painel da ambulância; vendor/ = Chart.js)
tests/       117 testes · docs/  ARQUITETURA · ALGORITMOS · TESTES · AUDITORIA
```

## Limitações

- Simulação: sem tráfego comum; o ETA assume via livre; sem GPS nem semáforos reais.
- Autenticação adequada a TCC/laboratório (sessão assinada, hash, limite de tentativas, CSP, proteção CSRF), **não** a exposição
  na internet. O servidor é o de desenvolvimento do Flask.
- Novos tempos de fase valem a partir do próximo ciclo; o deslocamento inicial do ciclo só vale ao reiniciar o servidor.
- Uma ambulância só **não consegue parar** no vermelho se estiver mais perto da faixa que a distância de frenagem (p. ex.
  acelerada ou pausada muito perto); isso é registrado como evento de **erro** (limite físico do veículo simulado).
