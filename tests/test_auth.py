from app.models.user import UserRole

def test_login_correcto(client, user):
    response = client.post(
        "/login",
        data={
            "username": user.username,
            "password": "TestPassword123",
        },
        follow_redirects=False,
    )

    assert response.status_code == 303
    assert response.headers["location"] == "/dashboard"
    assert "sefel_session" in response.cookies


def test_login_incorrecto(client, user):
    response = client.post(
        "/login",
        data={
            "username": user.username,
            "password": "ClaveIncorrecta",
        },
    )

    assert response.status_code == 401
    assert "Usuario o contraseña incorrectos" in response.text


def test_acceso_sin_sesion(client):
    response = client.get("/dashboard", follow_redirects=False)

    assert response.status_code == 303
    assert response.headers["location"].startswith("/login")


def test_raiz_sin_sesion_va_al_login(client):
    """El link que se comparte (/) lleva al login si no hay sesión."""
    response = client.get("/", follow_redirects=False)

    assert response.status_code == 303
    assert response.headers["location"].startswith("/login")


def test_raiz_con_sesion_va_al_dashboard(client, user):
    client.post(
        "/login",
        data={"username": user.username, "password": "TestPassword123"},
        follow_redirects=False,
    )

    response = client.get("/", follow_redirects=False)

    assert response.status_code == 303
    assert response.headers["location"] == "/dashboard"


def test_acceso_con_rol_incorrecto(client, user, session):
    user.role = UserRole.VIEWER
    session.add(user)
    session.commit()

    login = client.post(
        "/login",
        data={
            "username": user.username,
            "password": "TestPassword123",
        },
        follow_redirects=False,
    )
    assert login.status_code == 303

    response = client.get("/admin/users")

    assert response.status_code == 403

