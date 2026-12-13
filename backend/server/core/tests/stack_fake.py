"""The tests' fake stacks under the stack contract 3 (JSW-133): ./stack hands out its own instance numbers.

A test's fake ``./stack`` keeps its own behaviour (``$1`` the verb, ``$3`` the N, as before) behind ``contract3``'s
prelude, which does the contract's part the app now relies on, as the stack plugin's example does:

- line 2 is ``# stack-contract: 3`` (``core.instances.contract_stack``);
- ``--instance auto`` is this checkout's N, the one its ``owner`` file names under ``$HOME/.local/state/<NAME_PREFIX>``;
  in a checkout that holds none, ``start`` and ``bootstrap`` take the lowest free N of ``--kind``'s range (a full range
  refuses, exit 2, ``full:``), ``status`` prints ``instance: none`` (exit 1), anything else has nothing to do (exit 0);
- ``start`` and ``bootstrap`` of an N record it (the owner file, created exclusively), and refuse (exit 3) one another
  existing checkout holds;
- ``status``'s first line is ``instance: N (owner: <path>)``;
- a ``teardown`` that exits 0 frees N (its owner file removed last).

``take`` stands in for the executor's ``./stack start --instance auto --kind issue`` where a test needs a worktree to
hold an N without running anything.
"""

from __future__ import annotations

import os
from pathlib import Path

PRELUDE = r'''# stack-contract: 3
# --- the tests' contract-3 numbers (core/tests/stack_fake.py) ---
__v=${1:-} __n="" __had="" __kind="" __here=$(cd "$(dirname "$(readlink -f "$0")")" && pwd)
__a=("$@"); for ((__i = 0; __i < ${#__a[@]}; __i++)); do
  case ${__a[__i]} in --instance) __n=${__a[__i + 1]:-} __had=1 ;; --kind) __kind=${__a[__i + 1]:-} ;; esac
done
__conf() { sed -n "s/^$1=//p" "$__here/stack.d/resources.conf" 2>/dev/null | tail -1; }
__S="$HOME/.local/state/$(__conf NAME_PREFIX)"
__me=$(readlink -f "$__here")
__held() { local f; for f in "$__S"/i*/owner; do [ -f "$f" ] && [ "$(head -1 "$f")" = "$__me" ] && { f=${f%/owner}; echo "${f##*/i}"; }; done | sort -n | head -1; }
if [ "$__n" = auto ]; then
  __n=$(__held)
  if [ -z "$__n" ]; then
    case $__v in
      start | bootstrap)
        case $__kind in issue) __r=$(__conf ISSUE_RANGE) ;; job) __r=$(__conf JOB_RANGE) ;; *) echo "refused: --instance auto needs --kind issue|job" >&2; exit 2 ;; esac
        for ((__i = ${__r%-*}; __i <= ${__r#*-}; __i++)); do
          mkdir -p "$__S/i$__i"; ( set -C; echo "$__me" > "$__S/i$__i/owner" ) 2>/dev/null && { __n=$__i; break; }
        done
        [ -n "$__n" ] || { echo "refused: full: no free instance in the $__kind range $__r" >&2; exit 2; } ;;
      status) echo "instance: none"; exit 1 ;;
      *) echo "this checkout holds no instance: nothing to $__v" >&2; exit 0 ;;
    esac
  fi
fi
if [ -n "$__n" ] && { [ "$__v" = start ] || [ "$__v" = bootstrap ]; }; then
  mkdir -p "$__S/i$__n"
  if ! ( set -C; echo "$__me" > "$__S/i$__n/owner" ) 2>/dev/null; then
    __o=$(head -1 "$__S/i$__n/owner" 2>/dev/null)
    [ "$(readlink -f "$__o" 2>/dev/null || echo "$__o")" = "$__me" ] || { echo "refused: instance $__n is held by $__o" >&2; exit 3; }
  fi
fi
[ "$__v" != status ] || [ -z "$__n" ] || echo "instance: $__n (owner: $(head -1 "$__S/i$__n/owner" 2>/dev/null || echo none))"
[ "$__v" != teardown ] || [ -z "$__n" ] || trap '__rc=$?; [ "$__rc" != 0 ] || rm -f "$__S/i$__n/owner"; exit "$__rc"' EXIT
[ -z "$__had" ] || set -- "$__v" --instance "$__n" "${__a[@]:3}"
# --- the test's own fake ---
'''


def contract3(script: str) -> str:
    """``script`` (a fake ``./stack``, its first line a shebang) with the contract-3 prelude after its first line."""
    first, _, rest = script.partition("\n")
    return f"{first}\n{PRELUDE}{rest}"


def state_dir(home: Path | str, prefix: str = "demo") -> Path:
    return Path(home) / ".local" / "state" / prefix


def take(home: Path | str, checkout: Path | str, *, prefix: str = "demo", first: int = 64, last: int = 127) -> int:
    """The lowest free N of ``first``-``last`` recorded for ``checkout`` (its owner file), or the one it holds: what
    ``./stack start --instance auto --kind issue`` takes, without running anything."""
    base, me = state_dir(home, prefix), os.path.realpath(checkout)
    held = holds(home, checkout, prefix=prefix)
    if held:
        return held[0]
    for n in range(first, last + 1):
        (base / f"i{n}").mkdir(parents=True, exist_ok=True)
        try:
            with open(base / f"i{n}" / "owner", "x", encoding="utf-8") as f:
                f.write(me + "\n")
            return n
        except FileExistsError:
            continue
    raise AssertionError(f"no free N in {first}-{last}")


def own(home: Path | str, n: int, checkout: Path | str, *, prefix: str = "demo") -> None:
    """N's owner file set to ``checkout`` (another checkout taking it, a stale one, by hand)."""
    d = state_dir(home, prefix) / f"i{n}"
    d.mkdir(parents=True, exist_ok=True)
    (d / "owner").write_text(f"{checkout}\n")


def owner(home: Path | str, n: int, *, prefix: str = "demo") -> str:
    """The checkout N's owner file names, "" when N is free."""
    try:
        return (state_dir(home, prefix) / f"i{n}" / "owner").read_text().splitlines()[0].strip()
    except (OSError, IndexError):
        return ""


def free(home: Path | str, n: int, *, prefix: str = "demo") -> None:
    (state_dir(home, prefix) / f"i{n}" / "owner").unlink(missing_ok=True)


def holds(home: Path | str, checkout: Path | str, *, prefix: str = "demo") -> list[int]:
    base, me, found = state_dir(home, prefix), os.path.realpath(checkout), []
    if base.is_dir():
        for d in base.iterdir():
            if d.name.startswith("i") and d.name[1:].isdigit() and os.path.realpath(owner(home, int(d.name[1:]), prefix=prefix) or "/nonexistent-owner") == me:
                found.append(int(d.name[1:]))
    return sorted(found)
