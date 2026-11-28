"""The one Samba for the host: a Compose project generated from the stacks.

Only one process can bind 445, so every stack's workspace is a share of a
single container. The compose file is JSON, which is valid Compose YAML, so no
YAML library is needed. It and smb.conf are rewritten on every up, which is
how a new stack gains a share and a removed one loses it.
"""
import hashlib
import json
import os
import string
from collections.abc import Mapping
from pathlib import Path

from .compose import Runner, run, verb_args
from .envfile import read_env
from .layout import Checkout, Stack, list_stacks
from .ui import AiwrError, note

SHARE_MARKER = "#@share"


def unix_user(stack: str) -> str:
    return f"aiwr-{stack}"


def render_smb_conf(template: str, stacks: list[Stack], login: str) -> str:
    """The text before the marker, then one block per stack in name order."""
    head, sep, block = template.partition(SHARE_MARKER)
    if not sep:
        raise AiwrError(f"The Samba template has no {SHARE_MARKER} line.")
    tmpl = string.Template(block.lstrip("\n"))
    out = [head]
    for s in sorted(stacks, key=lambda s: s.name):
        out.append(tmpl.substitute(share=s.name, path=f"/shares/{s.name}",
                                   login=login, unix_user=unix_user(s.name)))
        out.append("\n")
    return "".join(out)


def _lit(value: str) -> str:
    # Compose interpolates the generated file, so a literal $ is doubled.
    return value.replace("$", "$$")


def _samba_dir(checkout: Checkout) -> Path:
    return checkout.generated_dir / "samba"


def samba_compose(checkout: Checkout, stacks: list[Stack],
                  host: Mapping[str, str], conf_hash: str) -> dict:
    ordered = sorted(stacks, key=lambda s: s.name)
    conf = _samba_dir(checkout) / "smb.conf"
    service = {
        "build": "./samba",
        "image": host["SMB_PROJECT"],
        "container_name": host["SMB_PROJECT"],
        "restart": "unless-stopped",
        "init": True,
        "ports": [f"{host['SMB_BIND_IP']}:{host['SMB_PORT']}:445"],
        "volumes": [f"{s.workspace}:/shares/{s.name}" for s in ordered]
                   + [f"{conf}:/etc/samba/smb.conf:ro"],
        # Rebuilt from the environment every boot, so no stale credential file.
        "tmpfs": ["/var/lib/samba", "/run/samba"],
        "environment": {
            "SMB_USER": host["SMB_USER"],
            "AIWR_SHARES": " ".join(f"{s.name}:{s.uid}:{s.gid}" for s in ordered),
            "TZ": host.get("TZ", "UTC"),
        },
        # Compose recreates the container when this changes, so an edited
        # smb.conf is picked up on the next up.
        "labels": {"aiwr.config-hash": conf_hash},
        "secrets": ["smb_password"],
    }
    doc = {"services": {"samba": service},
           "secrets": {"smb_password": {"file": str(checkout.smb_password)}}}
    return json.loads(_lit(json.dumps(doc)))


def _read_host(checkout: Checkout) -> dict[str, str]:
    if not checkout.host_env.is_file() or not checkout.smb_password.is_file():
        raise AiwrError("The Samba settings or password are missing.",
                        "Run ./aiwr init first.")
    host = read_env(checkout.host_env)
    missing = [k for k in ("SMB_USER", "SMB_BIND_IP", "SMB_PORT", "SMB_PROJECT")
               if not host.get(k)]
    if missing:
        raise AiwrError(f"host.env lacks {', '.join(missing)}.", "Run ./aiwr init first.")
    return host


def write_samba_files(checkout: Checkout) -> Path | None:
    host = _read_host(checkout)
    stacks = list_stacks(checkout)
    if not stacks:
        return None
    template = (checkout.root / "samba" / "smb.conf.template").read_text()
    conf = render_smb_conf(template, stacks, host["SMB_USER"])
    digest = hashlib.sha256(conf.encode()).hexdigest()
    d = _samba_dir(checkout)
    d.mkdir(parents=True, exist_ok=True)
    (d / "smb.conf").write_text(conf)
    path = d / "compose.json"
    path.write_text(json.dumps(samba_compose(checkout, stacks, host, digest),
                               indent=2) + "\n")
    return path


def samba_argv(checkout: Checkout) -> list[str]:
    host = _read_host(checkout)
    return ["docker", "compose", "-p", host["SMB_PROJECT"],
            "--project-directory", str(checkout.root),
            "-f", str(_samba_dir(checkout) / "compose.json")]


def samba_verb(checkout: Checkout, verb: str, runner: Runner = run) -> int:
    verb_args(verb, services=False, samba=True)  # reject an unknown verb early
    existing = _samba_dir(checkout) / "compose.json"
    if verb in ("up", "build"):
        path = write_samba_files(checkout)
        if path is None:
            if not existing.is_file():
                note("No stacks, so there is no Samba to start.")
                return 0
            verb = "down"
    elif not existing.is_file():
        note("Samba has not been started, so there is nothing to do for it.")
        return 0
    return runner(samba_argv(checkout) + verb_args(verb, services=False, samba=True),
                  dict(os.environ))
