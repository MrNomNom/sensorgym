# Security

Please report security problems privately, through GitHub's
[private vulnerability reporting](https://github.com/MrNomNom/sensorgym/security/advisories/new), not in a public issue.
You will get an answer within a week.

What SensorGym can reach:
- **As a Home Assistant app:**
  - It reads states and history through the Supervisor with `homeassistant_api`, publishes to MQTT, and creates its
    own notification.
  - Its page is served only through ingress, so only signed-in Home Assistant users reach it.
- **Standalone:**
  - It uses the long-lived access token you give it.
  - Its page has **no login**, so keep the port on a trusted network or behind an authenticating proxy.
