"""Shared background synchronization scheduler for Streamlit."""

import atexit
import logging

import streamlit as st
from auth_helper import get_factory

from grademate.services.evaluation_queue import build_evaluator, make_evaluation_job
from grademate.services.sync_scheduler import SyncScheduler


def configure_scheduler_logging() -> None:
    """Enable scheduler logs without changing global logging settings."""
    logger = logging.getLogger("grademate.services.sync_scheduler")
    logger.setLevel(logging.INFO)

    if not logger.handlers:
        handler = logging.StreamHandler()
        handler.setLevel(logging.INFO)

        handler.setFormatter(
            logging.Formatter(
                "%(asctime)s - %(levelname)s - %(message)s"
            )
        )

        logger.addHandler(handler)

    logger.propagate = False


@st.cache_resource
def get_sync_scheduler() -> SyncScheduler:
    """Create and start one shared scheduler per Streamlit process."""
    configure_scheduler_logging()

    factory = get_factory()
    scheduler = SyncScheduler(
        factory,
        after_sync=make_evaluation_job(factory, build_evaluator()),
    )

    scheduler.start()

    atexit.register(scheduler.stop)

    return scheduler
