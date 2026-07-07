"""
tests/test_feed.py - Mixtape

Tests for Friends Listening Now feed logic.
"""

import pytest
from datetime import datetime, timezone
from app import create_app, db
from models import User, Song, ListeningEvent, friendships
from services import feed_service


@pytest.fixture
def app():
    app = create_app({"TESTING": True, "SQLALCHEMY_DATABASE_URI": "sqlite:///:memory:"})
    with app.app_context():
        db.create_all()
        yield app
        db.drop_all()


def test_listening_now_excludes_previous_calendar_day(app, monkeypatch):
    """Previous-day listens should not appear, even when less than 24 hours old."""

    class FrozenDateTime(datetime):
        @classmethod
        def now(cls, tz=None):
            return datetime(2024, 6, 11, 9, 0, 0, tzinfo=tz or timezone.utc)

    monkeypatch.setattr(feed_service, "datetime", FrozenDateTime)

    with app.app_context():
        nova = User(username="nova", email="nova@example.com")
        darius = User(username="darius", email="darius@example.com")
        simone = User(username="simone", email="simone@example.com")
        db.session.add_all([nova, darius, simone])
        db.session.flush()

        db.session.execute(friendships.insert().values(user_id=nova.id, friend_id=darius.id))
        db.session.execute(friendships.insert().values(user_id=nova.id, friend_id=simone.id))

        yesterday_song = Song(title="Yesterday Song", artist="Night Owl", shared_by=darius.id)
        today_song = Song(title="Morning Song", artist="Early Bird", shared_by=simone.id)
        db.session.add_all([yesterday_song, today_song])
        db.session.flush()

        db.session.add_all([
            ListeningEvent(
                user_id=darius.id,
                song_id=yesterday_song.id,
                listened_at=datetime(2024, 6, 10, 23, 0, 0, tzinfo=timezone.utc),
            ),
            ListeningEvent(
                user_id=simone.id,
                song_id=today_song.id,
                listened_at=datetime(2024, 6, 11, 8, 30, 0, tzinfo=timezone.utc),
            ),
        ])
        db.session.commit()

        feed = feed_service.get_friends_listening_now(nova.id)
        titles = [item["song"]["title"] for item in feed]

        assert titles == ["Morning Song"]
