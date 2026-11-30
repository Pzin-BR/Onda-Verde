#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Inicia o servidor Onda Verde:  python run.py   ->  http://127.0.0.1:5000

Configuração por variáveis de ambiente / arquivo .env (veja .env.example)."""
import sys

from ondaverde import config as C
from ondaverde.app import create_app

LOOPBACK = ("127.0.0.1", "localhost", "::1")

if __name__ == "__main__":
    if C.DEMO_MODE and C.HOST not in LOOPBACK and not C.ALLOW_DEMO_REMOTE:
        sys.exit("RECUSADO: o modo de demonstração (credenciais padrão) só pode escutar em 127.0.0.1.\n"
                 "Para expor na rede, use ONDA_VERDE_ENV=production com ONDA_VERDE_ADMIN_PASSWORD definida "
                 "(ou ONDA_VERDE_ALLOW_DEMO_REMOTE=1, por sua conta e risco).")
    try:
        app = create_app()
    except RuntimeError as e:
        sys.exit(f"ERRO DE CONFIGURAÇÃO: {e}")
    modo = "DEMONSTRAÇÃO LOCAL" if C.DEMO_MODE else "PRODUÇÃO"
    print(f"\n  Onda Verde [{modo}] em http://{C.HOST}:{C.PORT}")
    if C.DEMO_MODE:
        print("  Credenciais de demonstração: veja o README (valem só neste ambiente local; troque a senha do admin).")
    print()
    app.run(host=C.HOST, port=C.PORT, threaded=True, use_reloader=False)
