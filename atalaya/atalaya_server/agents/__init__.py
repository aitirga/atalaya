"""Claude Code and Codex as Atalaya's assistant, each with the owner's own plan.

The official clients run unmodified in the app's container, one short-lived process per question, and each keeps
its own sign-in: Atalaya never reads, stores or logs a credential. See clients.py (the processes), turn.py (the
tools they may use while they answer), accounts.py (who is signed in, what each task uses, when a plan rests) and
routes.py (Settings).
"""

from .accounts import Agents
from .clients import AgentError

__all__ = ["AgentError", "Agents"]
