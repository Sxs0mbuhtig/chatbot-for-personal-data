# tests/test_asyncio_semaphore.py
import asyncio
from unittest.mock import MagicMock, patch

import pytest

from app.utils.asyncio_semaphore import AdaptiveConcurrencyController


@pytest.mark.asyncio
async def test_adaptive_controller_initialization():
    """Validate default state and semaphore creation."""
    controller = AdaptiveConcurrencyController(min_concurrency=1, max_concurrency=4)
    assert controller.current_concurrency == 4
    assert controller.min_concurrency == 1
    assert controller.max_concurrency == 4
    assert not controller._is_running


@pytest.mark.asyncio
async def test_concurrency_scaling_down_on_high_load():
    """Verify that concurrency scales down when CPU/memory thresholds are breached."""
    controller = AdaptiveConcurrencyController(
        min_concurrency=1,
        max_concurrency=4,
        cpu_threshold=80.0,
        mem_threshold=80.0,
        poll_interval=0.01,
    )

    # Mock psutil to return high resource utilization
    with (
        patch("psutil.cpu_percent", return_value=90.0),
        patch("psutil.virtual_memory", return_value=MagicMock(percent=85.0)),
    ):
        await controller.start_monitoring()
        await asyncio.sleep(0.03)  # Allow poll loop iterations
        await controller.stop_monitoring()

    assert controller.current_concurrency < 4


@pytest.mark.asyncio
async def test_concurrency_scaling_up_on_headroom():
    """Verify that concurrency scales up when system headroom is available."""
    controller = AdaptiveConcurrencyController(
        min_concurrency=1,
        max_concurrency=4,
        cpu_threshold=80.0,
        mem_threshold=80.0,
        poll_interval=0.01,
    )
    # Start at a lower concurrency state
    controller.current_concurrency = 2

    # Mock psutil to return low resource utilization
    with (
        patch("psutil.cpu_percent", return_value=20.0),
        patch("psutil.virtual_memory", return_value=MagicMock(percent=30.0)),
    ):
        await controller.start_monitoring()
        await asyncio.sleep(0.03)
        await controller.stop_monitoring()

    assert controller.current_concurrency > 2


@pytest.mark.asyncio
async def test_custom_log_emission(tmp_path):
    log_file = tmp_path / "concurrency_scaling.log"
    controller = AdaptiveConcurrencyController(
        log_path=str(log_file), min_concurrency=1, max_concurrency=4
    )

    # Ensure scaler_logger has a file handler pointing to log_file
    from logging.handlers import RotatingFileHandler

    handler = RotatingFileHandler(str(log_file), maxBytes=1024 * 1024, backupCount=2)
    controller.scaler_logger.addHandler(handler)
    controller.scaler_logger.setLevel(25)

    controller.scaler_logger.concurrency(
        "Concurrency adjusted from 3 to 2 (CPU: 95.0%, RAM: 90.0%)"
    )
    handler.flush()

    assert log_file.exists()
    log_content = log_file.read_text(encoding="utf-8")
    assert (
        "concurrency_adjustment" in log_content or "Concurrency adjusted" in log_content
    )
