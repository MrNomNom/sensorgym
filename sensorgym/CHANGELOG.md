# Changelog

## 1.0.0

First public release.

- Smart sensors with any states, learning from any Home Assistant entities as hints.
- History: a new sensor loads its hints' last days from the recorder; label them on a timeline.
- Training: LightGBM trees, and a small CNN when it is clearly better, scored on held-out time; a new model goes
  live only when it is at least as good as the running one.
- Questions: one sealed random question a day for an honest accuracy, and up to two where it was unsure, with a
  Home Assistant notification while any are open.
- MQTT discovery: `sensor.<id>` with confidence, probabilities, accuracy and availability.
- Options: history to load, how long to keep unlabelled samples, notifications, log level.
- Demo mode (`DEMO=1`) to try it without Home Assistant.
