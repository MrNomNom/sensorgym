<p align="center"><img src="sensorgym/logo.png" alt="SensorGym" width="340"></p>

<p align="center"><b>Smart sensors that learn from your Home Assistant, and tell you how accurate they really are.</b></p>

<p align="center">
  <a href="https://github.com/MrNomNom/sensorgym/actions/workflows/ci.yml"><img src="https://github.com/MrNomNom/sensorgym/actions/workflows/ci.yml/badge.svg" alt="CI"></a>
  <a href="https://github.com/MrNomNom/sensorgym/releases"><img src="https://img.shields.io/github/v/release/MrNomNom/sensorgym" alt="Release"></a>
  <a href="LICENSE"><img src="https://img.shields.io/github/license/MrNomNom/sensorgym" alt="MIT licence"></a>
</p>

Is anyone in the living room? Is the washing machine done? Is someone asleep? Home Assistant often
knows the answer somewhere: a motion sensor that fired, a TV that plays, a plug that draws power.
Combining those into one dependable answer usually means hand-tuned templates and guessed probabilities.

**SensorGym learns the combination instead.**

1. Make a smart sensor, such as `sensor.living_room_occupancy`, with the states you care about (`empty`, `occupied`).
2. Pick the entities that hint at it.
3. Show it what each state looked like: drag across yesterday evening on a timeline, and say "occupied".

It trains a model, publishes the answer back to Home Assistant as a normal entity with its confidence,
and asks you a question now and then to measure how often it is right.

![A smart sensor](docs/images/sensor.png)

## Features

- **Any states, any hints.** Two states or ten; motion, doors, power, media players, CO₂, phones, lights.
  Numbers and states both work. It also learns from how long ago each hint changed, and from the time of day.
- **Teach it from the past.** A new sensor loads the last 10 days of its hints from the recorder. Drag
  across a stretch you remember on the timeline and say what it was. No waiting days for data.
- **Honest accuracy.**
  - Every score is measured on time the model never learned from.
  - One random question a day is sealed: it is never used for training, only to check the sensor.
  - Both numbers are on the entity.
- **Several kinds of model.** Linear, gradient-boosted trees, a CNN and a sequence network (GRU). Pick one for
  a sensor, or let *Auto* try them all and keep the simplest that does best.
- **Gets better, never worse.** A new model goes live only if it does at least as well as the running one on the
  same held-out time.
- **A normal Home Assistant entity.**
  - Published over MQTT discovery, so it shows up as `sensor.<id>`, with its own device.
  - Attributes carry confidence, the probability of each state, and both accuracies.
  - It turns *unavailable* when it cannot answer.
- **Runs in your home.** Everything stays on your machine: no cloud, no account.

![Labelling the past on the timeline](docs/images/timeline.png)

## Install

