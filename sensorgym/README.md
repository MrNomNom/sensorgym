# SensorGym

Smart sensors that learn from your Home Assistant entities, and say how sure and how accurate they are.

Make a smart sensor such as `sensor.living_room_occupancy` and pick the entities that hint at it. Then label a few
stretches of its history on a timeline. SensorGym trains a model and publishes the answer back over MQTT, with
its confidence and its accuracy on time it never learned from.

Needs the Mosquitto broker app and the MQTT integration. See the Documentation tab after installing.
