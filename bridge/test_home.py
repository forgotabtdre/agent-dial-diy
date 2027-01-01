"""Where the Home Assistant token comes from, with a stand-in for 1Password: python bridge/test_home.py"""
import types

import connections
import home

ran = []


def run(command, **_):
    ran.append(command)
    return types.SimpleNamespace(stdout=b"secret-token\n", returncode=0)


home.subprocess = types.SimpleNamespace(run=run, DEVNULL=None)
home.shutil = types.SimpleNamespace(which=lambda name: "C:/op.exe")
typed = {"url": "http://192.168.1.5:8123", "light": "", "printer": "", "token_host": "", "token_vault": "", "token_item": ""}


def token(**changes):
    _, cfg = connections.check("", typed | changes)
    return home.Home(cfg, None, ["ssh"], 0, lambda: "pasted-token").read_token()


assert token() == "pasted-token" and not ran                         # nothing about 1Password: this computer's own store
assert token(token_vault="Home", token_item="Dial") == "secret-token"
assert ran.pop()[:4] == ["C:/op.exe", "item", "get", "Dial"]         # no machine given: 1Password on this computer
assert token(token_vault="Home", token_item="Dial", token_host="me@server") == "secret-token"
assert ran.pop()[:3] == ["ssh", "-n", "me@server"]                   # one given: over SSH, as before
for wrong in {"token_item": "Dial"}, {"token_vault": "Home", "token_item": "Dial", "token_host": "-oProxyCommand=x"}:
    try:
        token(**wrong)
    except ValueError:
        continue
    raise AssertionError(wrong)
print("ok")
