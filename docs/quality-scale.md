# Home Assistant integration quality assessment

This is SSM’s internal assessment for the 1.4 release candidate. The official integration quality scale is for Home Assistant Core integrations. A custom integration can use its rules as a guide. SSM uses repository documentation in place of a Core `quality_scale.yaml`. The table uses the [54 official rule identifiers](https://contributors.home-assistant.io/core/quality-scale/rules/) and applies custom integration guidance where it differs.

**PASS** means the candidate satisfies the rule. **PARTIAL** means some requirements or validation remain. **FAIL** means an applicable requirement is unmet. **NOT VERIFIED** means the evidence is insufficient. **NOT APPLICABLE** indicates the feature or need is absent. “Before” refers to 1.3.0 source.

| Tier | Applicable | Passed | Failed | Partial | Not verified | Exempt |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Bronze | 15 | 15 | 0 | 0 | 0 | 5 |
| Silver | 8 | 8 | 0 | 0 | 0 | 2 |
| Gold | 14 | 14 | 0 | 0 | 0 | 7 |
| Platinum | 3 | 3 | 0 | 0 | 0 | 0 |

## Bronze

| Rule | Before | Candidate | Evidence or reason |
| --- | --- | --- | --- |
| `action-setup` | NOT APPLICABLE | NOT APPLICABLE | SSM exposes data and no integration actions. |
| `appropriate-polling` | PARTIAL | PASS | Source cadence in `const.py` and `coordinator.py`. Poll cadence test measures requests and unchanged states. |
| `brands` | PARTIAL | PASS | Custom `brand/` includes the existing SSM data provider artwork as transparent PNGs. The package validator checks the image sizes and format. |
| `common-modules` | FAIL | PASS | Coordinator lives in `coordinator.py`. The one platform has one reusable entity in `sensor.py`. |
| `config-flow` | PASS | PASS | UI-only setup, selectors and field descriptions. Tests exercise station-only, UV-only and mixed setup. |
| `config-flow-test-coverage` | FAIL | PASS | `test_config_flow.py` exercises creation, validation and recovery, translation keys, options compatibility, reconfiguration, and concurrent duplicate checks. Coverage reports 100% of the flow with branches. |
| `dependency-transparency` | NOT APPLICABLE | NOT APPLICABLE | Empty runtime requirements. aiohttp and schema validation come from the host. |
| `docs-actions` | NOT APPLICABLE | NOT APPLICABLE | The integration has no custom actions. |
| `docs-conditions` | NOT APPLICABLE | NOT APPLICABLE | The integration has no custom conditions. |
| `docs-high-level-description` | PASS | PASS | README links the authority and distinguishes measurement, forecast and estimate. |
| `docs-installation-instructions` | PARTIAL | PASS | README covers Marketplace, HACS, manual installation and version requirements. |
| `docs-removal-instructions` | FAIL | PASS | README covers entry deletion, uninstall and recorder history. |
| `docs-triggers` | NOT APPLICABLE | NOT APPLICABLE | The integration has no custom triggers. |
| `entity-event-setup` | NOT VERIFIED | PASS | CoordinatorEntity attaches and detaches listeners on Home Assistant lifecycle hooks. Repeated unload tests assert released listeners and preserved shared sessions. |
| `entity-unique-id` | PASS | PASS | All three existing `entry_id` suffixes survive reload in the registry tests. |
| `has-entity-name` | PASS | PASS | Sensor names use `has_entity_name`, translated descriptions and the service’s device name. IDs have stable suggested object IDs. |
| `runtime-data` | FAIL | PASS | Typed `ConfigEntry[SSMCoordinator]` stores the coordinator in `entry.runtime_data`. |
| `test-before-configure` | FAIL | PASS | Flow validates selected data feeds before creating an entry. Tests distinguish unknown station, empty history, connection failures and successful retry. |
| `test-before-setup` | FAIL | PASS | First refresh precedes forwarding. A fully failed entry retries. A successful independent feed can keep setup viable. Test covers both outcomes. |
| `unique-config-entry` | FAIL | PASS | Station/location pair used for duplicate detection across old UUID and modern entries. Skin sensitivity is a preference. |

## Silver

| Rule | Before | Candidate | Evidence or reason |
| --- | --- | --- | --- |
| `action-exceptions` | NOT APPLICABLE | NOT APPLICABLE | No custom actions. |
| `config-entry-unloading` | PARTIAL | PASS | Platform unload, coordinator listener cleanup and repeated reload tested against real Core. |
| `docs-configuration-parameters` | PARTIAL | PASS | Every editable selector and the outcome of a change are in the README. |
| `docs-installation-parameters` | PARTIAL | PASS | README explains all setup inputs, including the optional estimate and prerequisites. |
| `entity-unavailable` | PARTIAL | PASS | Per-source errors and stale data affect their own entities. A genuine zero remains available. Test covers independent outages and recovery. |
| `integration-owner` | PASS | PASS | `@ebertek` is the manifest code owner and maintains this public project. |
| `log-when-unavailable` | FAIL | PASS | Partial outages and recoveries log on transitions. Core logs a total outage. Tests assert a repeated radiation failure produces one source warning. |
| `parallel-updates` | FAIL | PASS | `PARALLEL_UPDATES = 0` for the coordinator-backed read-only sensor platform. |
| `reauthentication-flow` | NOT APPLICABLE | NOT APPLICABLE | Public service with no accounts or credentials. |
| `test-coverage` | FAIL | PASS | 100% line and branch coverage of every integration module in local Core 2026.12.0 tests. |

## Gold

| Rule | Before | Candidate | Evidence or reason |
| --- | --- | --- | --- |
| `devices` | PARTIAL | PASS | The existing registry identifier groups the measurements into the same SSM service device. Service entry type and manufacturer information are supplied. |
| `diagnostics` | FAIL | PASS | Allowlisted source status and freshness. A regression test asserts identifiers, labels, coordinates and private fields are absent. |
| `discovery` | NOT APPLICABLE | NOT APPLICABLE | Public station/forecast selection has no local devices to discover. |
| `discovery-update-info` | NOT APPLICABLE | NOT APPLICABLE | No discovery or changeable local device address. |
| `docs-data-update` | FAIL | PASS | README and upstream contract document source cadence, timestamps, cache and schedules. |
| `docs-examples` | FAIL | PASS | README gives a dashboard YAML example and a numeric state trigger example. |
| `docs-known-limitations` | PARTIAL | PASS | Source outages, clear-sky forecast, estimates, timezones and qualitative results documented. |
| `docs-supported-devices` | PARTIAL | PASS | Supported public sources and geographic coverage are listed. Hardware and international forecasts are identified as outside scope. |
| `docs-supported-functions` | PARTIAL | PASS | All three sensors, units, freshness and user actions documented. |
| `docs-troubleshooting` | FAIL | PASS | README explains empty/stale stations, missing forecasts, retries and diagnostics. |
| `docs-use-cases` | PARTIAL | PASS | README explains charting, forecast badges and reminders. |
| `dynamic-devices` | NOT APPLICABLE | NOT APPLICABLE | Each service entry is explicitly selected. SSM does not manage a device inventory. |
| `entity-category` | NOT APPLICABLE | NOT APPLICABLE | All three entities are primary readings. Diagnostics are downloadable and have no entity. |
| `entity-device-class` | PARTIAL | PASS | Duration uses the duration class. Core has no class for ambient gamma dose rate or unitless UV index. |
| `entity-disabled-by-default` | NOT APPLICABLE | NOT APPLICABLE | Only primary sensors requested by the user’s selected sources are added. |
| `entity-translations` | PARTIAL | PASS | Declarative translation keys use the custom integration’s English, Swedish and Hungarian locale files. Package validator checks all files agree. |
| `exception-translations` | FAIL | PASS | Flow errors and Home Assistant setup/refresh exceptions have localized messages. Internal diagnostic codes omit payloads. |
| `icon-translations` | FAIL | PASS | Static entity icons in `icons.json` and the established UV band icons for forecast values. |
| `reconfiguration-flow` | PARTIAL | PASS | **Reconfigure** updates source settings in place, including removal and normalization of legacy option overrides. Tests retain the entry and registry IDs. |
| `repair-issues` | NOT APPLICABLE | NOT APPLICABLE | Routine service outages should retry. Persistently empty stations are handled through the source chooser and diagnostics. No account, external agent or device needs repair. |
| `stale-devices` | NOT APPLICABLE | NOT APPLICABLE | SSM has no discovered hardware. Keeping the selected service association preserves history during an outage. |

## Platinum

| Rule | Before | Candidate | Evidence or reason |
| --- | --- | --- | --- |
| `async-dependency` | PASS | PASS | Provider I/O is asynchronous aiohttp with bounded streaming. Runtime has no integration-installed dependencies. |
| `inject-websession` | PASS | PASS | SSMClient accepts the Home Assistant-owned session. Test asserts unloading leaves it open. |
| `strict-typing` | FAIL | PASS | Strict mypy configuration covers integration and validation tools. Models contain typed source and sensor data. |
