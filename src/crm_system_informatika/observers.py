"""Событийная подсистема уведомлений (паттерн GoF: Observer)."""

import logging
from abc import ABC, abstractmethod
from dataclasses import dataclass
from datetime import datetime, timezone
from enum import Enum

from crm_system_informatika.models import Priority, Status, Ticket

logger = logging.getLogger(__name__)


class TicketEventType(str, Enum):
    """Типы доменных событий жизненного цикла заявки."""

    CREATED = "created"
    ASSIGNED = "assigned"
    PRIORITY_OVERRIDDEN = "priority_overridden"
    STATUS_CHANGED = "status_changed"


@dataclass(frozen=True)
class TicketEvent:
    """Событие, публикуемое при изменении состояния заявки."""

    event_type: TicketEventType
    ticket: Ticket
    details: str = ""


@dataclass(frozen=True)
class OperatorAlert:
    """Визуальное оповещение оператора о критичной заявке."""

    ticket_id: int
    title: str
    priority: Priority
    message: str
    created_at: datetime


class BaseTicketObserver(ABC):
    """Абстрактный наблюдатель за событиями заявок."""

    @abstractmethod
    def update(self, event: TicketEvent) -> None:
        """Обработать поступившее событие заявки."""


class ActivityLogObserver(BaseTicketObserver):
    """Наблюдатель для журналирования всех событий по заявкам."""

    def update(self, event: TicketEvent) -> None:
        """Записать событие в системный журнал."""
        logger.info(
            "Событие [%s] для заявки #%d (%s): %s",
            event.event_type.value,
            event.ticket.id,
            event.ticket.priority.value,
            event.details,
        )


class HighPriorityAlertObserver(BaseTicketObserver):
    """Наблюдатель, формирующий актуальные оповещения операторов о срочных заявках."""

    ALERT_PRIORITIES: frozenset[Priority] = frozenset(
        {Priority.HIGH, Priority.CRITICAL}
    )
    INACTIVE_STATUSES: frozenset[Status] = frozenset(
        {Status.RESOLVED, Status.CLOSED}
    )

    def __init__(self, max_alerts: int = 10) -> None:
        """Инициализировать хранилище активных оповещений по ID заявки."""
        self._max_alerts = max_alerts
        self._alerts: dict[int, OperatorAlert] = {}

    def update(self, event: TicketEvent) -> None:
        """Создать, обновить или удалить оповещение в зависимости от приоритета и статуса."""
        ticket = event.ticket

        # Если заявка решена/закрыта или её приоритет стал ниже Высокого — удаляем оповещение
        if (
            ticket.status in self.INACTIVE_STATUSES
            or ticket.priority not in self.ALERT_PRIORITIES
        ):
            self._alerts.pop(ticket.id, None)
            return

        # При создании или смене приоритета на Высокий/Наивысший — обновляем запись по ticket.id
        if event.event_type in {
            TicketEventType.CREATED,
            TicketEventType.PRIORITY_OVERRIDDEN,
        }:
            # Удаляем старое уведомление по этой заявке, чтобы новое встало наверх
            self._alerts.pop(ticket.id, None)
            self._alerts[ticket.id] = OperatorAlert(
                ticket_id=ticket.id,
                title=ticket.title,
                priority=ticket.priority,
                message=(
                    f"Заявка #{ticket.id} требует внимания: "
                    f"приоритет «{ticket.priority.value}»."
                ),
                created_at=datetime.now(timezone.utc),
            )

            # Ограничиваем размер буфера
            while len(self._alerts) > self._max_alerts:
                oldest_ticket_id = next(iter(self._alerts))
                del self._alerts[oldest_ticket_id]

    def get_recent_alerts(self) -> list[OperatorAlert]:
        """Вернуть актуальный список оповещений (от новых к старым)."""
        return list(reversed(self._alerts.values()))


class TicketEventPublisher:
    """Издатель событий заявок, управляющий подписками наблюдателей."""

    def __init__(self, observers: list[BaseTicketObserver] | None = None) -> None:
        """Инициализировать издатель начальным списком наблюдателей."""
        self._observers: list[BaseTicketObserver] = list(observers or [])

    def subscribe(self, observer: BaseTicketObserver) -> None:
        """Подписать наблюдателя на события заявок."""
        if observer not in self._observers:
            self._observers.append(observer)

    def unsubscribe(self, observer: BaseTicketObserver) -> None:
        """Отписать наблюдателя от событий заявок."""
        if observer in self._observers:
            self._observers.remove(observer)

    def notify(self, event: TicketEvent) -> None:
        """Оповестить всех подписанных наблюдателей о событии."""
        for observer in self._observers:
            observer.update(event)
