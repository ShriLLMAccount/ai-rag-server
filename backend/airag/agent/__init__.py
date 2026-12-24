"""Coding agents: bounded, resumable runs in which a person approves every change and every command.

See ``docs/rc5/ARCHITECTURE.md``. Nothing in this package reads project files, starts containers or calls a provider by
itself; it uses the workspace, patch, execution and provider services for that.
"""
