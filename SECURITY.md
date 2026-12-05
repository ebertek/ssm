# Security

Run the latest SSM release and a currently maintained Home Assistant release for security updates. Home Assistant owns the runtime HTTP session and all its dependencies. SSM has no integration-specific runtime requirements.

Report potential vulnerabilities using the repository’s private GitHub vulnerability reporting if available, or through a private channel with the maintainer. Avoid posting exploitable details, credentials, private coordinates or household configuration in a public issue.

Requests are sent over validated HTTPS to the fixed, public SSM hosts. Input selects an allowlisted station, forecast place and skin type. The calculator receives public place coordinates only where required by SSM. This project sends no telemetry. Diagnostics use an explicit report schema and omit personal configuration and returned response content.
