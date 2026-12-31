"""Background score updates: ESPN's live feed plus a polling safety net.

Runs inside one gunicorn worker. Each worker tries to take a file lock at
start and only the winner runs the threads; if that worker dies, its
replacement takes the lock. Results go to the database, so every worker
serves the same scores. See doc/bowl.md.
"""
import fcntl
import logging
import threading

from .score_updater import ScoreUpdater

try:
    from .score_listener import FastcastListener
except ImportError:  # websockets not installed
    FastcastListener = None

logger = logging.getLogger(__name__)

POLL_INTERVAL_S = 300

_lock_file = None  # kept open for the life of the process to hold the lock


def _poll_forever(updater, stop):
    while not stop.wait(POLL_INTERVAL_S):
        updater.update_scores()


def start(app):
    """Start the updater threads unless another process already runs them.
    Returns True if this process is now the one updating scores."""
    global _lock_file
    if _lock_file is not None:
        return True
    lock_file = open(app.config['DATABASE_PATH'] + '.scores.lock', 'w')
    try:
        fcntl.flock(lock_file, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        lock_file.close()
        return False
    _lock_file = lock_file

    updater = ScoreUpdater(app)
    if FastcastListener is not None:
        # ESPN pushes score changes over a WebSocket; see score_listener.
        FastcastListener(updater.apply_games).start()
    else:
        logger.warning('websockets is not installed; scores update by polling only')
    # The live feed is undocumented and could stop working, so poll as well.
    threading.Thread(target=_poll_forever, args=(updater, threading.Event()),
                     name='bowl-score-poll', daemon=True).start()
    logger.info('This worker is updating bowl scores')
    return True
