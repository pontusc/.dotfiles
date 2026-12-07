# DEMO-1 spec

## Goal

Queue workers run on a dedicated node pool so a burst of jobs no longer evicts the API pods.

## End state

### infra

- A node pool `workers` exists in every environment.

## Verification

- `kubectl get pods -o wide` shows every worker pod on a `workers` node.
- LIVE EDIT MARKER from another session.
