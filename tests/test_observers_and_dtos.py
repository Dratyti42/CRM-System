"""Тесты подсистемы наблюдателей и валидации граничных условий DTO."""

from datetime import datetime, timezone
from unittest.mock import MagicMock

import pytest
from pydantic import ValidationError

import crm_system_informatika.observers as observers_module
from crm_system_informatika.dtos.requests import TicketCreateRequest
from crm_system_informatika.dtos.responses import TicketResponse
from crm_system_informatika.models import Priority, Status, Ticket
from crm_system_informatika.observers import (
    BaseTicketObserver,
    HighPriorityAlertObserver,
    TicketEvent,
    TicketEventPublisher,
    TicketEventType,
)


def _make_ticket(
    ticket_id: int,
    priority: Priority = Priority.HIGH,
    status: Status = Status.NEW,
    confidence: float = 0.85,
    manual_override: bool = False,
) -> Ticket:
    """Вспомогательная функция создания тестовой доменной заявки."""
    return Ticket(
        id=ticket_id,
        title=f"Заявка {ticket_id}",
        description="Описание",
        client_name="Клиент",
        client_email="client@test.ru",
        priority=priority,
        confidence_score=confidence,
        status=status,
        manual_priority_override=manual_override,
    )


def test_alert_observer_empty_and_ignores_low_priority() -> None:
    """Проверить пустой буфер и игнорирование заявок с низким/средним приоритетом."""
    observer = HighPriorityAlertObserver(max_alerts=3)
    assert observer.get_recent_alerts() == []

    for prio in (Priority.LOW, Priority.MEDIUM):
        observer.update(
            TicketEvent(
                event_type=TicketEventType.CREATED,
                ticket=_make_ticket(1, priority=prio),
            )
        )
    assert observer.get_recent_alerts() == []


def test_alert_observer_max_limit_and_removal_on_resolve(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Проверить граничный лимит буфера, удаление при закрытии и мок времени."""
    fixed_now = datetime(2026, 1, 15, 12, 0, 0, tzinfo=timezone.utc)
    fake_datetime = MagicMock()
    fake_datetime.now.return_value = fixed_now
    monkeypatch.setattr(observers_module, "datetime", fake_datetime)

    observer = HighPriorityAlertObserver(max_alerts=2)

    for tid in (1, 2, 3):
        observer.update(
            TicketEvent(
                event_type=TicketEventType.CREATED,
                ticket=_make_ticket(tid, priority=Priority.CRITICAL),
            )
        )

    alerts = observer.get_recent_alerts()
    assert [a.ticket_id for a in alerts] == [3, 2]
    assert alerts[0].created_at == fixed_now

    observer.update(
        TicketEvent(
            event_type=TicketEventType.STATUS_CHANGED,
            ticket=_make_ticket(3, priority=Priority.CRITICAL, status=Status.RESOLVED),
        )
    )
    assert [a.ticket_id for a in observer.get_recent_alerts()] == [2]

    observer.update(
        TicketEvent(
            event_type=TicketEventType.PRIORITY_OVERRIDDEN,
            ticket=_make_ticket(2, priority=Priority.LOW, status=Status.IN_PROGRESS),
        )
    )
    assert observer.get_recent_alerts() == []


def test_event_publisher_subscribe_and_unsubscribe() -> None:
    """Проверить подписку и отписку наблюдателей с использованием mock-объекта."""
    mock_observer = MagicMock(spec=BaseTicketObserver)
    publisher = TicketEventPublisher()
    event = TicketEvent(
        event_type=TicketEventType.CREATED,
        ticket=_make_ticket(1),
    )

    publisher.subscribe(mock_observer)
    publisher.subscribe(mock_observer)
    publisher.notify(event)
    mock_observer.update.assert_called_once_with(event)

    publisher.unsubscribe(mock_observer)
    publisher.notify(event)
    mock_observer.update.assert_called_once()


@pytest.mark.parametrize(
    ("title", "is_valid"),
    [
        ("", False),
        ("A", True),
        ("A" * 255, True),
        ("A" * 256, False),
    ],
)
def test_ticket_create_request_title_length_boundaries(
    title: str,
    is_valid: bool,
) -> None:
    """Проверить граничные значения длины темы заявки в Pydantic DTO (1..255)."""
    if is_valid:
        dto = TicketCreateRequest(
            title=title,
            description="Описание",
            client_name="Иван",
            client_email="  IVAN@Test.RU ",
        )
        assert dto.client_email == "ivan@test.ru"
    else:
        with pytest.raises(ValidationError):
            TicketCreateRequest(
                title=title,
                description="Описание",
                client_name="Иван",
                client_email="ivan@test.ru",
            )


@pytest.mark.parametrize(
    ("confidence", "manual_override", "expected_review", "is_valid"),
    [
        (-0.01, False, False, False),
        (0.0, False, True, True),
        (0.59, False, True, True),
        (0.60, False, False, True),
        (0.59, True, False, True),
        (1.0, False, False, True),
        (1.01, False, False, False),
    ],
)
def test_ticket_response_confidence_boundaries_and_needs_review(
    confidence: float,
    manual_override: bool,
    expected_review: bool,
    is_valid: bool,
) -> None:
    """Проверить границы confidence_score (0.0..1.0) и порог 0.6 для needs_review."""
    ticket = _make_ticket(
        1,
        confidence=confidence,
        manual_override=manual_override,
    )
    if is_valid:
        dto = TicketResponse.from_domain(ticket, confidence_threshold=0.6)
        assert dto.needs_review is expected_review
    else:
        with pytest.raises(ValidationError):
            TicketResponse.from_domain(ticket, confidence_threshold=0.6)