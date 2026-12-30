"""Decide whether a permission prompt may be answered "Yes" without a person.

Used only for agents someone switched to auto-approve. Anything unclear is left for a person:
only Claude Code's own permission dialogs, readable from top to bottom, get a plain "Yes".
"""
import re

DIALOG = re.compile(r"\W*(bash command|powershell command|(edit|create|write|overwrite|read) file|read|fetch|"
                    r"web ?search|tool use)\b", re.I)
ASKS = re.compile(r"do you want to (proceed|make this edit|create|overwrite|allow)\b[^?]*\?\W*$", re.I)
YES = re.compile(r"(yes|allow|allow once)", re.I)       # never "Yes, and don't ask again"

# Always left for a person. The question parser drops "|", so pipes are not looked for.
RISKY = [re.compile(p, re.I) for p in (
    r"\b(rm|rmdir|unlink|shred|dd|mkfs\S*|fdisk|diskpart|del|erase|rd|remove-item|clear-content|format-volume)\b",
    r"-delete\b|\brmtree\b|\brimraf\b|--delete\b",
    r"\b(sudo|su|doas|runas|shutdown|reboot|poweroff|stop-computer|restart-computer|killall|chmod|chown|icacls)\b",
    r"\bgit\b.*\b(push|clean|reset|filter-branch|restore|checkout --|branch -D|stash (drop|clear))",
    r"\b(publish|deploy|destroy|prune|uninstall|purge)\b",
    r"\b(kubectl|docker|podman|helm)\b.*\b(delete|rm|rmi|down|kill)\b",
    r"\b(drop|truncate)\s+(table|database|schema)\b|\bdelete\s+from\b",
    r"\b(curl|wget|iwr|irm|invoke-webrequest|invoke-restmethod)\b",
    r"\b(iex|invoke-expression|eval|base64|encodedcommand)\b|-enc\b",
    r"\b(ssh|scp|sftp|rsync|nc|ncat)\b",
    r"\.env\b|\.ssh\b|\.aws\b|\.npmrc\b|id_(rsa|ed25519)|credential|secret|password|token|api.?key|\.pem\b|\bop (read|item)",
    r"\.claude\b|\.git/|hooks?\b|crontab|schtasks|\breg(edit)? ",
    r"dangerously|bypass|--no-verify|--force\b|\s-f\b",
)]


def decide(q):
    """(option to press, "") or (None, why a person has to look)."""
    if q is None:
        return None, "couldn't read the question"
    if not q.whole:
        return None, "the whole request isn't visible"
    if not DIALOG.match(q.full) or not ASKS.search(q.full):
        return None, "not a permission prompt"
    if any(p.search(q.full) for p in RISKY):
        return None, "it could be risky"
    option = q.options[0]
    if not YES.fullmatch(option[1].strip()):
        return None, "no plain Yes"
    return option, ""
