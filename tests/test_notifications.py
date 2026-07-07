"""
tests/test_notifications.py - Mixtape

Tests for notification creation.
"""

import pytest
from app import create_app, db
from models import User, Song
from services.notification_service import rate_song, get_notifications


@pytest.fixture
def app():
    app = create_app({"TESTING": True, "SQLALCHEMY_DATABASE_URI": "sqlite:///:memory:"})
    with app.app_context():
        db.create_all()
        yield app
        db.drop_all()


def test_rating_shared_song_notifies_original_sharer(app):
    """Rating a song shared by someone else should create a notification."""
    with app.app_context():
        sharer = User(username="aaliya", email="aaliya@example.com")
        rater = User(username="kenji", email="kenji@example.com")
        db.session.add_all([sharer, rater])
        db.session.flush()

        song = Song(title="Shared Track", artist="Aaliya", shared_by=sharer.id)
        db.session.add(song)
        db.session.commit()

        rating = rate_song(rater.id, song.id, 5)
        notifications = get_notifications(sharer.id)

        assert rating.score == 5
        assert len(notifications) == 1
        assert notifications[0]["type"] == "song_rated"
        assert "kenji rated your song 'Shared Track' 5 stars." == notifications[0]["body"]
