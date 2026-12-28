"""Program Ledger core — the changelog for your Hevy routine.

Pure-Python (standard library only), offline. Modules:

* ``canonical``  — canonical JSON + SHA-256 snapshot identity (Hevy API shapes)
* ``diff``       — deterministic routine diff
* ``reconstruct``— structural history from ``workout.routine_id`` + progression lane
* ``evidence``   — the "Did it work?" card (descriptive statistics, no causal wording)
* ``timeline``   — merge snapshots and reconstructed versions
* ``ledger``     — in-memory sync pipeline (idempotent snapshots, workouts, events)
* ``hevy_client``— offline-testable Hevy API client building blocks
* ``report``     — the one-click demo HTML report
* ``language``   — causal-language guard
"""
__version__ = "1.0.0"
