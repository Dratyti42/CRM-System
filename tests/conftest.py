"""Общие фикстуры pytest для изолированного тестирования CRM-системы."""

from collections.abc import Generator
from unittest.mock import MagicMock

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from crm_system_informatika.api.dependencies import (
    get_alert_observer,
    get_classifier,
    get_event_publisher,
    get_uow,
)
from crm_system_informatika.app import create_app
from crm_system_informatika.classifier import (
    BasePriorityClassifier,
    ClassifierFactory,
)
from crm_system_informatika.database.session import get_session
from crm_system_informatika.database.uow import InMemoryUnitOfWork
from crm_system_informatika.observers import (
    ActivityLogObserver,
    HighPriorityAlertObserver,
    TicketEventPublisher,
)
from crm_system_informatika.repository import TicketRepository
from crm_system_informatika.service import CRMService


@pytest.fixture
def in_memory_repo() -> TicketRepository:
    """Создать чистое in-memory хранилище для одного теста."""
    return TicketRepository()


@pytest.fixture
def in_memory_uow(in_memory_repo: TicketRepository) -> InMemoryUnitOfWork:
    """Создать изолированный Unit of Work в оперативной памяти."""
    return InMemoryUnitOfWork(repo=in_memory_repo)


@pytest.fixture
def keyword_classifier() -> BasePriorityClassifier:
    """Создать классификатор на ключевых словах с декоратором Fallback."""
    return ClassifierFactory.create(
        strategy_name="keyword",
        enable_fallback=True,
        enable_logging=False,
    )


@pytest.fixture
def alert_observer() -> HighPriorityAlertObserver:
    """Создать изолированный буфер оповещений оператора."""
    return HighPriorityAlertObserver(max_alerts=10)


@pytest.fixture
def event_publisher(
    alert_observer: HighPriorityAlertObserver,
) -> TicketEventPublisher:
    """Создать издатель событий с подключенными наблюдателями."""
    return TicketEventPublisher(
        observers=[ActivityLogObserver(), alert_observer]
    )


@pytest.fixture
def crm_service(
    in_memory_uow: InMemoryUnitOfWork,
    keyword_classifier: BasePriorityClassifier,
    event_publisher: TicketEventPublisher,
) -> CRMService:
    """Собрать экземпляр CRMService без обращения к реальной БД."""
    return CRMService(
        uow=in_memory_uow,
        classifier=keyword_classifier,
        publisher=event_publisher,
    )


@pytest.fixture
def mock_db_session() -> MagicMock:
    """Создать mock-объект сессии SQLAlchemy вместо реального подключения к PostgreSQL."""
    return MagicMock(spec=Session)


@pytest.fixture
def client(
    in_memory_uow: InMemoryUnitOfWork,
    keyword_classifier: BasePriorityClassifier,
    alert_observer: HighPriorityAlertObserver,
    event_publisher: TicketEventPublisher,
    mock_db_session: MagicMock,
) -> Generator[TestClient, None, None]:
    """Предоставить изолированный TestClient с подменой БД и кешированных зависимостей."""
    application = create_app()
    application.dependency_overrides[get_uow] = lambda: in_memory_uow
    application.dependency_overrides[get_classifier] = lambda: keyword_classifier
    application.dependency_overrides[get_alert_observer] = lambda: alert_observer
    application.dependency_overrides[get_event_publisher] = lambda: event_publisher
    application.dependency_overrides[get_session] = lambda: mock_db_session

    with TestClient(application) as test_client:
        yield test_client

    application.dependency_overrides.clear()