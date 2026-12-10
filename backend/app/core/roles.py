"""Who is acting. Prototype only: the role and actor arrive as X-Role / X-Actor headers (the dashboard's role
switcher); there is no login. The backend enforces every lifecycle permission from them:
  duty_officer — approves plans, assigns, verifies routes, dispatches, marks delivered, confirms, sends public messages
  volunteer    — may dispatch / mark delivered ONLY the tasks assigned to them (actor = their volunteer code, e.g. V-001)
  viewer       — read-only
Missing headers default to duty_officer so scripts and the existing API keep working; the UI always sends them.
Set OFFICER_TOKEN to require a matching X-Officer-Token header before anyone may act as a Duty Officer."""
import hmac
from dataclasses import dataclass

from fastapi import Header, HTTPException

from app.core.config import get_settings

ROLES = ("duty_officer", "volunteer", "viewer")


@dataclass
class Actor:
    role: str
    name: str

    @property
    def is_officer(self) -> bool:
        return self.role == "duty_officer"


def current_actor(x_role: str | None = Header(None), x_actor: str | None = Header(None),
                  x_officer_token: str | None = Header(None)) -> Actor:
    role = (x_role or "duty_officer").strip().lower()
    if role not in ROLES:
        raise HTTPException(403, f"unknown role '{role}'")
    token = get_settings().officer_token
    if role == "duty_officer" and token and not hmac.compare_digest(x_officer_token or "", token):
        raise HTTPException(401, "a valid X-Officer-Token is required to act as a Duty Officer")
    name = (x_actor or ("Duty Officer" if role == "duty_officer" else role)).strip()[:80]
    return Actor(role, name)


def require_officer(a: Actor, action: str) -> None:
    if not a.is_officer:
        raise HTTPException(403, f"only a Duty Officer can {action} (you are acting as {a.role} {a.name})")
