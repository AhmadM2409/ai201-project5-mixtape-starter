# AI Usage

I used Codex as an AI pair-programming assistant for codebase navigation, tracing route-to-service call chains, and checking edge cases while debugging. Before making code changes, I used it to summarize the README, models, routes, services, seed data, and tests into the codebase map below. During bug work, I used it to compare the expected user reports against the actual service logic and then verified each diagnosis by running the existing tests or small app-context reproduction scripts. I did not rely on AI guesses alone: each fix was checked against the code path, regression tests, and the app/test outputs.

# Verification Screenshots

- Passing tests screenshot: `screenshots/project5_tests_passed.png`
- Git log screenshot: `screenshots/project5_git_log.png`

# Codebase Map

## Main Files and Roles

- `app.py`: Flask application factory. It configures SQLAlchemy, registers the `songs`, `playlists`, `users`, and `feed` blueprints, and creates database tables inside the app context.
- `models.py`: SQLAlchemy data model. It defines `User`, `Song`, `Tag`, `ListeningEvent`, `Rating`, `Playlist`, and `Notification`, plus many-to-many tables for friendships, song tags, and ordered playlist entries.
- `routes/songs.py`: HTTP layer for song search, song detail, rating, and listening events. It parses request data, calls `search_service`, `notification_service`, or `streak_service`, and formats JSON responses.
- `routes/playlists.py`: HTTP layer for playlist creation, playlist metadata, playlist song retrieval, and adding songs to playlists. Adding a song delegates to `notification_service.add_to_playlist`.
- `routes/users.py`: HTTP layer for user profiles, listening streaks, notifications, and marking notifications as read.
- `routes/feed.py`: HTTP layer for "Friends Listening Now" and general activity feed endpoints.
- `services/streak_service.py`: Business logic for recording listening events and updating `User.listening_streak` based on calendar-day listening behavior.
- `services/feed_service.py`: Business logic for retrieving friends' recent listening events and the broader activity feed.
- `services/search_service.py`: Business logic for song lookup by title or artist, returning `Song.to_dict()` data including tags.
- `services/notification_service.py`: Business logic for creating notifications, adding songs to playlists, rating songs, retrieving notifications, and marking them read.
- `services/playlist_service.py`: Business logic for creating playlists and retrieving playlist songs ordered by the `playlist_entries.position` join-table column.
- `seed_data.py`: Rebuilds the local SQLite database with five users, friendships, tagged songs, listening events, playlists, and example playlist-add notifications.
- `tests/`: Pytest coverage for streak behavior, search behavior, and playlist retrieval behavior.

## Data Flow Example: Adding a Shared Song to a Playlist

`POST /playlists/<playlist_id>/songs` enters `routes/playlists.py`. The route reads `song_id` and `added_by` from JSON, then calls `notification_service.add_to_playlist(playlist_id, song_id, added_by)`. That service loads the `Song`, `User`, and `Playlist`, appends the song to `playlist.songs` if it is not already present, commits the playlist change, and then calls `create_notification` when the person adding the song is not the original sharer. `create_notification` inserts a `Notification` row for the original sharer. Later, `GET /users/<user_id>/notifications` calls `notification_service.get_notifications`, which queries those rows newest-first and returns `Notification.to_dict()` JSON.

## Organization Patterns

Routes stay thin: they validate request inputs, catch `ValueError`, and serialize responses. The business rules live in `services/`, and service functions directly read and write SQLAlchemy models. The app uses `to_dict()` methods on models for response formatting. Relationship/join-table features matter in several places: friendships drive feed queries, song tags are attached through `song_tags`, and playlist order is stored on the `playlist_entries` association table rather than on `Song` itself.

# Root Cause Analyses

## Issue #1 - My listening streak keeps resetting

- **How you reproduced it:** I ran the existing `tests/test_streaks.py::test_streak_increments_on_sunday` regression test. It creates a user, records a Saturday listen on June 15, 2024, then records a Sunday listen on June 16, 2024. Before the fix, the streak stayed at `1` instead of incrementing to `2`.
- **How you found the root cause:** I traced `POST /songs/<song_id>/listen` in `routes/songs.py` to `streak_service.record_listening_event`, then into `update_listening_streak`. The failing test and the issue report both pointed at a Saturday-to-Sunday transition, so the decisive line was the conditional that only incremented when `days_since_last == 1 and today.weekday() != 6`.
- **The root cause:** The streak rules say any consecutive calendar day should increment the streak, but the code excluded Sundays because Python `date.weekday()` returns `6` for Sunday. That meant a valid Saturday-to-Sunday listen was treated like a missed-day case and reset the streak to `1`.
- **Your fix and side-effect check:** I removed the Sunday exclusion so `days_since_last == 1` always increments. I reran the streak tests to check first listens, same-day listens, normal consecutive days, skipped days, and the Sunday boundary.

