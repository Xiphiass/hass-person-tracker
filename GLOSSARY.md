# hass-person-tracker

Tracks the location of known household members using camera snapshots and
LLM-based identification, as a Home Assistant custom integration.

## Language

**Person**:
A known household member who has one or more reference images. The thing we track. Configured as a subentry of the integration entry.
_Avoid_: user, member, face

**Location**:
The HA Area a camera belongs to (e.g. "garden", "living room"). Locations come from HA areas, never from our own configuration.
_Avoid_: place, zone (HA's `zone` is a geofence concept — different thing)

**Camera**:
A Home Assistant camera entity assigned to an HA Area; that Area is the Camera's Location. Any camera integration works; UniFi is one example.

**Detection**:
A binary sensor asserting that a person is currently in a camera's field of view (e.g. UniFi's person-detected sensor, or any motion sensor). Detections are the trigger source.
_Avoid_: trigger, motion (motion may fire for non-persons)

**Snapshot**:
A still image taken from a Camera when a Detection fires. Input to Identification and the material saved for unknown persons.
_Avoid_: frame, capture, picture

**Reference image**:
A known photo of a Person, supplied by the user, used by Identification.
_Avoid_: sample picture, training set

**Identification**:
The AI step that decides which Persons appear in a Snapshot, constrained to the known Persons, using their reference images.
_Avoid_: recognition, classification

**Identification method**:
The AI Task action Identification uses: generate data (structured output with confidences and boxes, the default) or evaluate (one yes/no question per Person, answered with a probability by the decision model; ADR 0010). A global setting.

**Description**:
Optional free-text distinguishing features of a Person (height, build, hair, glasses, ...), sent to Identification alongside the reference images. Supports telling Persons apart; on its own it never justifies a confident identification.

**Minimum confidence**:
The global threshold (0-1) below which an Identification is not trusted: the Person's tracker is not updated and the Snapshot is kept as an Unknown snapshot.

**Authoritative tracker**:
An optional external device_tracker per Person (e.g. their phone) that outranks the camera tracker: when it reports the Person away, the camera tracker is immediately demoted to unknown.

**Supporting tracker**:
An optional, lower-priority, room-level location source per Person (e.g. a BLE tracker), configured as an area entity and/or a floor entity. The camera sighting outranks it, and the Authoritative tracker can demote it. It leads once the camera sighting has expired, or after a move the cameras did not confirm (ADR 0013), and it can raise an Identification's confidence (ADR 0008, ADR 0009). One per Person.
_Avoid_: secondary tracker, BLE tracker (BLE is one example)

**Settle period**:
How long a Supporting tracker's new area must hold before the move counts, set per Person (default 60 s). A move counts from its change, or from the last sighting for an Early move (ADR 0014).

**Early move**:
A Supporting tracker change at most 30 s before the last camera sighting: the Person was passing the camera on the way. It is a move, and its Settle period runs from the sighting; an older change is the area the camera proved wrong (ADR 0014).

**Re-check**:
An Identification run shortly before a Person's sighting expires, on the Person's last camera and asking about that Person only. A confirmation refreshes the sighting; anything else lets it expire (ADR 0007). Skipped while the Supporting tracker leads after a move (ADR 0008), since the Old camera check already asked that camera.
_Avoid_: poll, refresh

**Move verification**:
What happens when the Supporting tracker settles in another area while a camera sighting is current: the camera keeps leading while the Old camera check and then the Move check run, and the Supporting tracker leads only if neither confirms the Person (ADR 0013).

**Old camera check**:
An Identification run on the Person's last camera once their Supporting tracker move has settled, asking about that Person only, worded like a Re-check. A confirmation is a normal sighting and overrules the move; a miss or a failed run goes on to the Move check (ADR 0013).

**Move check**:
An Identification run on every camera of the area the Supporting tracker has just moved the Person to, asking about that Person only, so a camera can confirm the move. Runs after the Old camera check missed, or straight away when no camera sighting is current. A confirmation is a normal sighting; a miss lets the Supporting tracker lead (ADR 0008, ADR 0013).

**Handoff check**:
An Identification run on every other camera whose Detection is on, once a camera's Detection has gone off, asking about the Persons that camera last saw only. It catches a Person walking into a room whose Detection was already on. A confirmation is a normal sighting; a miss changes nothing (ADR 0011).
_Avoid_: search, lost-sight search

**Unknown snapshot**:
A saved Snapshot in which no known Person was identified. Retained on disk with camera and timestamp metadata; the raw material for future self-learning (out of scope in v1).
