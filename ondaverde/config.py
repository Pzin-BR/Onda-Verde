# -*- coding: utf-8 -*-
"""Configuração central. Tudo pode ser sobrescrito por variáveis de ambiente (ou arquivo .env)."""
import os

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
ROOT_DIR = os.path.dirname(BASE_DIR)


def _load_dotenv():
    for cand in (os.path.join(ROOT_DIR, ".env"), os.path.join(os.getcwd(), ".env")):
        if os.path.isfile(cand):
            with open(cand, encoding="utf-8") as fh:
                for line in fh:
                    line = line.strip()
                    if line and not line.startswith("#") and "=" in line:
                        k, _, v = line.partition("=")
                        os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))


_load_dotenv()


def _f(name, default):
    try:
        return float(os.environ.get(name, default))
    except ValueError:
        return float(default)


def _abs(p):
    return p if os.path.isabs(p) else os.path.join(ROOT_DIR, p)


HOST = os.environ.get("ONDA_VERDE_HOST", "127.0.0.1")
PORT = int(_f("ONDA_VERDE_PORT", 5000))
DATA_DIR = _abs(os.environ.get("ONDA_VERDE_DATA", "data"))
DB_PATH = _abs(os.environ.get("ONDA_VERDE_DB", os.path.join(DATA_DIR, "onda_verde.db")))
SECRET_FILE = os.path.join(DATA_DIR, "secret.key")

# ---- ambiente e credenciais ---------------------------------------------
# ONDA_VERDE_ENV=local (padrão): ambiente de DEMONSTRAÇÃO. Se nenhuma senha for definida, o administrador de
#   demonstração (admin / admin123) e as 3 ambulâncias de demonstração são criados — SOMENTE para uso local.
# ONDA_VERDE_ENV=production: nenhuma credencial padrão existe. A 1ª execução exige ONDA_VERDE_ADMIN_PASSWORD
#   (mín. 10 caracteres) e não cria ambulâncias de demonstração.
ENV = os.environ.get("ONDA_VERDE_ENV", "local").strip().lower()
DEMO_MODE = ENV != "production"
ADMIN_USER = os.environ.get("ONDA_VERDE_ADMIN_USER", "admin")
ADMIN_PASSWORD = os.environ.get("ONDA_VERDE_ADMIN_PASSWORD") or None
DEMO_ADMIN_PASSWORD = "admin123"                 # usado só em modo local, e só se ADMIN_PASSWORD não for definida
MIN_PASSWORD_LEN = 10
COOKIE_SECURE = os.environ.get("ONDA_VERDE_COOKIE_SECURE", "0").lower() in ("1", "true", "yes")
SESSION_HOURS = _f("ONDA_VERDE_SESSION_HOURS", 8)
ALLOW_DEMO_REMOTE = os.environ.get("ONDA_VERDE_ALLOW_DEMO_REMOTE", "0").lower() in ("1", "true", "yes")

# ---- roteamento viário --------------------------------------------------
# Google Maps Routes usa o perfil de tráfego equivalente ao Google Maps.
ROUTING_PROVIDER = os.environ.get("ONDA_VERDE_ROUTING_PROVIDER", "google").strip().lower()
GOOGLE_MAPS_ROUTES_API_KEY = os.environ.get("GOOGLE_MAPS_ROUTES_API_KEY", "").strip()
GOOGLE_MAPS_JS_API_KEY = os.environ.get("GOOGLE_MAPS_JS_API_KEY", "").strip()
# OSRM continua disponível como roteador alternativo configurável.
ROUTING_BASE_URL = os.environ.get("ONDA_VERDE_ROUTING_URL", "https://router.project-osrm.org").rstrip("/")
ROUTING_TIMEOUT_S = _f("ONDA_VERDE_ROUTING_TIMEOUT_S", 15.0)

# ---- simulação -----------------------------------------------------------
STEP_S = 0.1                 # passo da simulação (s de tempo simulado)
TICK_REAL_S = 0.1            # período do laço em tempo real (s)
DEFAULT_SIM_FACTOR = 1.0     # 1x = tempo real
ALLOWED_SIM_FACTORS = (0.5, 1.0, 2.0, 5.0, 10.0)
STREAM_PERIOD_S = 0.25       # frequência de envio do estado por SSE

# ---- veículo -------------------------------------------------------------
DEFAULT_CRUISE_KMH = 60.0
MAX_CRUISE_KMH = 90.0
MIN_CRUISE_KMH = 10.0
ACCEL_MPS2 = 2.5             # aceleração de uma ambulância
COMFORT_DECEL_MPS2 = 3.0     # frenagem usada para parar no semáforo
MAX_DECEL_MPS2 = 6.0         # frenagem de emergência
STOP_LINE_M = 8.0            # distância da faixa de retenção ao centro do cruzamento
STOPPED_MPS = 0.3            # abaixo disto o veículo é considerado parado

# ---- onda verde ----------------------------------------------------------
WAVE_HORIZON_S = 90.0        # só coordena cruzamentos cujo ETA seja menor que isto
WAVE_PREPARE_FRACTION = 0.5  # abre o verde até a ambulância alcançar metade da distância restante
MIN_SPEED_MPS = 1.0          # piso de velocidade no cálculo do ETA
TOL_AFTER_BASE_S = 3.0       # e mantido X s depois
TOL_GROWTH = 0.08            # incerteza do ETA cresce com a distância
ETA_HORIZON_S = 10.0         # antecedência usada na avaliação do erro do ETA
ETA_LOG_PERIOD_S = 2.0
ETA_EVENT_MIN_DELTA_S = 3.0  # só gera evento ETA_RECALCULADO se o ETA mudar mais que isto
POSITION_EVENT_PERIOD_S = 10.0  # evento POSICAO_ATUALIZADA a cada X s simulados por ambulância

# ---- retenção de dados ---------------------------------------------------
IDLE_RETENTION_DAYS = int(_f("ONDA_VERDE_RETENTION_DAYS", 0))   # 0 = NUNCA apagar (padrão). >0 apaga só o ciclo ocioso mais antigo

EMERGENCY_LEVELS = {"CRITICA": 3, "ALTA": 2, "MEDIA": 1}