## Issue #2 - Friends Listening Now shows people from yesterday

- **How you reproduced it:** I created an in-memory app with nova friends with darius, inserted a darius listening event at `2026-07-06T23:59:00+00:00`, and called `get_friends_listening_now` on `2026-07-07`. Before the fix, the feed count was `1` and returned the previous-day song because the event was still inside 24 hours.
- **How you found the root cause:** I traced `GET /feed/<user_id>/listening-now` in `routes/feed.py` to `feed_service.get_friends_listening_now`. The key line computed `cutoff = datetime.now(timezone.utc) - RECENT_THRESHOLD`, and `RECENT_THRESHOLD` was `timedelta(hours=24)`, which matched the report that yesterday evening stayed visible until the same time the next day.
- **The root cause:** "Listening Now" was implemented as a rolling 24-hour window, but the product expectation is calendar-day recency: show friends who listened today. A previous-day event at 11pm is less than 24 hours old the next morning, so it incorrectly passed the cutoff.
- **Your fix and side-effect check:** I changed the cutoff to midnight at the start of the current UTC calendar day. I added `tests/test_feed.py::test_listening_now_excludes_previous_calendar_day`, which verifies a previous-day 11pm listen is excluded while a same-day 8:30am listen is included.

## Issue #5 - The last song in a playlist never shows up

- **How you reproduced it:** I ran the existing playlist tests. `tests/test_playlists.py::test_playlist_returns_all_songs` created a playlist with five ordered songs but `get_playlist_songs` returned only four. `test_playlist_returns_songs_in_order` also showed the returned titles stopped at `Track 4`, missing `Track 5`.
- **How you found the root cause:** I traced `GET /playlists/<playlist_id>/songs` in `routes/playlists.py` to `playlist_service.get_playlist_songs`. The query correctly joined `playlist_entries`, filtered by playlist, and ordered by `position`, so the suspicious part was the return expression after the query.
- **The root cause:** The service queried all playlist songs correctly, but returned `songs[:-1]`. That Python slice intentionally drops the final element of the list every time, so the newest/highest-position song was always hidden until another song was added after it.
- **Your fix and side-effect check:** I returned the full `songs` list instead of slicing off the last item. I reran the playlist tests to verify full count, order preservation, and empty playlist behavior.

## Issue #4 - I got notified when a friend added my song to a playlist but not when they rated it

- **How you reproduced it:** I created an in-memory app with a sharer user, a rater user, and a song shared by the sharer. Calling `rate_song(rater.id, song.id, 5)` saved a rating with score `5`, but querying `Notification` rows for the sharer returned count `0`.
- **How you found the root cause:** I compared the two service paths named in the issue. `routes/playlists.py` calls `notification_service.add_to_playlist`, which adds the playlist entry and then calls `create_notification` for the song sharer. `routes/songs.py` calls `notification_service.rate_song`, which validated and saved `Rating` rows but ended immediately after `db.session.commit()`.
- **The root cause:** The rating path had no notification creation step. This was architectural rather than a typo: playlist interactions and rating interactions both live in `notification_service.py`, but only the playlist path followed the "notify original sharer when another user interacts with their song" pattern.
- **Your fix and side-effect check:** After committing the rating, I added a `song_rated` notification when the rater is not the original sharer. I added `tests/test_notifications.py::test_rating_shared_song_notifies_original_sharer` to verify the rating still saves and the sharer receives the expected notification.

## Issue #3 - The same song keeps showing up twice in search

- **How you reproduced it:** I built an in-memory dataset with `Crown Heights Anthem` attached to three tags and searched for `Anthem`. The installed SQLAlchemy ORM returned one `Song` object from `search_songs`, but executing the equivalent joined SQL showed three identical song IDs, one per tag row. That matched the report's condition: duplicates are triggered by songs with multiple tag associations.
- **How you found the root cause:** I traced `GET /songs/search?q=Anthem` in `routes/songs.py` to `search_service.search_songs`. The query starts from `Song`, outer-joins `song_tags`, and filters only on `Song.title` or `Song.artist`. Since the join is not used for filtering, every matching tag row can produce another copy of the same song at the SQL level.
- **The root cause:** Search joined the many-to-many `song_tags` table without making the `Song` rows distinct. A song with three tags has three join rows, so the database result set can contain the same song three times. In this environment the ORM identity map masked the duplicate service output, but the query itself still had the duplicate-producing shape.
- **Your fix and side-effect check:** I added `.distinct()` to the search query so the database returns each matching song once regardless of tag count or ORM behavior. I reran the search tests, including the multi-tag song case, to confirm matching still works and duplicate results stay collapsed.
