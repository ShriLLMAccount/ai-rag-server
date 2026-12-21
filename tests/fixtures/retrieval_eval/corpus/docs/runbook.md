# Operations runbook

## Restarting the worker

Stop the worker with `systemctl stop fleetdesk-worker`, wait until in-flight jobs finish, then start it again.

## Dead-letter queue

Jobs that fail more than the configured retry limit are moved to the dead-letter queue. Inspect them with
`fleetctl queue dead-letter list`. Never delete the dead-letter queue without exporting it first.

## Rotating logs

Logs rotate nightly. Keep seven days of history on the application host.
