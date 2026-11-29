"""Tests for ZenDogs devices and entities built from the /hubs response."""

from __future__ import annotations

from freezegun.api import FrozenDateTimeFactory
from pytest_homeassistant_custom_component.common import MockConfigEntry

from homeassistant.const import (
    ATTR_DEVICE_CLASS,
    ATTR_UNIT_OF_MEASUREMENT,
    STATE_OFF,
    STATE_ON,
    STATE_UNAVAILABLE,
)
from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr, entity_registry as er

from .conftest import FakeZenDogsApi, advance, entity_id, get_device, setup_entry, state


async def test_hub_entities(
    hass: HomeAssistant, fake_api: FakeZenDogsApi, config_entry: MockConfigEntry
) -> None:
    """An online hub reports its values; null values are unavailable, never 0."""
    await setup_entry(hass, config_entry)

    temp = state(hass, "sensor", "hub-test-1_temperature")
    assert temp.state == "24.5"
    assert temp.attributes[ATTR_DEVICE_CLASS] == "temperature"
    assert temp.attributes[ATTR_UNIT_OF_MEASUREMENT] == "°C"
    assert temp.attributes["state_class"] == "measurement"
    assert state(hass, "sensor", "hub-test-1_humidity").state == STATE_UNAVAILABLE
    battery = state(hass, "sensor", "hub-test-1_battery")
    assert battery.state == "87"
    assert battery.attributes[ATTR_DEVICE_CLASS] == "battery"
    assert (
        state(hass, "sensor", "hub-test-1_last_seen").state
        == "2026-01-15T10:00:00+00:00"
    )
    charging = state(hass, "binary_sensor", "hub-test-1_charging")
    assert charging.state == STATE_ON
    assert charging.attributes[ATTR_DEVICE_CLASS] == "battery_charging"
    online = state(hass, "binary_sensor", "hub-test-1_online")
    assert online.state == STATE_ON
    assert online.attributes[ATTR_DEVICE_CLASS] == "connectivity"

    entity_reg = er.async_get(hass)
    last_seen = entity_reg.async_get(entity_id(hass, "sensor", "hub-test-1_last_seen"))
    assert last_seen.entity_category is er.EntityCategory.DIAGNOSTIC


async def test_offline_hub_without_thermometers(
    hass: HomeAssistant, fake_api: FakeZenDogsApi, config_entry: MockConfigEntry
) -> None:
    """An offline hub: readings unavailable, connectivity off, last seen kept."""
    await setup_entry(hass, config_entry)

    for unique_id in ("temperature", "humidity", "battery"):
        assert (
            state(hass, "sensor", f"hub-test-2_{unique_id}").state == STATE_UNAVAILABLE
        )
    assert (
        state(hass, "binary_sensor", "hub-test-2_charging").state == STATE_UNAVAILABLE
    )
    assert state(hass, "binary_sensor", "hub-test-2_online").state == STATE_OFF
    assert (
        state(hass, "sensor", "hub-test-2_last_seen").state
        == "2026-01-14T07:00:00+00:00"
    )
    # The dog-in-car flag lives on the server and stays usable.
    assert state(hass, "switch", "hub-test-2_dog_in_car").state == STATE_OFF

    device_reg = dr.async_get(hass)
    hub2 = get_device(hass, config_entry, "hub-test-2")
    assert hub2 is not None
    assert [
        d
        for d in dr.async_entries_for_config_entry(device_reg, config_entry.entry_id)
        if d.via_device_id == hub2.id
    ] == []


async def test_thermometers(
    hass: HomeAssistant, fake_api: FakeZenDogsApi, config_entry: MockConfigEntry
) -> None:
    """Thermometers are devices behind their hub with their own entities."""
    await setup_entry(hass, config_entry)

    assert state(hass, "sensor", "sensor-test-1_temperature").state == "23.1"
    assert state(hass, "sensor", "sensor-test-1_humidity").state == "48"
    assert state(hass, "sensor", "sensor-test-1_battery").state == "95"
    assert state(hass, "binary_sensor", "sensor-test-1_online").state == STATE_ON

    # Offline thermometer: values unavailable, connectivity and last seen kept.
    assert state(hass, "sensor", "sensor-test-2_temperature").state == STATE_UNAVAILABLE
    assert state(hass, "sensor", "sensor-test-2_battery").state == STATE_UNAVAILABLE
    assert state(hass, "binary_sensor", "sensor-test-2_online").state == STATE_OFF
    assert (
        state(hass, "sensor", "sensor-test-2_last_seen").state
        == "2026-01-14T08:00:00+00:00"
    )

    hub = get_device(hass, config_entry, "hub-test-1")
    thermo = get_device(hass, config_entry, "sensor-test-1")
    assert hub.name == "Teszt Központ"
    assert hub.manufacturer == "ZenDogs"
    assert hub.model == "Központ"
    assert thermo.name == "Teszt hőmérő"
    assert thermo.model == "Hőmérő"
    assert thermo.via_device_id == hub.id