[![Add this repository to your Home Assistant](https://my.home-assistant.io/badges/supervisor_add_addon_repository.svg)](https://my.home-assistant.io/redirect/supervisor_add_addon_repository/?repository_url=https%3A%2F%2Fgithub.com%2FMrNomNom%2Fsensorgym)

1. Have the **Mosquitto broker** app and the **MQTT** integration set up. Most installations that use
   Zigbee2MQTT or ESPHome over MQTT already do.
2. Click the button above. Or open *Settings → Apps → App store → ⋮ → Repositories* and add
   `https://github.com/MrNomNom/sensorgym`.
3. Install **SensorGym**, start it, and open it from the sidebar.

It needs Home Assistant OS or Supervised 2025.10 or later, on a 64-bit machine (amd64, or aarch64 such as a
Raspberry Pi 4 or 5). The download is about 400 MB, most of it PyTorch for the neural network.

**No Supervisor?** For Home Assistant Container or Core, see [running it standalone](#standalone).

## Quick start

1. **New smart sensor:**
   - Name it, for example *Living room occupancy*.
   - List its states: `empty, occupied`.
   - Tick the hints: the room's motion sensor, the TV, a plug, the door.
2. **Label past time on the timeline.** Mark a few stretches of each state on different days: a couple of
   evenings you were in, a couple of nights or workdays it was empty.
3. **Train now.** It shows its accuracy on time it was not trained on, and the entity
   `sensor.living_room_occupancy` appears in Home Assistant.
4. Use it in automations. When SensorGym asks a question, answer it: that's how it learns your
   corner cases and keeps its accuracy honest.

The full guide is in [DOCS.md](sensorgym/DOCS.md). It is also on the app's *Documentation* tab in Home Assistant.

## How it learns

SensorGym grew out of the calibration bench of a radar presence sensor, and carries over what that bench
learned the hard way:

- **Split by time, not by sample.**
  - A score only counts on time the model never saw: train and test are split by half hour, and every state
    is held out at least once.
  - Splitting sample by sample would test on minutes it trained on, and report accuracy it will never reach.
- **Sealed answers.** The daily random question is never trained on, nor is anything within 15 minutes
  either side of it. It measures accuracy on moments nobody picked.
- **Label edges teach nothing.** Nobody knows the exact second a room emptied, so the first and last
  10 seconds of every label are left out.
- **People over guesses.** A person's labels count fully. A system's suggestions count half.
- **A person decides when to train.** Training never runs unattended, and a worse model never replaces a better one.

Under the hood:
- It samples the hints every few seconds (2 s by default) into SQLite.
- A window of the last couple of minutes becomes numbers: values, one-hot states, time since each hint changed,
  time of day.
- A linear model and [LightGBM](https://lightgbm.readthedocs.io) learn from summaries of the window; a small
  PyTorch CNN and GRU from the window itself.

## Standalone

On any Docker host that can reach Home Assistant and an MQTT broker:

1. Set `HA_URL` and `MQTT_HOST` in [docker-compose.yml](docker-compose.yml).
2. Put `HA_TOKEN` and the MQTT login in a `.env` file next to it:

   ```sh
   HA_TOKEN=a-long-lived-access-token-from-your-home-assistant-profile
   MQTT_USER=sensorgym
   MQTT_PASSWORD=...
   ```

3. Start it:

   ```sh
   docker compose up -d
   ```

4. Open http://localhost:8099.

The options in [DOCS.md](sensorgym/DOCS.md#options) are environment variables here (`HISTORY_DAYS`, `KEEP_DAYS`,
`NOTIFY_QUESTIONS`, `LOG_LEVEL`). The page has no login of its own: keep the port on a trusted network.

## Try it without Home Assistant

Demo mode plays a made-up living room, with ten days of history to label:

```sh
docker run --rm -p 8099:8099 -e DEMO=1 ghcr.io/mrnomnom/sensorgym:latest
```

Then open http://localhost:8099.

## FAQ

**How much labelling does it need?**
Each state needs at least two separate stretches, half an hour or more apart (a setting on each sensor):
one of them is held out for testing. A handful of 30–60 minute stretches per state, on different days, is a good start. Labels
spanning different situations matter more than more of the same.

**How much disk does it use?**
- About 3 MB a day per hint at the default 2-second sampling (15 MB a day for a sensor with five hints).
- Unlabelled samples older than 14 days are dropped, and labelled time is kept.
- The data is part of Home Assistant's backups.

**How long does training take?**
- Under a minute for a few hours of labels on a desktop machine.
- Longer on a Raspberry Pi.
- It runs in the background, and the running model keeps answering meanwhile.

**Why MQTT?**
- MQTT discovery gives each smart sensor a real entity and device with no custom integration to install.
- It also lets SensorGym run anywhere, not only as a Home Assistant app.
- Without a broker it still learns, and shows its answers on its own page.

**Can a smart sensor use another smart sensor as a hint?** Yes, it's an entity like any other.

## Contributing

Issues and pull requests are welcome. [CONTRIBUTING.md](CONTRIBUTING.md) explains how to run it from source, the
tests, and how releases are made. Report security problems as described in [SECURITY.md](SECURITY.md).

## Licence

[MIT](LICENSE)
