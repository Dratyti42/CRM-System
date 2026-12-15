"""Модульные тесты сервисного слоя CRM и контракта Unit of Work."""

from unittest.mock import MagicMock

import pytest
from sqlalchemy.orm import Session, sessionmaker

from crm_system_informatika.database.uow import SQLAlchemyUnitOfWork
from crm_system_informatika.exceptions import (
    DomainValidationError,
    InvalidStatusTransitionError,
    TicketNotFoundError,
)
from crm_system_informatika.models import Priority, Status
from crm_system_informatika.service import CRMService


def test_get_tickets_for_operator_empty_collection(crm_service: CRMService) -> None:
    """Проверить граничный случай: пустая очередь заявок."""
    assert crm_service.get_tickets_for_operator() == []


def test_create_ticket_normalizes_fields_and_runs_classifier(
    crm_service: CRMService,
) -> None:
    """Проверить создание заявки с нормализацией пробелов и регистра email."""
    ticket = crm_service.create_ticket(
        title="  Авария на узле  ",
        description="  База лежит  ",
        client_name="  Иван Петров  ",
        client_email="  IVAN@Example.COM ",
    )

    assert ticket.id == 1
    assert ticket.title == "Авария на узле"
    assert ticket.description == "База лежит"
    assert ticket.client_name == "Иван Петров"
    assert ticket.client_email == "ivan@example.com"
    assert ticket.priority == Priority.CRITICAL
    assert ticket.status == Status.NEW


@pytest.mark.parametrize(
    ("title", "description", "client_name", "client_email"),
    [
        ("", "Описание", "Иван", "ivan@example.com"),
        ("   ", "Описание", "Иван", "ivan@example.com"),
        ("Тема", "", "Иван", "ivan@example.com"),
        ("Тема", "   ", "Иван", "ivan@example.com"),
        ("Тема", "Описание", "", "ivan@example.com"),
        ("Тема", "Описание", "   ", "ivan@example.com"),
        ("Тема", "Описание", "Иван", "not-an-email"),
        ("Тема", "Описание", "Иван", "ivan@localhost"),
    ],
)
def test_create_ticket_validation_errors(
    crm_service: CRMService,
    title: str,
    description: str,
    client_name: str,
    client_email: str,
) -> None:
    """Проверить выброс DomainValidationError при невалидных входных данных."""
    with pytest.raises(DomainValidationError):
        crm_service.create_ticket(title, description, client_name, client_email)


def test_get_tickets_sorted_by_priority_and_filtered(
    crm_service: CRMService,
) -> None:
    """Проверить сортировку очереди от критичных к низким и фильтрацию."""
    crm_service.create_ticket("Вопрос", "Подскажите", "Клиент 1", "c1@test.ru")
    crm_service.create_ticket("Нейтрально", "Текст", "Клиент 2", "c2@test.ru")
    crm_service.create_ticket("Авария", "Упал сервер", "Клиент 3", "c3@test.ru")
    crm_service.create_ticket("Ошибка", "Сбой оплаты", "Клиент 4", "c4@test.ru")

    ordered = crm_service.get_tickets_for_operator()
    assert [t.priority for t in ordered] == [
        Priority.CRITICAL,
        Priority.HIGH,
        Priority.MEDIUM,
        Priority.LOW,
    ]

    only_high = crm_service.get_tickets_for_operator(priority=Priority.HIGH)
    assert len(only_high) == 1
    assert only_high[0].priority == Priority.HIGH

    no_closed = crm_service.get_tickets_for_operator(status=Status.CLOSED)
    assert no_closed == []


def test_ticket_not_found_raises_exception(crm_service: CRMService) -> None:
    """Проверить выброс TicketNotFoundError во всех методах для несуществующего ID."""
    with pytest.raises(TicketNotFoundError):
        crm_service.get_ticket_by_id(999)

    with pytest.raises(TicketNotFoundError):
        crm_service.get_ticket_audit_logs(999)

    with pytest.raises(TicketNotFoundError):
        crm_service.take_ticket_to_work(999, "Оператор")

    with pytest.raises(TicketNotFoundError):
        crm_service.override_priority(999, Priority.HIGH)

    with pytest.raises(TicketNotFoundError):
        crm_service.change_status(999, Status.IN_PROGRESS)


