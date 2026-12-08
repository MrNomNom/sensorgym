# SensorGym

Make a smart sensor, pick the Home Assistant entities that hint at it, teach it what each
state looks like, and it shows up in Home Assistant as `sensor.<id>` with its confidence and accuracy.

## Needs

- The **Mosquitto broker** app and the **MQTT** integration. SensorGym publishes its sensors with MQTT
  discovery. Without a broker it still learns and shows its answers on its own page.

## Make a smart sensor

1. Open SensorGym from the sidebar and press **New smart sensor**.
2. Give it a name, the states it can be (for example `empty, still, moving`) and its hints: motion sensors,
   power plugs, media players, doors, CO₂, anything that changes when the state does. It samples them every
   2 s and looks at the last 120 s by default. When it is made, it loads the hints' last 10 days from
   Home Assistant's recorder.
3. **Label the past:** open *Label past time on the timeline*, drag across a stretch you remember (yesterday
   evening, last night) and say what it was. Hints the recorder leaves out have no history.
4. **Or teach now:** press *It is … now* and keep it that way for a few minutes, then stop. Or say what the last few
   minutes were. Teach every state at least twice, half an hour or more apart: one of those times is
   kept back to test on.
5. Press **Train now**. A new model goes live only when it does at least as well as the one running.

## What Home Assistant gets

`sensor.<id>` with one of your states, and the attributes:

| Attribute | Means |
|---|---|
| `confidence` | how sure the current answer is |
| `probabilities` | every state's probability |
| `accuracy` | the running model's accuracy on time it never learned from |
| `checked_accuracy`, `checked_answers` | how often it was right on the daily sealed question |
| `model` | trees or CNN, and its version |
| `teaching` | the state being taught right now |
| `open_questions` | questions waiting for an answer today |

## Questions

A few times a day it asks what was happening at a moment, with the hints around it: once at a random time,
and up to twice where it was unsure. Answers to the random one are never learned from: they say how good
the sensor really is. What the sensor said is shown the next day, so your answer is your own. A question
lapses at midnight. Use `open_questions` in an automation to get a notification.
