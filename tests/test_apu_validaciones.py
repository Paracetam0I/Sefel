"""Validación de los formularios de APU (crear y editar)."""
import pytest
from pydantic import ValidationError
from sqlalchemy.exc import IntegrityError
from sqlmodel import Session, create_engine

from app.core.routers.apu import _mensajeError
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


def test_crear_ignora_el_codigo_escrito_a_mano():
    # El código lo asigna siempre el sistema (APU-0001...): el formulario no lo trae
    datos = APUValidacion.model_validate(datos_validos(code="MANUAL-1"))
    assert not hasattr(datos, "code")
    assert "code" not in datos.model_dump()


def test_nombre_obligatorio():
    assert error(APUValidacion, datos_validos(name=" ")) == "El nombre es obligatorio y no puede estar vacío."


def test_unidad_obligatoria():
    assert error(APUValidacion, datos_validos(unit=" ")) == "La unidad es obligatoria y no puede estar vacío."


@pytest.mark.parametrize(
    ("campo", "valor", "mensaje"),
    [
        ("name", "A" * 151, "El nombre no puede superar los 150 caracteres."),
        ("unit", "A" * 31, "La unidad no puede superar los 30 caracteres."),
        ("category", "A" * 101, "La categoría no puede superar los 100 caracteres."),
    ],
)
def test_longitud_maxima(campo, valor, mensaje):
    assert error(APUValidacion, datos_validos(**{campo: valor})) == mensaje


def test_elimina_espacios():
    datos = APUValidacion.model_validate(datos_validos(name=" Excavación ", unit=" m3 "))
    assert (datos.name, datos.unit) == ("Excavación", "m3")


def test_edicion_no_acepta_codigo_ni_nombre():
    datos = APUEdicionValidacion.model_validate({"unit": "m2", "code": "X", "name": "Y"})
    assert not hasattr(datos, "code") and not hasattr(datos, "name")


def test_codigo_duplicado_sin_distinguir_mayusculas(session):
    # El índice único sigue protegiendo los códigos (también los automáticos)
    session.add(APU(code="APU-0001", name="Excavación", unit="m3"))
    session.commit()
    session.add(APU(code="apu-0001", name="Otra", unit="m3"))
    with pytest.raises(IntegrityError):
        session.commit()
