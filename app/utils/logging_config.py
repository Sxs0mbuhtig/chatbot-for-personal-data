import os
import logging
from logging.handlers import RotatingFileHandler

CONCURRENCY_LEVEL = 25
logging.addLevelName(CONCURRENCY_LEVEL, "CONCURRENCY")

def _concurrency_log(self, message, *args, **kwargs):
    """Custom logging method for concurrency scaling events."""
    if self.isEnabledFor(CONCURRENCY_LEVEL):
        self._log(CONCURRENCY_LEVEL, message, args, **kwargs)

# Dynamically bind the method to Python's Logger class
logging.Logger.concurrency = _concurrency_log

def setup_concurrency_logger(log_path: str = "/var/log/km_lexicon/concurrency_scaling.log") -> logging.Logger:
    """Configure and return a dedicated logger writing scaling events to file."""
    log_dir = os.path.dirname(log_path)
    os.makedirs(log_dir, exist_ok=True, mode=0o755)

    logger = logging.getLogger("km_lexicon.concurrency_scaler")
    logger.setLevel(CONCURRENCY_LEVEL)
    logger.propagate = False  # Prevent duplication to stdout/root handlers

    # Avoid duplicate handlers if setup is called multiple times
    if not logger.handlers:
        handler = RotatingFileHandler(
            log_path,
            maxBytes=10 * 1024 * 1024,  # 10 MB limit
            backupCount=5
        )
        formatter = logging.Formatter(
            '{"timestamp": "%(asctime)s", "level": "%(levelname)s", "event": "concurrency_adjustment", "message": "%(message)s"}'
        )
        handler.setFormatter(formatter)
        logger.addHandler(handler)

    return logger
