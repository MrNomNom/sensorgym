# SensorGym

Self-learning smart sensors for Home Assistant. Pick existing entities as hints, teach the states you care
about, and SensorGym trains a model (LightGBM, or a small CNN when it is clearly better) and publishes it back
to Home Assistant over MQTT as `sensor.<id>`, with confidence and accuracy. How to use it: [DOCS.md](sensorgym/DOCS.md).

It carries over what the presence-goose calibration bench learned the hard way:

- A score only counts on time the model never saw: train and test are split by half hour, and every state is
  held out at least once.
- One question a day, at a random moment, is sealed: never learned from, nor 15 minutes either side of it.
  Its answers are the honest accuracy.
- A person's labels count fully, a system's suggestions half. The first and last 10 s of a label teach nothing.
- A new model goes live only when it is at least as good as the running one on the same held-out windows.
- Training runs when a person asks for it, not unattended.

## Install

**As a Home Assistant app.** While this repository is private, Home Assistant cannot fetch it: copy the
`sensorgym/` folder into the `/addons/` folder of Home Assistant (with the Samba or SSH app), then
*Settings → Apps → App store → ⋮ → Check for updates* and install SensorGym from *Local apps*. Once the
repository is public, add `https://github.com/MrNomNom/sensorgym` as an app repository instead.
It runs on amd64 and aarch64; the image is about 1.6 GB, most of it PyTorch.

**Standalone**, on any Docker host that reaches Home Assistant and an MQTT broker: set `HA_URL` and
`MQTT_HOST` in [docker-compose.yml](docker-compose.yml), put `HA_TOKEN` (a long-lived access token from
your Home Assistant profile) and the MQTT login in `.env`, then

```sh
docker compose up -d --build
```

and open http://localhost:8099. The page has no login of its own here: keep the port on a trusted network.

## Layout

| Path | What |
|---|---|
| `repository.yaml` | the Home Assistant app repository |
| `sensorgym/config.yaml`, `build.yaml`, `Dockerfile` | the app |
| `sensorgym/gym/` | the code: `main.py` sampling and publishing, `train.py` and `cnn.py` learning, `questions.py`, `history.py` (the recorder's past, the timeline), `store.py` (SQLite), `server.py` and `web/` the page |
| `tests/` | `python -m pytest -q tests` |

## Develop

Run the tests in the app's image (LightGBM needs OpenMP, which macOS lacks):

```sh
docker build -t sensorgym:dev sensorgym
```

```sh
docker run --rm -v "$PWD/tests:/app/tests" -v "$PWD/sensorgym/gym:/app/gym" sensorgym:dev sh -c "pip install -q pytest && python -m pytest -q tests"
```
