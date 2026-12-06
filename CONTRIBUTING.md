# Contributing to SSM

Use a branch and open a pull request. Include an anonymized reproduction for bugs and avoid sharing config entries, coordinates, authentication data, or full Home Assistant logs. Downloadable SSM diagnostics are designed for sharing after review.

## Development

Use Python 3.14 and install the pinned tools with the Home Assistant version you want to test. The tests boot the exact installed Home Assistant Core’s service, config-flow and registry code in a temporary directory. They use `pytest-asyncio` and an asynchronous HTTP transport double. Each test can run with network sockets blocked. The separately published pytest-homeassistant-custom-component fixture package currently pins an older Core and uses removed Core internals.

```sh
python3.14 -m venv .venv
. .venv/bin/activate
python -m pip install --upgrade pip
HA_VERSION=2026.12.0
python -m pip install -r requirements-test.txt "homeassistant==$HA_VERSION"
ruff check .
ruff format --check .
mypy
yamllint --strict .github
npx --yes markdownlint-cli2@0.24.2 '**/*.md'
python -m scripts.validate_package
python -m pytest --cov=custom_components/ssm --cov-report=term-missing --cov-fail-under=96
pip-audit --progress-spinner off
zizmor --offline .github/workflows
gitleaks git --redact
```

CI exercises the declared minimum release, latest stable release, and a recorded deployment baseline. It de-duplicates versions and checks a published beta or a development build separately via PyPI or the published Home Assistant container. Update the deployment version in the workflow when changing the validation target. Current stable Core is used for static typing and dependency auditing.

To make a few read-only requests to the real SSM services:

```sh
python -m scripts.validate_live --live
python -m scripts.validate_live --live --station 1279 --location sverige-goteborg
```

The live check defaults to the public Sala gamma station and Stockholm UV forecast. It validates station metadata, raw response contracts, timestamps, unit conversions, and both sun-time calculators where supported. Select a station with a recent observation from the public map. The tests and normal PR jobs never run this live check.

## Release

1. Confirm the PR’s tests and coverage, package checks, dependency and workflow scans, Gitleaks, Hassfest, and HACS checks. Run the separate live check and smoke-test the release tree against the target Home Assistant image before rollout.
2. Update the manifest version in the release changes, and update the minimum Home Assistant version in `hacs.json` if needed. Run `python -m scripts.validate_package --tag v1.4.0`, substituting the intended tag.
3. After approval, tag the exact reviewed commit and publish a GitHub Release. Describe any changed readings, units, configuration behavior, and exclusions from historical comparability. Marketplace and HACS install the integration folder from the release tree. No additional zip is required.
4. Confirm the version is offered by the distribution UI. Create a separate deployment approval for a production instance, then follow the [deployment runbook](docs/deployment.md).

Keep substantial operational and upstream changes reflected in [the contract](docs/upstream.md) and [the quality matrix](docs/quality-scale.md).
