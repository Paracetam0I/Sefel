"""Configuración de la versión web (scripts/servidor.py y variables de entorno)."""
from app.core import config, paths
from app.core.inicializacion import ADMIN_INICIAL
from scripts import servidor


def test_activado_lee_si_y_no(monkeypatch):
    monkeypatch.setenv("SEFEL_X", "1")
    assert config._activado("SEFEL_X", False) is True
    monkeypatch.setenv("SEFEL_X", "0")
    assert config._activado("SEFEL_X", True) is False
    monkeypatch.setenv("SEFEL_X", "")
    assert config._activado("SEFEL_X", True) is True
    monkeypatch.delenv("SEFEL_X")
    assert config._activado("SEFEL_X", False) is False


def test_carpeta_de_datos_configurable(monkeypatch, tmp_path):
    monkeypatch.setenv("SEFEL_DATA_DIR", str(tmp_path))

    ruta = paths.userDataPath("data/sefel.db")

    assert ruta == tmp_path / "data" / "sefel.db"
    assert ruta.parent.is_dir()


def test_admin_inicial_exige_clave_del_entorno(monkeypatch):
    monkeypatch.delenv("SEFEL_ADMIN_PASSWORD", raising=False)
    assert servidor.adminInicial() is None

    monkeypatch.setenv("SEFEL_ADMIN_PASSWORD", "corta")
    assert servidor.adminInicial() is None


def test_admin_inicial_usa_clave_y_usuario_del_entorno(monkeypatch):
    monkeypatch.setenv("SEFEL_ADMIN_PASSWORD", "UnaClaveLarga2026")
    monkeypatch.setenv("SEFEL_ADMIN_USUARIO", "jefe")

    admin = servidor.adminInicial()

    assert admin.username == "jefe"
    assert admin.password == "UnaClaveLarga2026"
    assert admin.password != ADMIN_INICIAL.password
    assert admin.role == ADMIN_INICIAL.role


def test_servidor_no_arranca_sin_secret_key(monkeypatch):
    monkeypatch.delenv("SECRET_KEY", raising=False)

    assert servidor.main() == 1
