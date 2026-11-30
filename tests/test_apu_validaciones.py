"""Validación de los formularios de APU (crear y editar)."""
import pytest
from pydantic import ValidationError
from sqlmodel import Session, create_engine

from app.core.routers.apu import _codigoExistente, _mensajeError
from app.models.apu import APU, APUEdicionValidacion, APUValidacion


@pytest.fixture
def session():
    engine = create_engine("sqlite://")
    APU.__table__.create(engine)
    with Session(engine) as db:
        yield db
    engine.dispose()


def datos_validos(**cambios):
    datos = {"code": "APU-001", "name": "Excavación", "unit": "m3", "category": "", "description": ""}
    datos.update(cambios)
    return datos


def error(modelo, datos) -> str:
    with pytest.raises(ValidationError) as exc:
        modelo.model_validate(datos)
    return _mensajeError(exc.value)


def test_codigo_es_opcional_al_crear():
    assert APUValidacion.model_validate(datos_validos(code=" ")).code is None


def test_nombre_obligatorio():
    assert error(APUValidacion, datos_validos(name=" ")) == "El nombre es obligatorio y no puede estar vacío."


def test_unidad_obligatoria():
    assert error(APUValidacion, datos_validos(unit=" ")) == "La unidad es obligatoria y no puede estar vacío."


@pytest.mark.parametrize(
    ("campo", "valor", "mensaje"),
    [
        ("code", "A" * 51, "El código no puede superar los 50 caracteres."),
        ("name", "A" * 151, "El nombre no puede superar los 150 caracteres."),
        ("unit", "A" * 31, "La unidad no puede superar los 30 caracteres."),
        ("category", "A" * 101, "La categoría no puede superar los 100 caracteres."),
    ],
)
def test_longitud_maxima(campo, valor, mensaje):
    assert error(APUValidacion, datos_validos(**{campo: valor})) == mensaje


def test_elimina_espacios_y_pasa_codigo_a_mayusculas():
    datos = APUValidacion.model_validate(datos_validos(code=" apu-001 ", name=" Excavación ", unit=" m3 "))
    assert (datos.code, datos.name, datos.unit) == ("APU-001", "Excavación", "m3")


def test_edicion_no_acepta_codigo_ni_nombre():
    datos = APUEdicionValidacion.model_validate({"unit": "m2", "code": "X", "name": "Y"})
    assert not hasattr(datos, "code") and not hasattr(datos, "name")


def test_codigo_duplicado_sin_distinguir_mayusculas(session):
    session.add(APU(code="APU-001", name="Excavación", unit="m3"))
    session.commit()
    assert _codigoExistente(session, "apu-001") is True
    assert _codigoExistente(session, "APU-002") is False
