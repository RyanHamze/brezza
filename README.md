# Brezza

Unofficial Home Assistant integration for the Baby Brezza Formula Pro Advanced WiFi machine.

> [!WARNING]
> **This is not an official Baby Brezza product or app.** It is an independent hobby project for educational purposes only, provided as is and without any warranty. You use it at your own risk. See the [full disclaimer](#disclaimer).

Pick a size from 2 to 8 oz, a water temperature, and formula or plain water, then make the bottle from a dashboard, script or voice routine. You can also see whether the funnel needs cleaning, the water is low or heating, and when the last bottle was made.

**Each size and temperature must be saved as a bottle in the Baby Brezza app first.** The known Baby Brezza cloud API can only start saved bottles; it cannot set a size, temperature or powder amount directly.

Credit to [@joncar](https://github.com/joncar/ha-fpa) for the original Baby Brezza cloud API research.

## Quick Links

[![Open your Home Assistant instance and open this repository in HACS.](https://my.home-assistant.io/badges/hacs_repository.svg)](https://my.home-assistant.io/redirect/hacs_repository/?owner=RyanHamze&repository=brezza&category=integration)

[![Open your Home Assistant instance and start setting up Brezza.](https://my.home-assistant.io/badges/config_flow_start.svg)](https://my.home-assistant.io/redirect/config_flow_start?domain=brezza)

[![Open your Home Assistant Cloud settings.](https://my.home-assistant.io/badges/cloud.svg)](https://my.home-assistant.io/redirect/cloud/)

[![Open your Home Assistant voice assistants settings.](https://my.home-assistant.io/badges/voice_assistants.svg)](https://my.home-assistant.io/redirect/voice_assistants/)

[![Open your Home Assistant scripts.](https://my.home-assistant.io/badges/scripts.svg)](https://my.home-assistant.io/redirect/scripts/)

[![Open your Home Assistant overview dashboard.](https://my.home-assistant.io/badges/overview.svg)](https://my.home-assistant.io/redirect/overview/)

These buttons open the right page in your own Home Assistant instance. They do not make changes automatically, so you still need to confirm downloads, enter credentials, create scripts, expose entities, and add dashboard cards yourself.

## Installation With HACS

If **Brezza** already shows up when you search HACS, download it there and skip to step 6.

1. In Home Assistant, open HACS.
2. Open the three-dot menu and choose **Custom repositories**.
3. Add this repository URL:

   ```text
   https://github.com/RyanHamze/brezza
   ```

4. Set the type to **Integration**.
5. Install **Brezza**.
6. Restart Home Assistant.

## Upgrading From 1.0

Your sensor, its entity ID and `bottle_id` calls keep working. One change: `make_bottle` now fails with an error when the machine is not ready, where it used to do nothing. A script stops there unless the step has `continue_on_error: true`.

## Setup

1. In Home Assistant, go to **Settings > Devices & services**.
2. Click **Add Integration**.
3. Search for **Brezza**.
4. Enter the email and password you use in the Baby Brezza app.

After setup, Home Assistant should create a sensor for your machine, likely named `sensor.brezza` if the machine is named "Brezza" in the Baby Brezza app.

## Controls

| Entity | What it does |
| --- | --- |
| Bottle size | 2, 3, 4, 5, 6, 7 or 8 oz of water |
| Water temperature | Room, body, or slightly warmer than body |
| Bottle type | Formula or water only |
| Make bottle | Starts the saved bottle that matches the three choices |
| Refresh saved bottles | Reads your bottles again after you change them in the app |

Changing a choice never starts the machine. If no saved bottle matches exactly, nothing is made and the error tells you which one to save. If two match, for example with different formulas, use the action below with a bottle ID.

The app may limit how many bottles you can save, so save the combinations you use most. The powder setting is part of the saved bottle and can only be changed in the app.

## Status

- **Machine:** ready, requesting bottle, making bottle, full bottle, funnel needs cleaning, funnel missing, lid open, low water, or no bottle
- **Alerts:** funnel cleaning needed, funnel missing, lid open, low water, bottle missing, heating, cooling
- **Settings:** temperature and powder. The temperature is the machine's setting, not a measurement.
- **Last bottle:** when it was made, with its size and settings

The machine asks for a funnel cleaning after every 4 bottles. Cleaning is done by hand, so there is no control for it.

## Actions

### `brezza.make_bottle`

By size:

```yaml
action: brezza.make_bottle
target:
  entity_id: sensor.brezza
data:
  size: 4
  temperature: body   # room, body or warm; optional if only one bottle has this size
  water_only: false
```

Or by bottle ID, which is the number after `bottle_` in the attributes of the machine's sensor:

```yaml
action: brezza.make_bottle
target:
  entity_id: sensor.brezza
data:
  bottle_id: 1
```

The action fails with an error unless the machine is ready. If its sensor is `unavailable`, Home Assistant skips the action without an error, so check for that in automations you rely on. After a bottle is made, the machine is not ready again until that bottle has been taken away.

### `brezza.turn_on`

Same as `brezza.make_bottle`, for voice assistant routines.

## Google Home Setup

The easiest path is Home Assistant Cloud / Nabu Casa.

1. Confirm Home Assistant Cloud is active.
2. Create a Home Assistant script using `brezza.make_bottle`.
3. Give the script a natural name like **Make Bottle**.
4. Assign the script to an area, such as **Kitchen**. Google Assistant may not show exposed scripts unless they belong to an area.
5. Expose the script to Google Assistant under **Settings > Voice assistants > Expose**.
6. Sync devices in Google Home.
7. Create a Google Home routine that triggers the Home Assistant script.

Example phrase:

```text
Hey Google, make a bottle
```

## Example Script

See [example_script.yaml](example_script.yaml).

Update the `entity_id` and `bottle_id` after installation.

## Dashboard Button

Create a Home Assistant dashboard button and use your own `entity_id` and `bottle_id`:

```yaml
show_name: true
show_icon: true
show_state: true
type: button
entity: sensor.brezza
name: Make Bottle
icon: mdi:baby-bottle
tap_action:
  action: perform-action
  perform_action: brezza.make_bottle
  target:
    entity_id: sensor.brezza
  data:
    bottle_id: 1
```

If your Home Assistant version uses the older dashboard action syntax, use:

```yaml
tap_action:
  action: call-service
  service: brezza.make_bottle
  target:
    entity_id: sensor.brezza
  data:
    bottle_id: 1
```

## FAQ

### Can the README buttons create my script, expose Google/Alexa, or add my dashboard button automatically?

No. My Home Assistant links are navigation shortcuts. They can open the right page in your Home Assistant instance, but they do not make configuration changes automatically.

### Google Assistant sees my other Home Assistant devices, but not Make Bottle.

Make sure **Make Bottle** is a Home Assistant script, not only a dashboard button. Google Assistant cannot press Home Assistant dashboard buttons.

Then check these settings:

1. Go to **Settings > Automations & scenes > Scripts**.
2. Open the **Make Bottle** script.
3. Assign it to an area, such as **Kitchen**.
4. Go to **Settings > Voice assistants > Expose**.
5. Expose the `script.make_bottle` entity to Google Assistant.
6. Say, "Hey Google, sync my devices."

After syncing, try "Hey Google, turn on Make Bottle" or create a Google Home routine with the phrase "make a bottle."

## Notes

- Version 1.1 was tested against a simulated Baby Brezza cloud, not yet on a real machine. Make your first bottle water only, and stay with it.
- This integration is unofficial and uses the undocumented Baby Brezza cloud, which can change at any time. The protocol comes from [pybabyfpa](https://github.com/joncar/pybabyfpa).
- Put an empty bottle in place before starting one remotely, and check the temperature before feeding.
- There is no way to stop a bottle from Home Assistant. Use the button on the machine.
- It requires the machine to be connected to WiFi and visible in the Baby Brezza app.
- It does not bypass any physical machine checks. If the machine reports low water, missing bottle, lid open, funnel issue, or another non-ready state, bottle creation is blocked.

## Disclaimer

- **Not official.** This project is not affiliated with, authorized, endorsed or supported by Baby Brezza or its parent or related companies. "Baby Brezza" and related names and trademarks belong to their owners and are used only to say which machine this works with.
- **Educational purposes only.** This is an independent hobby project. It is not a medical, safety or infant-feeding product, and nothing here is medical or feeding advice.
- **You are responsible.** The machine dispenses hot water and infant formula. Always follow the manufacturer's instructions, stay with the machine while it runs, and check the bottle's contents, amount, mixture and temperature yourself before feeding a baby. Do not rely on this integration for feeding, safety or cleaning reminders.
- **No warranty.** It relies on an undocumented cloud service and may be wrong, stop working or behave unexpectedly at any time. Using it may affect your warranty or go against the terms of your Baby Brezza account; checking that is up to you.
- **No liability.** To the fullest extent permitted by law, the authors and contributors are not liable for any claim, injury, illness, loss or damage of any kind arising from the use of, or inability to use, this software.

By installing or using this integration, you accept these terms. The software is provided under the [MIT License](LICENSE), which includes its own warranty and liability disclaimer.
