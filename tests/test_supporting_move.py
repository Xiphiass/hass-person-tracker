"""Tests for the Supporting tracker overriding a current sighting (Issue #31).

ADR 0008: the camera sighting stops leading early when the supporting area
changed after the last sighting, differs from the camera's area, and has
held for a settle period. ADR 0014: the settle period is set per person,
and a change shortly before the sighting is an early move that settles
counted from the sighting. The decision rules in ``lifetime.move_start`` and
``lifetime.supporting_moved`` are covered by plain unit tests with explicit
timestamps; the harness tests cover the tracker's transitions and the settle
wake-up.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

from homeassistant.core import HomeAssistant
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import async_fire_time_changed

from custom_components.person_tracker.const import (
    ATTR_AREA,
    ATTR_FLOOR,
    ATTR_LAST_LOCATION,
    ATTR_SOURCE,
)
from custom_components.person_tracker.lifetime import (
    SOURCE_CAMERA,
    SOURCE_SUPPORTING,
    leading_source,
    move_start,
    supporting_moved,
)

from .conftest import person, setup_entry
from .test_state_lifetime import _sight, _tracker_attributes, _tracker_state
from .test_supporting_attributes import AREA_ENTITY, _house

SEEN = datetime(2026, 1, 1, 12, 0, tzinfo=timezone.utc)
SETTLE = timedelta(seconds=60)
EARLY = timedelta(seconds=30)


def _moved(
    *,
    changed: datetime | None = SEEN + timedelta(minutes=1),
    now: datetime = SEEN + timedelta(minutes=5),
    last_seen: datetime | None = SEEN,
    camera_area: str | None = "garden",
    supporting_area: str | None = "bedroom",
) -> bool:
    return supporting_moved(
        last_seen=last_seen,
        camera_area_id=camera_area,
        supporting_area_id=supporting_area,
        supporting_changed=changed,
        settle=SETTLE,
        early=EARLY,
        now=now,
    )


class TestSupportingMoved:
    """Unit tests for lifetime.supporting_moved."""

    def test_settled_move_after_the_sighting(self) -> None:
        assert _moved() is True

    def test_settles_exactly_at_the_settle_period(self) -> None:
        changed = SEEN + timedelta(minutes=1)
        assert _moved(changed=changed, now=changed + SETTLE) is True
        assert (
            _moved(changed=changed, now=changed + SETTLE - timedelta(seconds=1))
            is False
        )

    def test_change_back_to_the_camera_area_is_no_move(self) -> None:
        assert _moved(supporting_area="garden") is False

    def test_disagreeing_since_before_the_sighting_is_no_move(self) -> None:
        assert _moved(changed=SEEN - timedelta(minutes=5)) is False
        assert _moved(changed=SEEN - EARLY - timedelta(seconds=1)) is False

    def test_early_move_settles_counted_from_the_sighting(self) -> None:
        changed = SEEN - timedelta(seconds=4)
        assert _moved(changed=changed, now=SEEN + SETTLE) is True
        assert (
            _moved(changed=changed, now=SEEN + SETTLE - timedelta(seconds=1)) is False
        )
        assert _moved(changed=SEEN - EARLY, now=SEEN + SETTLE) is True

    def test_newer_sighting_ends_the_move(self) -> None:
        assert _moved(last_seen=SEEN + timedelta(minutes=4)) is False

    def test_no_move_without_a_sighting_or_supporting_area(self) -> None:
        assert _moved(last_seen=None) is False
        assert _moved(supporting_area=None) is False
        assert _moved(changed=None) is False


class TestMoveStart:
    """Unit tests for lifetime.move_start."""

    def test_change_after_the_sighting_starts_at_the_change(self) -> None:
        changed = SEEN + timedelta(seconds=1)
        assert move_start(last_seen=SEEN, supporting_changed=changed, early=EARLY) == (
            changed
        )

    def test_early_change_starts_at_the_sighting(self) -> None:
        for changed in (SEEN, SEEN - timedelta(seconds=4), SEEN - EARLY):
            assert (
                move_start(last_seen=SEEN, supporting_changed=changed, early=EARLY)
                == SEEN
            )

    def test_older_change_is_no_move(self) -> None:
        changed = SEEN - EARLY - timedelta(seconds=1)
        assert (
            move_start(last_seen=SEEN, supporting_changed=changed, early=EARLY) is None
        )

    def test_without_a_sighting_every_change_is_a_move(self) -> None:
        assert move_start(last_seen=None, supporting_changed=SEEN, early=EARLY) == SEEN

    def test_no_change_is_no_move(self) -> None:
        assert move_start(last_seen=SEEN, supporting_changed=None, early=EARLY) is None


def test_settled_move_outranks_a_current_sighting() -> None:
    assert (
        leading_source(
            authoritative_away=False,
            camera_current=True,
            has_supporting_area=True,
            supporting_move_settled=True,
        )
        == SOURCE_SUPPORTING
    )
    assert (
        leading_source(
            authoritative_away=True,
            camera_current=True,
            has_supporting_area=True,
            supporting_move_settled=True,
        )
        is None
    )


async def _at(hass: HomeAssistant, freezer, when: datetime) -> None:
    """Move the clock to *when* and fire any timers due by then."""
    freezer.move_to(when)
    async_fire_time_changed(hass, when)
    await hass.async_block_till_done()


async def test_settled_move_overrides_the_current_sighting(
    hass: HomeAssistant, default_ai_task: None, freezer
) -> None:
    """Seen in the garden, supporting area moves to the bedroom and holds."""
    areas = _house(hass)
    hass.states.async_set(AREA_ENTITY, "Garden")
    async with setup_entry(
        hass, people=[person("Alice", supporting_area_entity=AREA_ENTITY)]
    ) as entry:
        seen = dt_util.now()
        _sight(hass, entry, "Alice", seen, areas["Garden"].id)
        await hass.async_block_till_done()

        await _at(hass, freezer, seen + timedelta(minutes=1))
        hass.states.async_set(AREA_ENTITY, "Bedroom")
        await hass.async_block_till_done()
        assert _tracker_attributes(hass, "Alice")[ATTR_SOURCE] == SOURCE_CAMERA

        await _at(hass, freezer, seen + timedelta(minutes=1, seconds=59))
        assert _tracker_attributes(hass, "Alice")[ATTR_SOURCE] == SOURCE_CAMERA

        # The settle wake-up alone re-publishes; no other event arrives.
        await _at(hass, freezer, seen + timedelta(minutes=2))
        attrs = _tracker_attributes(hass, "Alice")
        assert _tracker_state(hass, "Alice") == "home"
        assert attrs[ATTR_SOURCE] == AREA_ENTITY
        assert attrs[ATTR_AREA] == "Bedroom"
        assert attrs[ATTR_FLOOR] == "Upstairs"
        assert attrs[ATTR_LAST_LOCATION] == "Garden"

        # A newer camera sighting puts the camera back in the lead.
        _sight(hass, entry, "Alice", dt_util.now(), areas["Garden"].id)
        await hass.async_block_till_done()
        attrs = _tracker_attributes(hass, "Alice")
        assert attrs[ATTR_SOURCE] == SOURCE_CAMERA
        assert attrs[ATTR_AREA] == "Garden"


async def test_flap_back_within_the_settle_period_keeps_the_camera(
    hass: HomeAssistant, default_ai_task: None, freezer
) -> None:
    """Supporting area flaps to the bedroom and back: the camera leads."""
    areas = _house(hass)
    hass.states.async_set(AREA_ENTITY, "Garden")
    async with setup_entry(
        hass, people=[person("Alice", supporting_area_entity=AREA_ENTITY)]
    ) as entry:
        seen = dt_util.now()
        _sight(hass, entry, "Alice", seen, areas["Garden"].id)
        await _at(hass, freezer, seen + timedelta(minutes=1))
        hass.states.async_set(AREA_ENTITY, "Bedroom")
        await _at(hass, freezer, seen + timedelta(minutes=1, seconds=30))
        hass.states.async_set(AREA_ENTITY, "Garden")
        await _at(hass, freezer, seen + timedelta(minutes=10))
        attrs = _tracker_attributes(hass, "Alice")
        assert attrs[ATTR_SOURCE] == SOURCE_CAMERA
        assert attrs[ATTR_AREA] == "Garden"


async def test_further_change_restarts_the_settle_period(
    hass: HomeAssistant, default_ai_task: None, freezer
) -> None:
    """Bedroom, then Kitchen 30 s later: Kitchen leads a minute on."""
    areas = _house(hass)
    hass.states.async_set(AREA_ENTITY, "Garden")
    async with setup_entry(
        hass, people=[person("Alice", supporting_area_entity=AREA_ENTITY)]
    ) as entry:
        seen = dt_util.now()
        _sight(hass, entry, "Alice", seen, areas["Garden"].id)
        await _at(hass, freezer, seen + timedelta(minutes=1))
        hass.states.async_set(AREA_ENTITY, "Bedroom")
        await _at(hass, freezer, seen + timedelta(minutes=1, seconds=30))
        hass.states.async_set(AREA_ENTITY, "Kitchen")
        await _at(hass, freezer, seen + timedelta(minutes=2, seconds=20))
        assert _tracker_attributes(hass, "Alice")[ATTR_SOURCE] == SOURCE_CAMERA

        await _at(hass, freezer, seen + timedelta(minutes=2, seconds=30))
        attrs = _tracker_attributes(hass, "Alice")
        assert attrs[ATTR_SOURCE] == AREA_ENTITY
        assert attrs[ATTR_AREA] == "Kitchen"


async def test_sighting_during_the_settle_period_keeps_the_camera(
    hass: HomeAssistant, default_ai_task: None, freezer
) -> None:
    """A camera sighting before the move settles: the camera keeps leading."""
    areas = _house(hass)
    hass.states.async_set(AREA_ENTITY, "Garden")
    async with setup_entry(
        hass, people=[person("Alice", supporting_area_entity=AREA_ENTITY)]
    ) as entry:
        seen = dt_util.now()
        _sight(hass, entry, "Alice", seen, areas["Garden"].id)
        await _at(hass, freezer, seen + timedelta(minutes=1))
        hass.states.async_set(AREA_ENTITY, "Bedroom")
        await _at(hass, freezer, seen + timedelta(minutes=2))
        _sight(hass, entry, "Alice", dt_util.now(), areas["Garden"].id)
        await _at(hass, freezer, seen + timedelta(minutes=10))
        attrs = _tracker_attributes(hass, "Alice")
        assert attrs[ATTR_SOURCE] == SOURCE_CAMERA
        assert attrs[ATTR_AREA] == "Garden"


async def test_supporting_disagreeing_before_the_sighting_is_overruled(
    hass: HomeAssistant, default_ai_task: None, freezer
) -> None:
    """Supporting area in the bedroom since before the garden sighting."""
    areas = _house(hass)
    hass.states.async_set(AREA_ENTITY, "Bedroom")
    async with setup_entry(
        hass, people=[person("Alice", supporting_area_entity=AREA_ENTITY)]
    ) as entry:
        await _at(hass, freezer, dt_util.now() + timedelta(minutes=5))
        seen = dt_util.now()
        _sight(hass, entry, "Alice", seen, areas["Garden"].id)
        await _at(hass, freezer, seen + timedelta(minutes=10))
        attrs = _tracker_attributes(hass, "Alice")
        assert attrs[ATTR_SOURCE] == SOURCE_CAMERA
        assert attrs[ATTR_AREA] == "Garden"


async def test_early_move_settles_counted_from_the_sighting(
    hass: HomeAssistant, default_ai_task: None, freezer
) -> None:
    """BLE reaches the bedroom 4 s before the last garden sighting (ADR 0014).

    Alice was passing the garden camera on her way: the move is not the
    area the camera proved wrong, and it leads a settle period after the
    sighting.
    """
    areas = _house(hass)
    hass.states.async_set(AREA_ENTITY, "Garden")
    async with setup_entry(
        hass, people=[person("Alice", supporting_area_entity=AREA_ENTITY)]
    ) as entry:
        hass.states.async_set(AREA_ENTITY, "Bedroom")
        await hass.async_block_till_done()
        seen = dt_util.now() + timedelta(seconds=4)
        await _at(hass, freezer, seen)
        _sight(hass, entry, "Alice", seen, areas["Garden"].id)
        await hass.async_block_till_done()

        await _at(hass, freezer, seen + SETTLE - timedelta(seconds=1))
        assert _tracker_attributes(hass, "Alice")[ATTR_SOURCE] == SOURCE_CAMERA

        await _at(hass, freezer, seen + SETTLE)
        attrs = _tracker_attributes(hass, "Alice")
        assert attrs[ATTR_SOURCE] == AREA_ENTITY
        assert attrs[ATTR_AREA] == "Bedroom"


async def test_settle_period_is_set_per_person(
    hass: HomeAssistant, default_ai_task: None, freezer
) -> None:
    """With a 90 s settle period, the move leads after 90 s, not 60 s."""
    areas = _house(hass)
    hass.states.async_set(AREA_ENTITY, "Garden")
    async with setup_entry(
        hass,
        people=[
            person("Alice", supporting_area_entity=AREA_ENTITY, supporting_settle=90)
        ],
    ) as entry:
        seen = dt_util.now()
        _sight(hass, entry, "Alice", seen, areas["Garden"].id)
        await _at(hass, freezer, seen + timedelta(seconds=10))
        hass.states.async_set(AREA_ENTITY, "Bedroom")
        moved = dt_util.now()

        await _at(hass, freezer, moved + timedelta(seconds=89))
        assert _tracker_attributes(hass, "Alice")[ATTR_SOURCE] == SOURCE_CAMERA

        await _at(hass, freezer, moved + timedelta(seconds=90))
        assert _tracker_attributes(hass, "Alice")[ATTR_SOURCE] == AREA_ENTITY
