# Swedish Radiation Safety Authority for Home Assistant

SSM brings three public environmental data feeds from Strålsäkerhetsmyndigheten into Home Assistant. Use it to chart ambient gamma dose rate, display the hourly clear-sky UV forecast, or show the authority’s sun-exposure estimate. The integration is maintained independently of SSM and Home Assistant.

## Install

- **Home Assistant Marketplace (2026.11 and newer).** Open **Settings → Marketplace** and find **Swedish Radiation Safety Authority**. Install the integration. Restart Home Assistant when prompted, especially after an update.
- **HACS (older supported Home Assistant versions).** Open **HACS**, search for **Swedish Radiation Safety Authority**, and download it. If needed, add `ebertek/ssm` as a custom repository of type **Integration**. Restart when prompted.
- **Manual installation.** Download a published GitHub release. Copy its entire `custom_components/ssm` directory into your Home Assistant configuration directory under `custom_components`, then restart. Use a single installation method.

Version 1.4 supports Home Assistant 2026.3.0 and newer. SSM requires an internet connection and no account, token, or precise home coordinates.

[![Open SSM in Home Assistant](https://my.home-assistant.io/badges/hacs_repository.svg)](https://my.home-assistant.io/redirect/hacs_repository/?owner=ebertek&repository=ssm&category=Integration)

## Configure

Go to **Settings → Devices & services → Add integration** and select **Swedish Radiation Safety Authority**. Choose at least one source.

| Setting | What to enter |
| --- | --- |
| Name | The display name of this SSM service. The default is **SSM**. |
| Gamma monitoring station | Select a station from the SSM map, or **None**. Pick a station with current data. |
| UV forecast location | Select a supported Swedish city or area, or **None**. |
| Skin sensitivity | Optional. Select an SSM skin sensitivity type if you want a sun-exposure estimate. This requires a UV location. |

Use **Reconfigure** on the integration entry to change the source selections or skin sensitivity. The same sensor IDs keep their history. Choose a separate entry if you want to keep histories for distinct station/location pairs. If you remove a source through Reconfigure, Home Assistant retains its registered sensor and history and marks the sensor unavailable.

The gamma selector covers the [SSM map’s Swedish stations](https://karttjanst.ssm.se/gammastationer). The map includes legacy instruments and stations with gaps. Select the separately listed **1279** for Bjuröklubb or **1280** for Gielas where a legacy instrument has stopped publishing. The UV selector lists 22 integrated Swedish forecast locations, including Stockholm, Göteborg, Malmö, Abisko, Gotland and Öland. See [the full station and location coverage](docs/upstream.md). Other locations on SSM’s international forecast page and physical gamma/UV devices are outside this integration’s coverage.

[![Add the SSM integration](https://my.home-assistant.io/badges/config_flow_start.svg)](https://my.home-assistant.io/redirect/config_flow_start/?domain=ssm)

## Sensors

| Default sensor ID | Reading | Updates and freshness |
| --- | --- | --- |
| `sensor.ssm_radiation_level` | Ambient gamma dose **rate** in **nSv/h**, rounded to the nearest whole nSv/h. | Checks every 30 minutes. SSM provides hourly measurements. The latest valid measurement within four hours is used. `last_updated` is the observation timestamp in UTC. The minimum, maximum and average attributes summarize that four-hour window. |
| `sensor.ssm_uv_index` | Unitless clear-sky UV index forecast for the current Swedish local hour. | Refreshes the daily CAMS forecast from SSM every three hours, on offset changes and after missing data. Selects the current hour on each 15-minute coordinator tick. `last_updated` is SSM’s forecast collection time and `forecast_hour` is the selected slot, both in UTC. Zero is a valid forecast. |
| `sensor.ssm_min_soltid` | SSM’s direct-sun exposure estimate in **minutes** for the selected skin sensitivity. | Uses the historical location and hour model when available. The fixed rounded forecast UV calculation is used for UV-only locations and when the historical estimate fails. Both sets of shade attributes are available when their respective estimate succeeds. `last_updated` is the UTC hour the result applies to. |

SSM shows **Rest of day** when the estimated end time would extend past 18:00 local time. The minutes sensor then has no numeric value and exposes `rest_of_day: true`. This produces a gap in its numeric statistics. The dashboard example displays the SSM wording. Durations can also be capped by SSM. The exposure estimate is informational and cannot guarantee safe sun exposure. Clear-sky UV may differ from actual conditions, especially with clouds, reflective surroundings or altitudes different from the model. [How Min soltid works](https://www.stralsakerhetsmyndigheten.se/omraden/sol-och-solarier/rad-och-rekommendationer/berakna-min-soltid/sa-fungerar-min-soltid/)

All three sensors use the measurement state class and their existing recorder statistics units. Recorder excludes bulky forecast and changing timestamp attributes from history. The integration exposes environmental data and does not provide alarms or emergency alerts.

### Dashboard example

```yaml
type: vertical-stack
cards:
  - type: entities
    title: SSM environmental data
    entities:
      - sensor.ssm_radiation_level
      - sensor.ssm_uv_index
  - type: markdown
    entity_id: sensor.ssm_min_soltid
    content: |-
      {% set entity = config.entity_id -%}
      **Sun exposure estimate** · {% if is_state(entity, 'unavailable') %}Unavailable
      {%- elif state_attr(entity, 'rest_of_day') is true %}Rest of day
      {%- elif has_value(entity) %}{{ states(entity, with_unit=true) }}
      {%- else %}Unknown
      {%- endif %}
```

For a UV badge or reminder, use a numeric-state trigger on `sensor.ssm_uv_index`, for example `above: 2.9`. For a renamed sensor or a second SSM entry, substitute its entity ID in the card.

## Troubleshooting

- If gamma is unavailable, check the selected station’s last observation on the SSM map. Reconfigure to an active station if necessary. A station change continues the same Home Assistant time series.
- If UV is unavailable, check SSM’s clear-sky forecast for the selected region. A missing current hour or forecast older than 48 hours makes the UV sensor unavailable. Gamma and historical sun time can continue independently.
- If every selected source is down on startup, Home Assistant retries setup. Once running, it retries at the next applicable update without a restart.
- For support, use **Download diagnostics** on the integration entry. It reports source status and freshness and omits the entry identifiers, selections, coordinates and raw responses. Review logs before sharing them.
- To remove SSM, delete its entry under **Settings → Devices & services**. Uninstall the repository from Marketplace or HACS, or remove the manually installed `custom_components/ssm` directory. Restart to unload the package. Consult Home Assistant’s recorder settings separately if you want to purge recorded data.

## Upgrade notes

Upgrade in place. Version 1.4 reads the version 1.1 entry schema and legacy options directly. It keeps existing entity IDs, device associations, custom names, disabled settings, units, and state classes. It replaces the former options dialog with **Reconfigure**. There is no on-upgrade database or registry migration.

The exposure sensor can now show `unknown` when the source reports **rest of day**. Older versions could put an internal SSM value in the time series for that case. Existing statistics are retained. The timestamp attributes now describe the source time or applicable hour, so a successful fetch of identical data does not advance them.

If you are upgrading directly from a release before 1.3.0, Home Assistant may still have the older statistics unit labels `UV` or `minutes`. Check **Developer tools → Statistics** after upgrading. If Home Assistant prompts for a unit correction and the old series uses those legacy labels, select the current label without rescaling its values. Both releases use the same numerical scale for these two sensors.

See [development and release instructions](CONTRIBUTING.md), the [upstream contract](docs/upstream.md), and the [internal quality assessment](docs/quality-scale.md).

## Attribution and license

Data comes from [Strålsäkerhetsmyndigheten](https://www.stralsakerhetsmyndigheten.se/). SSM’s clear-sky UV forecasts are based on Copernicus Atmosphere Monitoring Service (CAMS) data. The source code is covered by the [Apache 2.0 license](LICENSE). The SSM shield and wordmark identify the data provider and belong to Strålsäkerhetsmyndigheten. Upstream data and artwork remain subject to their own terms.
