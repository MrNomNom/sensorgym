# SensorGym

SensorGym makes **smart sensors** that learn from the entities you already have.

- **Hints:** for each smart sensor you choose the states it can be, and the Home Assistant entities that hint at it.
- **Labels:** you show it a few stretches of time in each state.
- **Answer:** it learns how the hints combine, and publishes its answer back to Home Assistant as `sensor.<id>`,
  with how sure it is and how accurate it has been.

## Before you start

- **MQTT:** set up the **Mosquitto broker** app and the **MQTT** integration. SensorGym publishes its sensors with MQTT
  discovery and finds the broker by itself. Without a broker it still learns, but its answers stay on its own page.
- **Recorder:** keep the recorder on, which it is by default. A new smart sensor loads its hints' history from it, so
  you can label the past instead of waiting for new data.

## Make a smart sensor

Open **SensorGym** from the sidebar and press **New smart sensor**.

| Field | What to put |
|---|---|
| Name | what it is, e.g. *Living room occupancy* |
| Entity id | becomes `sensor.<id>`, e.g. `living_room_occupancy` |
| States | what it can be, comma separated: `empty, occupied`, or `empty, still, moving`, or `idle, washing, done` |
| Sample every | how often it reads the hints, 2 s by default. Longer is fine for slow things (laundry, heating) |
| Look back | how much recent time it looks at for one answer, 120 s by default. A motion sensor that fired 90 s ago still counts |
| Hints | the entities it learns from |
| Model | what it learns with: *Auto* by default; see [Models](#models) |
| Timing | under *Timing*: **test blocks** (30 min), the stretches of time held out to test on; **label edges left out** (10 s); and after how long **teaching stops** by itself (30 min) |

### Choosing hints

Pick everything that changes when the state does, and a few things that might.
- **Good hints:** motion and presence sensors, door and window contacts, media players, power plugs, lights, CO₂ and
  humidity, phones' Wi-Fi or Bluetooth presence, other smart sensors.
- **Unhelpful hints:** they don't hurt much, since the model learns to ignore them. They do cost disk and make the
  timeline busier.

Numbers (power, CO₂) are used as numbers. Anything else (on/off, playing/idle, home/not_home) is used as states.

SensorGym also uses, for every hint, **how long ago it last changed**, and the **time of day**. So "the motion
sensor fired 40 seconds ago" and "it's 3 am" both count.

## Teach it

### Label the past on the timeline

When a smart sensor is made, it loads the last 10 days of its hints from the recorder (the *History to load* option).
Press **Label past time on the timeline**:

- Each hint is a strip: coloured bands for states, a line for numbers. Your labels are on top.
- Move with **‹ ›**, and zoom with **1 h / 6 h / 24 h**.
- **Drag** across a stretch you remember, then press the state it was in.
- Click a label to delete it.

Good labels:

- **Each state at several different times**, at least two of them a test block (half an hour by default) or more
  apart. One of those times is held back to test on, and training refuses to start without that. Shorter test
  blocks, under the sensor's *Timing*, need less labelling, but the score then says less about other days.
- **Variety beats quantity.** An evening reading in silence teaches more than a third evening in front of the TV.
- **Only what you are sure of.** Leave out the stretch around someone arriving: the first and last 10 seconds of
  every label are ignored anyway (*label edges left out*).
- Labels that overlap and disagree cancel each other out.

### Teach it now

Press **It is … now** and keep it that way. Press **Stop teaching** when it stops being true (it stops by itself after
30 minutes, or what *teaching stops after* says). Or say what *the last N minutes* were.

### Train

Press **Train now**. It takes from a few seconds to a few minutes, and the log shows the progress.

- **Model:** it trains the sensor's model, or with *Auto* every one that can, and lists each one's score.
- **Scores:** models are scored on the held-out time they never saw, shown in the **Found** table: for each true
  state, how often it was recognised and what it was mistaken for.
- **Going live:** the new model goes live only if it does at least as well as the running one on the same
  held-out time. Otherwise the running one stays, and the new one is listed under *Models* as *did worse*.

### Models

Each sensor picks one under *Model* when you edit it:

| Model | Learns | Good for |
|---|---|---|
| **Auto** (default) | every model below that can train, scored on the same held-out time | not knowing which suits. It keeps the simplest one unless a more complex one is clearly better (2 points or more) |
| **Linear** | how much each hint adds to each state | few labels; hints that simply add up (motion, TV, power); days unlike the ones it saw |
| **Trees** | thresholds and combinations of the window's summaries (gradient-boosted trees, LightGBM) | most sensors: power above 50 W while the TV plays, a door then no motion |
| **CNN** | shapes in time anywhere in the look back (a small convolutional network) | a burst of motion followed by quiet; a power spike pattern. Needs 200 windows or more |
| **Sequence (GRU)** | the look back read in order (a small recurrent network) | things that happen in phases: a wash cycle, a cooking routine, a bedtime routine. Needs 200 windows or more |

The networks need at least 200 windows of labels to learn from, and the CNN a look back of 16 samples or more.
*Auto* skips the GRU when the look back is over 300 samples, since it trains slowly; pick it to use it anyway.
Trying every model takes longer, on a Raspberry Pi especially: pick one once you know what suits a sensor.

Every training keeps each model it made. Under *Models* on the sensor's page, **Run this** switches the sensor to
any of them, for example a CNN that scored a point lower but reacts better in your room. ★ marks the one training
picked. The next training compares itself with whichever one is running.

Train again whenever you add labels. If you change a sensor's hints, states or timing, it stops answering until you
train again, since the old model no longer fits.

## Questions

A few times a day a smart sensor asks what was happening at a moment, and shows you the hints around it:

- **One random moment a day, sealed.** Its answer is never learned from, nor is anything 15 minutes either side
  of it. It only checks the sensor, and that's the `checked_accuracy`: how often it is right on moments
  nobody picked.
- **Up to two moments where it was unsure:** low confidence, or flipping back and forth. These answers teach it.

The sensor's own guess is shown only the next day, so your answer is your own. Unanswered questions lapse at
midnight. Answer *Can't tell* when you don't know: it is not counted.

While questions are open, SensorGym shows a Home Assistant notification (the *Notify about questions* option).

## In Home Assistant

Each smart sensor is an entity `sensor.<id>` on its own device. Its state is one of your states, and it is
*unavailable* when it cannot answer: not trained yet, settings changed since training, the hints stopped
coming, or SensorGym is stopped.

| Attribute | Means |
|---|---|
| `confidence` | how sure the current answer is, 0–1 |
| `probabilities` | every state's probability |
| `accuracy` | the running model's accuracy on held-out time it never learned from |
| `checked_accuracy`, `checked_answers` | how often it was right on the daily sealed question, and on how many |
| `model` | which model (linear, trees, cnn or gru) and its version |
| `teaching` | the state being taught right now, if any |
| `retrain` | why it needs training again, if it does |
| `open_questions` | questions waiting for an answer today |

### Automation examples

Lights off when the room has been empty for 5 minutes, and only when the sensor is sure:

```yaml
automation:
  - alias: Living room lights off when empty
    triggers:
      - trigger: state
        entity_id: sensor.living_room_occupancy
        to: empty
        for: "00:05:00"
    conditions:
      - condition: template
        value_template: "{{ state_attr('sensor.living_room_occupancy', 'confidence') | float(0) > 0.8 }}"
    actions:
      - action: light.turn_off
        target:
          area_id: living_room
```

A binary sensor for dashboards or other integrations that expect on/off:

```yaml
template:
  - binary_sensor:
      - name: Living room occupied
        device_class: occupancy
        state: "{{ is_state('sensor.living_room_occupancy', 'occupied') }}"
        availability: "{{ has_value('sensor.living_room_occupancy') }}"
```

## Options

| Option | Default | What it does |
|---|---|---|
| `history_days` | 10 | Days of the hints' history a new smart sensor loads from the recorder. The recorder itself keeps 10 days unless `purge_keep_days` says otherwise. |
| `keep_days` | 14 | Days to keep samples nobody has labelled. Labelled time is kept for good. |
| `notify_questions` | true | Show a notification while a smart sensor has a question for you. |
| `log_level` | info | How much it writes to the app's log. |

## Data and privacy

Everything stays on your machine:
- Samples, labels and models are in the app's data folder, which is part of Home Assistant's backups.
- It reads states and history through Home Assistant's API, writes only to MQTT, and creates and dismisses its own
  notification. It does not control anything.

Disk use is about 3 MB a day per hint at 2 s sampling. Unlabelled samples go after `keep_days`.

To remove a smart sensor and everything it recorded and learned, press **Delete** on its page; its entity goes
too. Uninstalling the app removes its data folder.

## Troubleshooting

| You see | Do |
|---|---|
| *MQTT not set up* in the header | Install the Mosquitto broker app and the MQTT integration, then restart SensorGym. |
| *MQTT not connected* | Check the Mosquitto broker app is running, and read SensorGym's log. |
| Nothing on the timeline | The hints have no recorder history: check they are not excluded from the recorder. New samples appear as they come. |
| *teach “x” at two different times* | Label that state once more, at least a test block (half an hour by default) away from its other labels, or shorten the test blocks under the sensor's *Timing*. |
| *not enough labelled time yet* | Every state needs at least 20 windows (40 s at 2 s sampling) outside the label edges. |
| The entity is *unavailable* | Open its page: it says whether it needs training, or is waiting for a full window of hints. |
| Accuracy is high but it is often wrong | Look at `checked_accuracy`, and answer questions. Label the situations it gets wrong. |

Problems and ideas: https://github.com/MrNomNom/sensorgym/issues
