# Changelog

## 0.0.7-alpha

- *Help*: a page explaining each model (Linear, Trees, CNN, Sequence, Auto) with a drawing of what it looks at.
  Linked at the top right and from the Model choice in a sensor's settings.

## 0.0.6-alpha

- Timeline and questions: hovering a number hint shows its value at that moment.

## 0.0.5-alpha

- Questions show the hints around the moment as a timeline strip, with what came after it greyed out. The
  changes as text are still there, folded under it.

## 0.0.4-alpha

- Training shows a progress bar while it runs, and each model's score in a table.
- *Models*: delete any model but the running one.
- Timeline: zoom in and out with + and −, down to 15 minutes.
- A sensor's page has a link back to all sensors.

## 0.0.3-alpha

- Every training keeps each model it made. *Run this* under *Models* switches a sensor to any of them.

## 0.0.2-alpha

- Several kinds of model: Linear, Trees, CNN and Sequence (GRU). Each sensor picks one under *Model*, or *Auto*
  (the default) trains every one that can and keeps the simplest that does best on held-out time. Every
  model's score is shown after training.

## 0.0.1-alpha

First public release, an early alpha.

- Smart sensors with any states, learning from any Home Assistant entities as hints.
- History: a new sensor loads its hints' last days from the recorder; label them on a timeline.
- Training: LightGBM trees, and a small CNN when it is clearly better, scored on held-out time; a new model goes
  live only when it is at least as good as the running one.
- Questions: one sealed random question a day for an honest accuracy, and up to two where it was unsure, with a
  Home Assistant notification while any are open.
- MQTT discovery: `sensor.<id>` with confidence, probabilities, accuracy and availability.
- Options: history to load, how long to keep unlabelled samples, notifications, log level.
- Demo mode (`DEMO=1`) to try it without Home Assistant.
- Each smart sensor has its own timing, under *Timing* when you edit it: how long the test blocks are (30 min by
  default), how much of each label's start and end is left out (10 s) and when *It is … now* stops by itself
  (30 min). Shorter test blocks let you train on labels from one evening.
