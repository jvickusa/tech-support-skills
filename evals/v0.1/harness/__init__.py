"""Offline replay harness for the AI troubleshooting evaluation, v0.1.

The package has three parts, kept apart on purpose:

``broker``  a fixed tool surface, case-scoped evidence and a simulated
            permission policy. It cannot reach the network or write to disk.
``grader``  a deterministic oracle. It never runs agent code and never asks a
            model to judge another model.
``runner``  glue that executes one scripted trajectory and writes artifacts.

Nothing here calls a provider, a model, an agent CLI or an operating system.
Those are separate, opt-in experiment tracks described in ``evals/experiments``.
"""

HARNESS_VERSION = "0.1.0"
