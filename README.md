# ZenDogs for Home Assistant

Shows the readings of your ZenDogs Központ (hub) and its thermometers in Home
Assistant, and lets you read or set the "dog in car" flag.

> **Home Assistant is not an alert channel for ZenDogs.** Alerts about your dog
> come from the ZenDogs app only. If Home Assistant, your network or this
> integration stops working, nothing changes in how ZenDogs alerts you. Do not
> build automations that you rely on for your dog's safety on top of this
> integration.

[Magyar leírás lent](#magyarul)

## What you need

- A ZenDogs account with an active subscription and at least one hub. Every
  package works (Care and Care Prémium); while the subscription is paused,
  ZenDogs shares no data (see [Troubleshooting](#troubleshooting)).
- A **personal access token** (it starts with `zdpat_`). Ask ZenDogs support
  for one; it belongs to your account only and can be revoked at any time.
- Home Assistant 2026.2 or newer.

## Installation

### Marketplace (Home Assistant 2026.11 and newer)

1. Open **Settings → Marketplace**.
2. Choose **Add from link** and paste
   `https://github.com/bence04/zendogs-home-assistant`
   (type: Integration, if asked).
3. Install **ZenDogs**, then restart Home Assistant.
4. Go to **Settings → Devices & services → Add integration**, search for
   **ZenDogs** and paste your access token.

With an older Home Assistant that has HACS installed: HACS → ⋮ → **Custom
repositories**, add the same link with category **Integration**, download
ZenDogs, restart, then continue with step 4.

### Manual

1. Download this repository (or the latest release).
2. Copy the folder `custom_components/zendogs` into the `custom_components`
   folder of your Home Assistant configuration (create it if needed), so that
   you have `<config>/custom_components/zendogs/manifest.json`.
3. Restart Home Assistant and continue with step 4 above.

### Settings

- **Access token**: the `zdpat_…` token from ZenDogs support. Treat it like a
  password.
- **Advanced → API URL**: leave it at `https://api.zendogs.app` unless ZenDogs
  support asks you to change it.
  It must always be a ZenDogs address: the integration sends your token there.

To use a new token later: **Settings → Devices & services → ZenDogs → ⋮ →
Reconfigure**. If ZenDogs rejects the token (revoked or replaced), Home
Assistant asks for a new one by itself. The new token must belong to the same
ZenDogs account.

## What you get

One device per hub (model "Központ") and one per thermometer (model "Hőmérő",
linked to its hub). Hubs and thermometers that you add or remove in ZenDogs
appear in or disappear from Home Assistant within a minute.

| Device | Entity | Notes |
|---|---|---|
| Hub | Temperature, Humidity | Measured by the hub itself |
| Hub | Battery | % |
| Hub | Charging | Binary sensor |
| Hub | Connectivity | On while the hub is online |
| Hub | Last seen | Diagnostic; stays available while the hub is offline |
| Hub | Dog in car | Switch or binary sensor, see below |
| Thermometer | Temperature, Humidity, Battery | |
| Thermometer | Connectivity | On while the thermometer is online |
| Thermometer | Last seen | Diagnostic; stays available while it is offline |

- A reading is **unavailable** while its device is offline or when ZenDogs does
  not know the value. Unknown values are never shown as 0.
- Values are as fresh as in the ZenDogs app: with Care they update every
  5 minutes, with Care Prémium at the interval set in the app (1–15 minutes).
  Home Assistant asks ZenDogs every 60 seconds.
- No location data is read.

### Dog in car

- If your token has the `dog_in_car` scope, the flag is a writable **switch**;
  without it, the flag is a read-only **binary sensor**. Ask ZenDogs support if
  you need the switch; after you enter the new token the integration swaps the
  entity by itself.
- The flag only changes alerting when the hub's notification mode is **"Only
  when the dog is in the car"**. The entity attribute `notification_type` shows
  the mode: `always`, `in_car_only` or `none`.
- **Turning the flag off from Home Assistant makes ZenDogs send a warning to
  your phone**, so an automation that switched it off by mistake does not go
  unnoticed.
- ZenDogs accepts at most 10 changes per minute per token. Do not build
  automations that toggle the flag rapidly.
- Do not use the same token in a YAML REST recipe and in this integration at
  the same time, especially with several hubs: they share the token's budget of
  30 reads per minute.

## Troubleshooting

- **Repair notice "ZenDogs subscription paused"**: while the subscription is
  paused, ZenDogs refuses the integration's requests (HTTP 403) and shares no
  data. The integration starts working again by itself once the subscription
  is resumed.
- **All entities unavailable**: ZenDogs could not be reached, or the
  rate limit was hit (the integration then waits as long as ZenDogs asks).
- **Diagnostics**: Settings → Devices & services → ZenDogs → ⋮ → Download
  diagnostics. The token, account id, names and device ids are redacted.

## Removing

Delete the integration in **Settings → Devices & services**, then ask ZenDogs
support to revoke the token.

## Development

```bash
python3.14 -m venv .venv
.venv/bin/pip install -r requirements_test.txt
.venv/bin/pytest
```

The tests run against Home Assistant 2026.10.4 (`requirements_test.txt`); CI
also runs them against 2026.2.3 on Python 3.13, the oldest supported release.

## Magyarul

A ZenDogs integráció a Home Assistantban megmutatja a Központ és a hőmérők
adatait (hőmérséklet, páratartalom, akkumulátor, töltés, kapcsolat, utolsó
jelentkezés), valamint a „Kutya az autóban” beállítást. Minden aktív
csomaggal (Care, Care Prémium) működik. Az adatok ugyanolyan frissek, mint az
appban: Care csomagban 5 percenként, Care Prémium csomagban az appban
beállított időközönként (1–15 perc) frissülnek.

**A Home Assistant nem riasztási csatorna.** A riasztásokat továbbra is a
ZenDogs app küldi. Ha a Home Assistant vagy az integráció leáll, a
riasztásokban semmi sem változik.

**Telepítés**

1. Kérj személyes hozzáférési tokent (`zdpat_…`) a ZenDogs
   ügyfélszolgálatától.
2. Home Assistantban: **Beállítások → Marketplace → Add from link**, és
   másold be: `https://github.com/bence04/zendogs-home-assistant`
3. Telepítsd a **ZenDogs** integrációt, majd indítsd újra a Home Assistantot.
4. **Beállítások → Eszközök és szolgáltatások → Integráció hozzáadása →
   ZenDogs**, és másold be a tokent.

Kézi telepítés: a `custom_components/zendogs` mappát másold a Home Assistant
konfigurációs mappáján belüli `custom_components` mappába, majd indítsd újra a
Home Assistantot.

**Kutya az autóban**: ha a tokened `dog_in_car` jogosultsággal rendelkezik,
állítható kapcsolóként jelenik meg, enélkül csak olvasható bináris
érzékelőként. A riasztásokat csak akkor befolyásolja, ha a Központ riasztási
módja „Csak ha a kutya az autóban van”. Ha Home Assistantból kikapcsolod, a
ZenDogs figyelmeztetést küld a telefonodra.

Ha az előfizetésed szüneteltetve van, a ZenDogs nem ad adatot az
integrációnak, és a Home Assistant „ZenDogs-előfizetés szüneteltetve”
javítási értesítést mutat; az előfizetés folytatása után az integráció
magától újra működik. Ha már nem használod az integrációt, töröld, és kérd a
ZenDogs ügyfélszolgálatától a token visszavonását.

## License

MIT, see [LICENSE](LICENSE).
