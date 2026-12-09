# Contributing

Thanks for helping. Bug reports with the app's log, and ideas with a concrete use case, are as welcome as code.

## Run it from source

The quickest loop is demo mode: a made-up living room with ten days of history, no Home Assistant needed. It builds
the image from this checkout, the way a release is built, so a broken image shows up here first:

```sh
docker compose --profile dev up --build demo
```

Open http://localhost:8199. A rebuild after a change takes seconds: only the code layer is rebuilt.

To try it on your own Home Assistant, put `HA_URL` and `HA_TOKEN` (a long-lived access token) in `.env`, then:

```sh
docker compose --profile dev up --build local
```

It has no MQTT, so it never clashes with the sensors your installed SensorGym publishes, and it keeps its own data in
`./data`.

## Layout

| Path | What |
|---|---|
| `repository.yaml` | the Home Assistant app repository |
| `sensorgym/config.yaml`, `Dockerfile`, `translations/` | the app: options, image, store page |
| `sensorgym/gym/main.py` | settings, the sampling loop, MQTT publishing, questions and notifications |
| `sensorgym/gym/features.py` | hint states as numbers, windows |
| `sensorgym/gym/train.py`, `cnn.py` | the time-split, training, scoring and deployment rules |
| `sensorgym/gym/questions.py` | the daily sealed and unsure questions |
| `sensorgym/gym/history.py` | loading the recorder's history, the timeline |
| `sensorgym/gym/store.py` | SQLite |
| `sensorgym/gym/server.py`, `web/` | the JSON API and the page |
| `sensorgym/gym/demo.py` | the demo room |
| `tests/` | pytest |

## Tests

Run them in the image, which has OpenMP (`docker build -t sensorgym:dev sensorgym` first):

```sh
docker run --rm -v "$PWD/tests:/app/tests" -v "$PWD/sensorgym/gym:/app/gym" -e TZ=Europe/Vilnius sensorgym:dev sh -c "pip install -q pytest && python -m pytest -q tests"
```

```sh
node --check sensorgym/gym/web/app.js
```

CI runs both, the Home Assistant app linter, and a Docker build.

## Ground rules

These are what make its numbers trustworthy. Changes that touch them need a good reason in the pull request.

- **Splits:** train and test are split by half hour, never sample by sample.
- **Sealed answers:** they are never trained on, nor anything within 15 minutes of them.
- **Going live:** a new model goes live only when it is at least as good as the running one, on the same held-out windows.
- **Training:** it runs when a person asks for it.

## Releasing

1. Update `version` in `sensorgym/config.yaml` and add the version to the top of `sensorgym/CHANGELOG.md`.
2. Merge to `main`, then tag and push:

   ```sh
   git tag v1.2.3
   ```

   ```sh
   git push origin v1.2.3
   ```

3. The *Build* workflow builds amd64 and aarch64 natively and publishes `ghcr.io/mrnomnom/sensorgym:1.2.3` and
   `:latest`. Home Assistant offers the update once `main` has the new version. Users who refresh in the few
   minutes before the image is ready get a failed pull, so tag right after merging.
4. Make a GitHub release from the tag with the changelog entry.
