"""The funnel's outer wall in Windows' own firewall: the one part of PostHawk that changes Windows' settings.

PostHawk runs this file with Windows' permission (the yes/no prompt) when you press "Build the outer wall" or
"Take it down" on the Internet page. It reads the plan PostHawk wrote (logs/outer_wall_plan.json) and does
only two kinds of thing, nothing else:
- removes firewall rules whose names start with "PostHawk outer wall: ";
- adds rules with such names, each of which BLOCKS one program's OUTGOING connections to every address
  except this computer itself (so PostHawk's parts can still talk to each other).
It never adds a rule that allows anything, and never touches any other rule. It uses netsh, Windows' own
tool for firewall rules. What it did goes next to the plan (outer_wall_plan.result.json) and into
logs/outer_wall.log. docs/NETWORK_FUNNEL.md, "The outer wall", explains the whole idea.

    python tools/outer_wall.py apply logs/outer_wall_plan.json        (needs Windows' permission)

Standard library only.
"""
import json
import os
import subprocess
import sys
import time
from pathlib import Path

PREFIX = "PostHawk outer wall: "
# Every address except this computer itself: all of IPv4 but 127.x.x.x, all of IPv6 but :: and ::1.
EVERYWHERE_ELSE = "0.0.0.0-126.255.255.255,128.0.0.0-255.255.255.255,::2-ffff:ffff:ffff:ffff:ffff:ffff:ffff:ffff"
DESCRIPTION = ("Made by PostHawk: the funnel's outer wall. This program may not reach the internet or the home "
               "network. Take it down from PostHawk's Internet page.")
NO_WINDOW = 0x08000000
NOT_FOUND = 1                       # netsh's answer when there was no rule of that name to delete


def problems_in(plan):
    """What is wrong with a plan, in plain words (an empty list if nothing)."""
    if not isinstance(plan, dict):
        return ["the plan is not a list of changes"]
    problems = []
    for name in plan.get("remove", []):
        if not isinstance(name, str) or not name.startswith(PREFIX) or len(name) > 200:
            problems.append(f"it asks to remove a rule that is not PostHawk's ({name!r})")
    for rule in plan.get("add", []):
        name, program = (rule.get("name"), rule.get("program")) if isinstance(rule, dict) else (None, None)
        if not isinstance(name, str) or not name.startswith(PREFIX) or len(name) > 200 or '"' in name:
            problems.append(f"a new rule would not have a PostHawk name ({name!r})")
        elif not isinstance(program, str) or not Path(program).is_absolute() or not program.lower().endswith(".exe"):
            problems.append(f"{name}: the program must be a full path to an .exe file ({program!r})")
        elif not Path(program).is_file():
            problems.append(f"{name}: the program {program} does not exist")
        elif '"' in program:
            problems.append(f"{name}: the program's path has a quote mark in it")
    if not plan.get("remove") and not plan.get("add"):
        problems.append("the plan is empty")
    return problems


def commands(plan):
    """The netsh commands for a plan: first remove, then add (each new rule replaces one of the same name)."""
    out = []
    names = list(dict.fromkeys(list(plan.get("remove", [])) + [r["name"] for r in plan.get("add", [])]))
    for name in names:
        out.append(["netsh", "advfirewall", "firewall", "delete", "rule", f"name={name}"])
    for rule in plan.get("add", []):
        out.append(["netsh", "advfirewall", "firewall", "add", "rule", f"name={rule['name']}", "dir=out",
                    "action=block", f"program={rule['program']}", "enable=yes", "profile=any",
                    f"remoteip={EVERYWHERE_ELSE}", f"description={DESCRIPTION}"])
    return out


def run_netsh(command):
    r = subprocess.run(command, capture_output=True, timeout=60, stdin=subprocess.DEVNULL,
                       creationflags=NO_WINDOW if os.name == "nt" else 0)
    letters = "oem" if os.name == "nt" else "utf-8"        # netsh writes in the console's own letters
    text = (r.stdout + r.stderr).decode(letters, "replace")
    return r.returncode, " ".join(text.split())


def apply(plan_file, run=run_netsh):
    """Carry out the plan in plan_file. Writes the result beside it and appends to logs/outer_wall.log.
    Returns 0 if everything was done, 1 if not."""
    plan_file = Path(plan_file)
    result_file = plan_file.with_name(plan_file.stem + ".result.json")
    log_file = plan_file.parent / "outer_wall.log"
    done, problems = [], []
    try:
        plan = json.loads(plan_file.read_text(encoding="utf-8"))
    except (OSError, ValueError) as e:
        plan, problems = {}, [f"the plan could not be read ({e})"]
    if not problems:
        problems = problems_in(plan)
    if not problems:
        for command in commands(plan):
            try:
                code, text = run(command)
            except (OSError, subprocess.SubprocessError) as e:
                code, text = -1, f"{type(e).__name__}: {e}"
            deleting = command[3] == "delete"
            what = f"{'removing' if deleting else 'adding'} {command[5][5:]}"
            if code == 0 or (deleting and code == NOT_FOUND):
                done.append(f"{'removed' if deleting else 'added'}: {command[5][5:]}"
                            + ("" if code == 0 else " (there was none)"))
            else:
                problems.append(f"{what} did not work: {text or f'code {code}'}")
                if not deleting:
                    break
    result = {"ok": not problems, "done": done, "problems": problems, "time": time.strftime("%Y-%m-%d %H:%M:%S")}
    try:
        result_file.write_text(json.dumps(result, indent=2), encoding="utf-8")
        with open(log_file, "a", encoding="utf-8") as f:
            for line in done:
                f.write(f"{result['time']} | done    | {line}\n")
            for line in problems:
                f.write(f"{result['time']} | problem | {line}\n")
    except OSError:
        pass
    return 0 if result["ok"] else 1


def main(argv):
    if len(argv) != 2 or argv[0] != "apply":
        print(__doc__)
        return 2
    return apply(argv[1])


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
