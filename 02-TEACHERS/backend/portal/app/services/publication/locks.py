"""Separate run and publication locks, with a dedicated MariaDB session."""
from contextlib import contextmanager
import fcntl
import os
import signal
from time import monotonic, sleep

from ... import config
from ...db import SQLAlchemyConnection, connect
from ..security import iso, utcnow
from datetime import timedelta

from .files import bounded


class LockBusy(RuntimeError):
    pass


@contextmanager
def file_lock(path, seconds):
    fd = os.open(path, os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW, 0o600)
    end = monotonic() + seconds
    try:
        while True:
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except BlockingIOError:
                if monotonic() >= end:
                    raise LockBusy(path.name)
                sleep(min(.05, max(0, end - monotonic())))
        yield
    finally:
        os.close(fd)


@contextmanager
def publication_lock(paths, entry, seconds=5):
    with file_lock(bounded(paths.control, "publication.lock"), seconds):
        engine = None
        if config.DATABASE_BACKEND == "mysql":
            from sqlalchemy import create_engine
            from sqlalchemy.pool import NullPool

            engine = create_engine(config.DATABASE_URL, poolclass=NullPool, connect_args={
                "charset": "utf8mb4", "connect_timeout": 5, "read_timeout": 35, "write_timeout": 10})
            db = SQLAlchemyConnection(engine.connect())
        else:
            db = connect()
            if entry == "inline":
                db.execute("PRAGMA busy_timeout=0")
        try:
            conn_id = None
            if engine is not None:
                for option, value in (("max_statement_time", 30), ("lock_wait_timeout", 10),
                                      ("innodb_lock_wait_timeout", 10)):
                    db.execute(f"SET SESSION {option}={value}")
                if db.execute("SELECT GET_LOCK('cbg_publication', 5)").fetchone()[0] != 1:
                    raise LockBusy("MariaDB publication lock")
                conn_id = db.execute("SELECT CONNECTION_ID()").fetchone()[0]
            db.execute("DELETE FROM publication_state WHERE state_key='lock-holder'")
            db.execute("""INSERT INTO publication_state(state_key,pid,connection_id,entry_point,started_at,deadline)
                VALUES ('lock-holder',?,?,?,?,?)""",
                       (os.getpid(), conn_id, entry, iso(), iso(utcnow() + timedelta(seconds=60))))
            db.commit()
            try:
                yield db
            finally:
                db.rollback()
                db.execute("DELETE FROM publication_state WHERE state_key='lock-holder'")
                db.commit()
        finally:
            db.close()
            if engine is not None:
                engine.dispose()


class Deadline(TimeoutError):
    pass


@contextmanager
def deadline(seconds):
    def expired(*_):
        raise Deadline("Publisher deadline exceeded.")

    previous = signal.signal(signal.SIGALRM, expired)
    signal.alarm(seconds)
    try:
        yield
    finally:
        signal.alarm(0)
        signal.signal(signal.SIGALRM, previous)
