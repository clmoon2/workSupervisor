"""Shared fixtures for the keylog test suite."""
from __future__ import annotations

import random
import time
from pathlib import Path

import pytest

from keylog.capture.events import EventType, KeyEvent
from keylog.storage.database import Database


@pytest.fixture
def tmp_db(tmp_path: Path) -> Database:
    """A fresh in-memory-like SQLite database for each test."""
    db = Database(path=tmp_path / "test.db")
    yield db
    db.close()


@pytest.fixture
def populated_db(tmp_db: Database) -> Database:
    """Database pre-loaded with realistic typing data.

    Simulates typing the sentence:
      'the quick brown fox jumps over the lazy dog'
    with realistic timing and a few deliberate errors + backspaces.
    """
    session_id = tmp_db.start_session(context="test")
    text = "the quick brown fox jumps over the lazy dog"

    events: list[KeyEvent] = []
    base_time = time.time() * 1000
    t = base_time

    rng = random.Random(42)

    for i, ch in enumerate(text):
        key = "space" if ch == " " else ch

        # Simulate realistic inter-key latency (80--200ms)
        if i > 0:
            t += rng.uniform(80, 200)

        events.append(KeyEvent(
            key=key,
            key_code=ord(ch) if ch != " " else 32,
            event_type=EventType.PRESS,
            timestamp_ms=t,
            session_id=session_id,
        ))

        # Release after 30--80ms
        release_t = t + rng.uniform(30, 80)
        events.append(KeyEvent(
            key=key,
            key_code=ord(ch) if ch != " " else 32,
            event_type=EventType.RELEASE,
            timestamp_ms=release_t,
            session_id=session_id,
        ))

    # Inject some deliberate errors: mistype 'x' then backspace twice
    t += 150
    for error_key in ["x", "x"]:
        events.append(KeyEvent(
            key=error_key, key_code=ord("x"),
            event_type=EventType.PRESS, timestamp_ms=t, session_id=session_id,
        ))
        t += 50
        events.append(KeyEvent(
            key=error_key, key_code=ord("x"),
            event_type=EventType.RELEASE, timestamp_ms=t, session_id=session_id,
        ))
        t += 100

    # Two backspaces
    for _ in range(2):
        events.append(KeyEvent(
            key="backspace", key_code=8,
            event_type=EventType.PRESS, timestamp_ms=t, session_id=session_id,
        ))
        t += 40
        events.append(KeyEvent(
            key="backspace", key_code=8,
            event_type=EventType.RELEASE, timestamp_ms=t, session_id=session_id,
        ))
        t += 100

    tmp_db.insert_events_batch(events)
    tmp_db.end_session(session_id)
    return tmp_db


@pytest.fixture
def large_db(tmp_db: Database) -> Database:
    """Database with a large volume of keystrokes for stress testing."""
    session_id = tmp_db.start_session(context="stress-test")
    rng = random.Random(123)
    keys = list("abcdefghijklmnopqrstuvwxyz ")

    events: list[KeyEvent] = []
    t = time.time() * 1000

    for _ in range(5000):
        key = rng.choice(keys)
        key_name = "space" if key == " " else key
        t += rng.uniform(50, 300)

        events.append(KeyEvent(
            key=key_name,
            key_code=ord(key),
            event_type=EventType.PRESS,
            timestamp_ms=t,
            session_id=session_id,
        ))
        events.append(KeyEvent(
            key=key_name,
            key_code=ord(key),
            event_type=EventType.RELEASE,
            timestamp_ms=t + rng.uniform(20, 60),
            session_id=session_id,
        ))

        # ~5% chance of backspace
        if rng.random() < 0.05:
            t += rng.uniform(80, 200)
            events.append(KeyEvent(
                key="backspace", key_code=8,
                event_type=EventType.PRESS, timestamp_ms=t, session_id=session_id,
            ))
            events.append(KeyEvent(
                key="backspace", key_code=8,
                event_type=EventType.RELEASE, timestamp_ms=t + 40, session_id=session_id,
            ))

    tmp_db.insert_events_batch(events)
    tmp_db.end_session(session_id)
    return tmp_db
