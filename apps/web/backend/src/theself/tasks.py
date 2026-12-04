"""Background jobs: agent grants, kept answers to repeated requests, OAuth requests."""

import logging

from sqlalchemy.orm import Session
from apscheduler.schedulers.background import BackgroundScheduler

from . import idempotency, oauth, spaces
from .agents import reconcile_grants_job
from .database import ControlSession
from .models import Space

logger = logging.getLogger(__name__)


def purge_idempotency_keys():
    """Scheduler entry point: forget the answers kept for repeated requests after a day, in every space."""
    with ControlSession() as control:
        all_spaces = control.query(Space).all()
    for space in all_spaces:
        db: Session = spaces.admin_space_session(space)
        try:
            idempotency.purge(db)
            db.commit()
        except Exception:
            db.rollback()
            logger.exception("Failed to purge idempotency keys in space %s", space.id)
        finally:
            db.close()


# Scheduler instance
scheduler = BackgroundScheduler()


def start_scheduler():
    """Start the background scheduler."""
    # Finishes agent grants a failure left half-made or half-revoked, and revokes expired ones
    scheduler.add_job(reconcile_grants_job, 'interval', minutes=1, id='reconcile_grants')
    scheduler.add_job(purge_idempotency_keys, 'interval', hours=1, id='purge_idempotency_keys')
    scheduler.add_job(oauth.purge_job, 'interval', hours=1, id='purge_oauth_requests')
    scheduler.start()


def stop_scheduler():
    """Stop the background scheduler."""
    scheduler.shutdown()