async def test_value_null_after_update(
    hass: HomeAssistant,
    fake_api: FakeZenDogsApi,
    config_entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
) -> None:
    """A value that turns null makes only that entity unavailable."""
    await setup_entry(hass, config_entry)
    fake_api.hub("hub-test-1")["hubTemp"] = None
    fake_api.hub("hub-test-1")["battery"] = 0
    await advance(hass, freezer, 60)
    assert state(hass, "sensor", "hub-test-1_temperature").state == STATE_UNAVAILABLE
    # A real 0 stays 0.
    assert state(hass, "sensor", "hub-test-1_battery").state == "0"


async def test_thermometer_added_and_removed(
    hass: HomeAssistant,
    fake_api: FakeZenDogsApi,
    config_entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
) -> None:
    """New thermometers appear, removed ones disappear with their device."""
    await setup_entry(hass, config_entry)
    hub = fake_api.hub("hub-test-1")

    hub["sensors"].append(
        {
            "sensorId": "sensor-test-3",
            "name": "Új teszt hőmérő",
            "isOnline": True,
            "lastSeenAt": "2026-01-15T10:00:30.000Z",
            "offlineSince": None,
            "temp": 21.0,
            "humidity": 40,
            "battery": 100,
        }
    )
    hub["sensors"] = [s for s in hub["sensors"] if s["sensorId"] != "sensor-test-2"]
    old_entity = entity_id(hass, "sensor", "sensor-test-2_temperature")
    await advance(hass, freezer, 60)

    assert state(hass, "sensor", "sensor-test-3_temperature").state == "21.0"
    new_device = get_device(hass, config_entry, "sensor-test-3")
    assert new_device is not None
    assert get_device(hass, config_entry, "sensor-test-2") is None
    assert entity_id(hass, "sensor", "sensor-test-2_temperature") is None
    assert hass.states.get(old_entity) is None

    # A thermometer that comes back is added again.
    hub["sensors"].append(
        {
            "sensorId": "sensor-test-2",
            "name": "Teszt hőmérő 2",
            "isOnline": True,
            "temp": 18.5,
        }
    )
    await advance(hass, freezer, 60)
    assert state(hass, "sensor", "sensor-test-2_temperature").state == "18.5"


async def test_hub_removed_and_renamed(
    hass: HomeAssistant,
    fake_api: FakeZenDogsApi,
    config_entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
) -> None:
    """A hub that is gone loses its device; a renamed hub renames its device."""
    await setup_entry(hass, config_entry)
    fake_api.hubs["hubs"] = [
        h for h in fake_api.hubs["hubs"] if h["hubId"] != "hub-test-2"
    ]
    fake_api.hub("hub-test-1")["name"] = "Átnevezett Teszt Központ"
    await advance(hass, freezer, 60)

    assert get_device(hass, config_entry, "hub-test-2") is None
    assert entity_id(hass, "sensor", "hub-test-2_battery") is None
    hub = get_device(hass, config_entry, "hub-test-1")
    assert hub.name == "Átnevezett Teszt Központ"


async def test_thermometer_moves_to_other_hub(
    hass: HomeAssistant,
    fake_api: FakeZenDogsApi,
    config_entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
) -> None:
    """A thermometer paired to another hub follows it."""
    await setup_entry(hass, config_entry)
    hub1, hub2 = fake_api.hub("hub-test-1"), fake_api.hub("hub-test-2")
    moved = hub1["sensors"].pop(0)
    hub2["sensors"].append(moved)
    await advance(hass, freezer, 60)

    hub2_device = get_device(hass, config_entry, "hub-test-2")
    thermo = get_device(hass, config_entry, "sensor-test-1")
    assert thermo.via_device_id == hub2_device.id
    assert state(hass, "sensor", "sensor-test-1_temperature").state == "23.1"


async def test_coordinator_failure_makes_everything_unavailable(
    hass: HomeAssistant,
    fake_api: FakeZenDogsApi,
    config_entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
) -> None:
    """When ZenDogs cannot be reached, nothing pretends to be current."""
    await setup_entry(hass, config_entry)
    fake_api.fail("hubs", 502, "Bad Gateway")
    await advance(hass, freezer, 60)
    assert state(hass, "binary_sensor", "hub-test-1_online").state == STATE_UNAVAILABLE
    assert state(hass, "switch", "hub-test-1_dog_in_car").state == STATE_UNAVAILABLE


async def test_missing_names_fall_back_to_model(
    hass: HomeAssistant, fake_api: FakeZenDogsApi, config_entry: MockConfigEntry
) -> None:
    """A hub or thermometer without a name is called by its model, not its id."""
    fake_api.hub("hub-test-1")["name"] = None
    fake_api.hub("hub-test-1")["sensors"][0]["name"] = "   "
    await setup_entry(hass, config_entry)

    assert get_device(hass, config_entry, "hub-test-1").name == "Központ"
    assert get_device(hass, config_entry, "sensor-test-1").name == "Hőmérő"
