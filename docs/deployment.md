# SSM deployment and rollback

Use this runbook after the maintainer approves publishing the reviewed release and the owner approves the production update and Home Assistant restart. Record the reviewed full Git revision, source and target versions, Home Assistant version and image digest in the change record. The 1.4 series adds no runtime dependencies and reads the existing config-entry schema.

## Before the maintenance window

- Verify that the exact GitHub Release points to the reviewed revision. Set `SSM_RELEASE` to the approved tag, run `git rev-parse "$SSM_RELEASE^{commit}"`, and compare the result with the approved SHA. Confirm that the release tree has one `custom_components/ssm` directory and the package validation passed.
- Create a Home Assistant backup and store it privately with the credentials needed for recovery. Include the Home Assistant configuration and registries, recorder database if locally housed, and SSM package files. If the backup method omits custom integrations, archive that folder separately from the configuration volume. Validate that the backup is available and readable before proceeding. Never publish backup files or direct registry copies.
- Record the three entity IDs, the uniqueness and service device associations, current sensor values, observation/forecast times, units, and recorder statistics metadata. Use Home Assistant’s state and history UI and read-only registry tools. Record the health of the selected SSM station and the newest reading from the authority.
- A station returning no recent observations remains unavailable after upgrade. If necessary, obtain separate approval for a station change. Pick an active station with fresh data and agree on whether to continue the existing history under the new source or add a new entry.

## Update

1. In **Settings → Marketplace** or HACS, update the existing repository entry to the approved released version. Use the existing installation channel. Restart Home Assistant in the approved maintenance window to reload the Python files, translations, diagnostics and assets.
2. On supervised/container installs, check container health and startup logs. For Docker, use the actual container name in `docker inspect --format '{{.State.Health.Status}}' hass` and review SSM-specific output from `docker logs --since 20m hass`. A temporary healthy/unavailable combination can occur when an independent upstream feed is down.
3. In **Settings → Devices & services**, confirm SSM is loaded. Check IDs, settings, associations, and names through the entity registry, and confirm the three expected entities appear once. Check any dashboards, templates and automations found in the baseline. In **Developer tools → Statistics**, check the existing three statistic IDs still use the same units and have no new correction issue. Observe a subsequent update window.
4. Compare the three states with SSM, allowing for the documented poll intervals. Gamma should match the latest recent sample times 1,000 rounded to nSv/h, or remain unavailable if the selected station still has no recent readings. UV should match the local forecast hour, including zero. Sun time should match the documented location/index calculation and show unknown with a true `rest_of_day` attribute for the qualitative result.
5. Check for new SSM setup, blocking, deprecation and repair messages. Download diagnostics and check observation freshness and source status. For a station approved for replacement, confirm a fresh gamma value and its next poll in addition to the UV and sun-time checks.

Success requires a healthy restart, loaded entry, stable identities and statistics, no duplicate entities, agreement with upstream data, and no new SSM errors or blocking warnings. If production gamma is already unavailable, restoring it requires separate acceptance of a working station.

## Rollback

If startup, entity identities or values regress, reinstall the previous GitHub Release through Marketplace/HACS, or use the verified package backup if the UI is unavailable. Restart and re-run the baseline checks. Both versions use the same current entry schema. No registry editing is needed. If a separate reconfiguration was performed, revert that specific selection in the UI when appropriate under approval. Restore a full Home Assistant backup only when necessary and with approval, since restoring it affects other integrations.

Prefer an isolated smoke test for development builds. A temporary production install would require separate authorization and coordination with the repository’s update UI. Keep the approved current package backup and restore through the normal update channel so the installed files and advertised version agree.

## Reproduce the isolated smoke test

Run against the correct Home Assistant image from an isolated checkout with no production files mounted. The script starts Core, uses a temporary SQLite recorder, seeds representative 1.3.0 statistics, and adds a synthetic version 1.1 config entry. It checks live readings, compatible old and new statistics, registry identities, reload, and unload. It can reach the public SSM hosts and does not publish ports.

```sh
docker run --rm --network bridge --read-only --tmpfs /tmp \
  -v "$PWD:/work:ro" -w /work --entrypoint python \
  ghcr.io/home-assistant/home-assistant:2026.12.0 -m scripts.smoke_ha --live
```

Run `scripts/test_container.sh IMAGE` to exercise simulated failures and recovery against that same image with networking disabled. For local tests, see [Contributing](../CONTRIBUTING.md). The live smoke test uses public Sala and Stockholm. It needs a recent gamma observation and a UV forecast for the current Swedish local hour.
