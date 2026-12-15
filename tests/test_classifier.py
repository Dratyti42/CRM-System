"""Модульные тесты стратегий, декораторов и фабрики классификатора."""

import logging
from unittest.mock import MagicMock

import pytest

import crm_system_informatika.classifier as classifier_module
from crm_system_informatika.classifier import (
    BasePriorityClassifier,
    ClassifierFactory,
    FallbackClassifierDecorator,
    FallbackPriorityStrategy,
    KeywordPriorityStrategy,
    LoggingClassifierDecorator,
    StrictCriticalStrategy,
)
from crm_system_informatika.models import Priority


@pytest.mark.parametrize(
    ("title", "description", "expected_priority", "expected_confidence"),
    [
        ("Авария на сервере", "Всё упало", Priority.CRITICAL, 0.95),
        ("КРИТИЧНО", "Система лежит", Priority.CRITICAL, 0.95),
        ("Ошибка входа", "Не работает кнопка", Priority.HIGH, 0.85),
        ("Срочно", "Произошел сбой", Priority.HIGH, 0.85),
        ("Вопрос по тарифу", "Нужна консультация", Priority.LOW, 0.90),
        ("Уточнить детали", "Информация по счету", Priority.LOW, 0.90),
        ("Обычное обращение", "Проверьте статус", Priority.MEDIUM, 0.50),
        ("", "   ", Priority.MEDIUM, 0.50),
    ],
)
def test_keyword_strategy_classification(
    title: str,
    description: str,
    expected_priority: Priority,
    expected_confidence: float,
) -> None:
    """Проверить классификацию по ключевым словам и граничный пустой ввод."""
    strategy = KeywordPriorityStrategy()
    priority, confidence = strategy.predict(title, description)

    assert priority == expected_priority
    assert confidence == expected_confidence


@pytest.mark.parametrize(
    ("title", "description", "expected_priority", "expected_confidence"),
    [
        ("Подозрительная оплата", "Списались деньги", Priority.CRITICAL, 0.96),
        ("Нет доступа", "Личный кабинет тормозит", Priority.HIGH, 0.88),
        ("Подскажите", "Нужна информация", Priority.LOW, 0.85),
        ("Без ключевых слов", "Просто текст", Priority.MEDIUM, 0.55),
    ],
)
def test_strict_strategy_classification(
    title: str,
    description: str,
    expected_priority: Priority,
    expected_confidence: float,
) -> None:
    """Проверить строгую стратегию с повышенным приоритетом для оплат и взломов."""
    strategy = StrictCriticalStrategy()
    priority, confidence = strategy.predict(title, description)

    assert priority == expected_priority
    assert confidence == expected_confidence


def test_fallback_strategy_always_returns_medium() -> None:
    """Проверить резервную стратегию по умолчанию."""
    strategy = FallbackPriorityStrategy()
    priority, confidence = strategy.predict("Авария", "Критично")

    assert priority == Priority.MEDIUM
    assert confidence == 0.50


def test_fallback_decorator_handles_model_failure() -> None:
    """Проверить переключение в Fallback при исключении во внешней модели."""
    broken_model = MagicMock(spec=BasePriorityClassifier)
    broken_model.predict.side_effect = RuntimeError("ML service timeout")
    decorator = FallbackClassifierDecorator(broken_model)

    priority, confidence = decorator.predict("Авария", "Сервер лежит")

    assert priority == Priority.MEDIUM
    assert confidence == 0.50
    broken_model.predict.assert_called_once_with("Авария", "Сервер лежит")


def test_logging_decorator_measures_time_with_mocked_clock(
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Проверить замер времени в декораторе логирования при подмене системных часов."""
    perf_counter_mock = MagicMock(side_effect=[10.0, 10.025])
    monkeypatch.setattr(classifier_module.time, "perf_counter", perf_counter_mock)

    decorator = LoggingClassifierDecorator(KeywordPriorityStrategy())
    with caplog.at_level(logging.INFO):
        priority, confidence = decorator.predict("Авария", "Упал сервис")

    assert priority == Priority.CRITICAL
    assert confidence == 0.95
    assert "25.00 мс" in caplog.text


@pytest.mark.parametrize(
    ("strategy_name", "enable_fallback", "enable_logging"),
    [
        ("keyword", True, True),
        ("strict", False, False),
        ("unknown_strategy", True, False),
    ],
)
def test_classifier_factory_creates_working_classifier(
    strategy_name: str,
    enable_fallback: bool,
    enable_logging: bool,
) -> None:
    """Проверить сборку классификатора фабрикой при разных конфигурациях."""
    classifier = ClassifierFactory.create(
        strategy_name=strategy_name,
        enable_fallback=enable_fallback,
        enable_logging=enable_logging,
    )
    priority, confidence = classifier.predict("Вопрос", "Уточнить информацию")

    assert isinstance(priority, Priority)
    assert 0.0 <= confidence <= 1.0