def test_take_ticket_to_work_validation_and_transition(
    crm_service: CRMService,
) -> None:
    """Проверить взятие заявки в работу и защиту от пустого имени оператора."""
    ticket = crm_service.create_ticket("Ошибка", "Сбой", "Иван", "ivan@test.ru")

    with pytest.raises(DomainValidationError):
        crm_service.take_ticket_to_work(ticket.id, "   ")

    updated = crm_service.take_ticket_to_work(ticket.id, "  Алексей  ")
    assert updated.status == Status.IN_PROGRESS
    assert updated.operator_name == "Алексей"

    with pytest.raises(InvalidStatusTransitionError):
        crm_service.take_ticket_to_work(ticket.id, "Другой")


def test_valid_and_invalid_status_lifecycle(crm_service: CRMService) -> None:
    """Проверить граф допустимых и запрещенных переходов жизненного цикла."""
    ticket = crm_service.create_ticket("Вопрос", "Консультация", "Иван", "i@test.ru")

    with pytest.raises(InvalidStatusTransitionError):
        crm_service.change_status(ticket.id, Status.CLOSED)

    crm_service.take_ticket_to_work(ticket.id, "Оператор")
    crm_service.change_status(ticket.id, Status.WAITING_CLIENT)
    crm_service.change_status(ticket.id, Status.RESOLVED)
    closed = crm_service.change_status(ticket.id, Status.CLOSED)
    assert closed.status == Status.CLOSED

    assert crm_service.get_allowed_transitions(Status.CLOSED) == []
    with pytest.raises(InvalidStatusTransitionError):
        crm_service.change_status(ticket.id, Status.IN_PROGRESS)


def test_override_priority_writes_audit_log_only_on_change(
    crm_service: CRMService,
) -> None:
    """Проверить создание записи аудита только при фактической смене приоритета."""
    ticket = crm_service.create_ticket("Вопрос", "Консультация", "Иван", "i@test.ru")

    same = crm_service.override_priority(ticket.id, Priority.LOW, operator_name="Анна")
    assert same.manual_priority_override is True
    assert crm_service.get_ticket_audit_logs(ticket.id) == []

    elevated = crm_service.override_priority(
        ticket.id,
        Priority.CRITICAL,
        operator_name="Анна",
        reason="VIP-клиент",
    )
    assert elevated.priority == Priority.CRITICAL
    logs = crm_service.get_ticket_audit_logs(ticket.id)
    assert len(logs) == 1
    assert logs[0].old_priority == Priority.LOW
    assert logs[0].new_priority == Priority.CRITICAL
    assert logs[0].changed_by_name == "Анна"
    assert logs[0].reason == "VIP-клиент"


def test_sqlalchemy_uow_commits_and_rolls_back_on_error(
    mock_db_session: MagicMock,
) -> None:
    """Проверить управление транзакциями Unit of Work с mock-сессией SQLAlchemy."""
    session_factory = MagicMock(spec=sessionmaker, return_value=mock_db_session)
    uow = SQLAlchemyUnitOfWork(session_factory=session_factory)

    with uow:
        uow.commit()
    mock_db_session.commit.assert_called_once()
    mock_db_session.close.assert_called_once()

    mock_db_session.reset_mock()
    with pytest.raises(RuntimeError), uow:
        raise RuntimeError("Ошибка внутри транзакции")
    mock_db_session.rollback.assert_called_once()
    mock_db_session.close.assert_called_once()


def test_sqlalchemy_uow_requires_session_or_factory() -> None:
    """Проверить валидацию инициализации SQLAlchemyUnitOfWork."""
    with pytest.raises(ValueError):
        SQLAlchemyUnitOfWork()