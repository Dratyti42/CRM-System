"""Изолированные тесты REST API и веб-интерфейса Jinja2 через TestClient."""

from unittest.mock import MagicMock

from fastapi.testclient import TestClient


def test_healthcheck_endpoints_use_session_without_real_db(
    client: TestClient,
    mock_db_session: MagicMock,
) -> None:
    """Проверить /health и /api/v1/health с подмененной сессией БД."""
    root_resp = client.get("/health")
    api_resp = client.get("/api/v1/health")

    assert root_resp.status_code == 200
    assert api_resp.status_code == 200
    assert api_resp.json() == {
        "status": "ok",
        "database": "connected",
        "classifier_strategy": "keyword",
    }
    assert mock_db_session.execute.call_count == 2


def test_api_empty_ticket_list(client: TestClient) -> None:
    """Проверить пустой список заявок в REST API."""
    resp = client.get("/api/v1/tickets")
    assert resp.status_code == 200
    assert resp.json() == {"items": [], "total": 0}


def test_api_full_ticket_lifecycle_and_audit(client: TestClient) -> None:
    """Проверить полный цикл заявки через REST API: создание, работа, приоритет, аудит."""
    create_resp = client.post(
        "/api/v1/tickets",
        json={
            "title": "Обычный запрос",
            "description": "Проверьте настройки",
            "client_name": "Мария",
            "client_email": "maria@test.ru",
        },
    )
    assert create_resp.status_code == 201
    created = create_resp.json()
    assert created["id"] == 1
    assert created["priority"] == "Средний"
    assert created["needs_review"] is True

    take_resp = client.patch(
        "/api/v1/tickets/1/take",
        json={"operator_name": "Олег"},
    )
    assert take_resp.status_code == 200
    assert take_resp.json()["status"] == "В работе"

    override_resp = client.patch(
        "/api/v1/tickets/1/priority",
        json={
            "priority": "Высокий",
            "operator_name": "Олег",
            "reason": "Срочный клиент",
        },
    )
    assert override_resp.status_code == 200
    assert override_resp.json()["priority"] == "Высокий"
    assert override_resp.json()["needs_review"] is False

    status_resp = client.patch(
        "/api/v1/tickets/1/status",
        json={"status": "Решена"},
    )
    assert status_resp.status_code == 200
    assert status_resp.json()["status"] == "Решена"

    detail_resp = client.get("/api/v1/tickets/1")
    assert detail_resp.status_code == 200
    assert len(detail_resp.json()["audit_logs"]) == 1

    logs_resp = client.get("/api/v1/tickets/1/audit-logs")
    assert logs_resp.status_code == 200
    assert logs_resp.json()[0]["reason"] == "Срочный клиент"


def test_api_error_status_codes(client: TestClient) -> None:
    """Проверить маппинг доменных ошибок и ошибок валидации на HTTP-коды 400, 404, 422."""
    not_found = client.get("/api/v1/tickets/404")
    assert not_found.status_code == 404

    bad_pydantic = client.post(
        "/api/v1/tickets",
        json={
            "title": "Тема",
            "description": "Текст",
            "client_name": "Иван",
            "client_email": "bad-email",
        },
    )
    assert bad_pydantic.status_code == 422

    whitespace_domain_err = client.post(
        "/api/v1/tickets",
        json={
            "title": "   ",
            "description": "Текст",
            "client_name": "Иван",
            "client_email": "ivan@test.ru",
        },
    )
    assert whitespace_domain_err.status_code == 422

    created = client.post(
        "/api/v1/tickets",
        json={
            "title": "Ошибка",
            "description": "Сбой",
            "client_name": "Иван",
            "client_email": "ivan@test.ru",
        },
    ).json()

    invalid_transition = client.patch(
        f"/api/v1/tickets/{created['id']}/status",
        json={"status": "Закрыта"},
    )
    assert invalid_transition.status_code == 400


def test_web_ui_create_and_manage_ticket(client: TestClient) -> None:
    """Проверить маршруты веб-интерфейса Jinja2 и паттерн PRG (303 See Other)."""
    create_resp = client.post(
        "/web/tickets",
        data={
            "client_name": "Анна",
            "client_email": "anna@test.ru",
            "title": "Авария базы",
            "description": "Система упала",
        },
        follow_redirects=False,
    )
    assert create_resp.status_code == 303
    assert create_resp.headers["location"].startswith("/?message=")

    dashboard_resp = client.get("/")
    assert dashboard_resp.status_code == 200
    assert "Авария базы" in dashboard_resp.text
    assert "Срочные оповещения оператора" in dashboard_resp.text

    detail_resp = client.get("/tickets/1")
    assert detail_resp.status_code == 200
    assert "Система упала" in detail_resp.text

    missing_detail = client.get("/tickets/999", follow_redirects=False)
    assert missing_detail.status_code == 303
    assert "error=" in missing_detail.headers["location"]