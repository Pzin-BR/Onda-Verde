import os
import shutil
import subprocess
import sys

from ondaverde.app import create_app


def test_health_checks_database(tmp_path):
    app = create_app(str(tmp_path / "health.db"), start_runner=False, secret="test", env="local")
    try:
        response = app.test_client().get("/health")
        assert response.status_code == 200
        assert response.get_json() == {"status": "ok"}
    finally:
        app.extensions["ov"].stopping.set()
        app.extensions["ov"].db.close()


def test_wsgi_exposes_app():
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    data_dir = os.path.join(root, ".test-data")
    env = {**os.environ, "ONDA_VERDE_ENV": "local", "ONDA_VERDE_DATA": data_dir,
           "ONDA_VERDE_ADMIN_PASSWORD": "Test-Password-2026", "PYTHONPATH": root}
    try:
        result = subprocess.run(
            [sys.executable, "-c", "from wsgi import app; print(app.name)"],
            cwd=root,
            env=env,
            capture_output=True,
            text=True,
            timeout=30,
        )
    finally:
        if os.path.isdir(data_dir):
            shutil.rmtree(data_dir)
    assert result.returncode == 0
    assert "ondaverde.app" in result.stdout
