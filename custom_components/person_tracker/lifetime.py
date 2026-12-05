"""Pure decision rules for tracker state lifetime (Issue #6 / ADR 0004).

These functions encode the state-lifetime logic without any HA dependency so
they can be unit-tested in isolation.

TTL expiry
----------
A tracker expires to ``unknown`` when no new sighting has arrived within the
person's TTL (default 30 minutes). A person with no sighting at all is
always expired.

Authoritative demotion
----------------------
If the person's optional authoritative tracker (e.g. their phone
``device_tracker``) reports the person away from home, the camera tracker is
immediately demoted to ``unknown``.

Leading source
--------------
The current camera sighting leads; once it is not current, a supporting
tracker that resolves to an area leads instead (ADR 0008). A supporting
floor alone gives no presence. The supporting tracker also leads over a
current sighting after a settled move the cameras did not see (Issue #31):
its area changed after the sighting (or shortly before it, an early move,
ADR 0014), differs from the camera's area, and has held for the settle
period since, and the cameras are done verifying it (ADR 0013): until then
the camera keeps leading. The authoritative tracker
reporting the person away outranks both: no source leads and the tracker is
``unknown``.
"""

from __future__ import annotations

from datetime import datetime, timedelta

from homeassistant.const import STATE_HOME, STATE_UNKNOWN

SOURCE_CAMERA = "camera"
SOURCE_SUPPORTING = "supporting"


def is_expired(last_seen: datetime | None, ttl: timedelta, now: datetime) -> bool:
    """Return whether *last_seen* is older than *ttl* as of *now*.

    A person with no sighting (``last_seen is None``) is always expired.
    ``ttl`` of zero or less means "no expiry" (never expires).
    """
    if last_seen is None:
        return True
    if ttl <= timedelta(0):
        return False
    return (now - last_seen) > ttl


def authoritative_reports_away(state: str | None) -> bool:
    """Whether an authoritative tracker reports its person away from home.

    "home" means the person is at home (no demotion). "unknown" (or no state
    at all) is the absence of a report, not a report of being away, so it
    does not demote. Any other state — "not_home" or a named zone — is a
    report that the person is away from home and therefore demotes the
    camera tracker.
    """
    if state is None or state == STATE_UNKNOWN:
        return False
    return state != STATE_HOME


def move_start(
    *,
    last_seen: datetime | None,
    supporting_changed: datetime | None,
    early: timedelta,
) -> datetime | None:
    """When a supporting area change counts as a move from, if it is one.

    A change after the last camera sighting (*supporting_changed* is its
    entity's ``last_changed``) is a move from that change. A change at most
    *early* before the sighting is an early move (ADR 0014): the person was
    passing the camera on the way, so it counts from the sighting. An older
    change is the area the camera just proved wrong: no move. Without any
    sighting, every change is a move from that change.
    """
    if supporting_changed is None:
        return None
    if last_seen is None or supporting_changed > last_seen:
        return supporting_changed
    if last_seen - supporting_changed <= early:
        return last_seen
    return None


def supporting_moved(
    *,
    last_seen: datetime | None,
    camera_area_id: str | None,
    supporting_area_id: str | None,
    supporting_changed: datetime | None,
    settle: timedelta,
    early: timedelta,
    now: datetime,
    verifying: bool = False,
) -> bool:
    """Whether the person moved somewhere the cameras did not see.

    True when the supporting area change is a move (see ``move_start``),
    the area differs from the camera's, and the move has held for *settle*
    as of *now*. Not while the cameras are still *verifying* it (ADR 0013):
    it may yet be proved wrong.
    """
    if verifying or last_seen is None or supporting_area_id is None:
        return False
    start = move_start(
        last_seen=last_seen, supporting_changed=supporting_changed, early=early
    )
    return (
        start is not None
        and supporting_area_id != camera_area_id
        and now - start >= settle
    )


def leading_source(
    *,
    authoritative_away: bool,
    camera_current: bool,
    has_supporting_area: bool,
    supporting_move_settled: bool = False,
) -> str | None:
    """Which source places the person at home, if any.

    ``camera`` while the camera sighting is current and no supporting move
    has settled since (*supporting_move_settled*), else ``supporting`` while the
    supporting tracker resolves to an area, else None (unknown). None
    whenever the authoritative tracker reports the person away.
    """
    if authoritative_away:
        return None
    if camera_current and not supporting_move_settled:
        return SOURCE_CAMERA
    if has_supporting_area:
        return SOURCE_SUPPORTING
    return None
