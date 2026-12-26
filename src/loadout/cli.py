from __future__ import annotations

import argparse
import json
import shlex
import sys
import traceback
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Any, NoReturn

from . import __version__
from .commands import (
    cmd_check_target,
    cmd_kit_add,
    cmd_kit_list,
    cmd_kit_remove,
    cmd_kit_sync,
    cmd_skill_install,
    cmd_skill_status,
    cmd_skill_uninstall,
    cmd_sync_target,
)
from .completions import (
    SHELLS,
    install_completions,
    resolve_shell,
    status_completions,
    uninstall_completions,
)
from .destinations import resolve_destination
from .discovery import manifest_root, project_root
from .emit import refuse_unregistered_global
from .errors import Declined, Interrupted, LoadoutError, UsageError, write_denied
from .git_hook_commands import run_hook
from .git_hooks import EVENTS, install_hooks, status_hooks, uninstall_hooks
from .harnesses import KNOWN_HARNESSES
from .init_options import InitOptions
from .init_workflow import INTERRUPTED, run_init
from .machine import load_machine_config, machine_config_path, profile_for, resolve_profile
from .overlay_leftovers import FIRST_REMOVE
from .project import project_config_path
from .skill_copy import cmd_skill_copy
from .staged import check_staged
from .stealth_commands import (
    Selection,
    cmd_check_selection,
    cmd_stealth_add,
    cmd_stealth_list,
    cmd_stealth_remove,
    cmd_sync_selection,
    registered_stealth_at,
    resolve_selection,
    stealth_selection,
    stealth_written_files,
)
from .stealth_init import cmd_stealth_init
from .stealth_kit_commands import (
    cmd_stealth_kit_add,
    cmd_stealth_kit_list,
    cmd_stealth_kit_remove,
)
from .target_guard import require_no_target_session


class _ArgumentError(Exception):
    def __init__(self, usage: str, message: str) -> None:
        super().__init__(message)
        self.usage = usage


class _Parser(argparse.ArgumentParser):
    """Raises rather than exiting, so `--json` can still answer with its one object."""

    def error(self, message: str) -> NoReturn:
        raise _ArgumentError(self.format_usage(), message)


KIT_ROOT_HELP = (
    "a folder in the project, or in a registered stealth folder; the command walks up to the "
    "nearest manifest (default: cwd)"
)

NO_SYNC_HELP = "do not sync afterwards; `loadout sync` applies the change later"

KIT_HELP = (
    "A kit stays linked to its source: every sync picks up its current contents unless you "
    "vendor it."
)

STEALTH_HELP = "Your own agent config in repos you don't control, kept out of git."


def build_parser() -> argparse.ArgumentParser:
    parser = _Parser(
        prog="loadout",
        description="Render one source of truth into configuration for your AI coding "
        "harnesses, and keep the generated files in sync.",
    )
    parser.add_argument("--version", action="version", version=f"loadout {__version__}")
    subparsers = parser.add_subparsers(dest="command")

    def add_root(
        sub: argparse.ArgumentParser,
        *,
        allow_global: bool = False,
        stealth_help: str | None = None,
        help_text: str = "a folder in a source, a project, a stealth folder, or a repository a "
        "stealth source targets; sync and check walk up to the nearest manifest (default: cwd)",
    ) -> None:
        if allow_global:
            stealth_help = "the registered stealth source NAME, for every target it matches"
        exclusive = allow_global or stealth_help is not None
        target = sub.add_mutually_exclusive_group() if exclusive else sub
        target.add_argument("--root", type=Path, default=Path.cwd(), help=help_text)
        if allow_global:
            target.add_argument(
                "--global",
                dest="use_global",
                action="store_true",
                help="use this machine's configured global source instead of --root, "
                "then every registered stealth source",
            )
        if stealth_help is not None:
            target.add_argument("--stealth", default=None, metavar="NAME", help=stealth_help)
        if allow_global:
            target.add_argument(
                "--target",
                default=None,
                metavar="NAME",
                help="only the named global target NAME from targets.toml, in its own homes",
            )

    for name, help_text in (
        (
            "sync",
            (
                "regenerate a project's generated files, or this machine's with --global and "
                "then every stealth source's, or one stealth source's with --stealth, or one "
                "named global target's with --target; preview with `loadout check`"
            ),
        ),
        (
            "check",
            (
                "exit 1 if a project's generated files, or this machine's with --global and "
                "then every stealth source's, or one stealth source's with --stealth, or one "
                "named global target's with --target, have drifted"
            ),
        ),
    ):
        sub = subparsers.add_parser(name, help=help_text, description=help_text)
        add_root(sub, allow_global=True)
        sub.add_argument(
            "--profile",
            default=None,
            help="active profile to render (default: 'default', or the machine "
            "config's profile at the registered source)",
        )
        if name == "sync":
            sub.add_argument(
                "--force",
                action="store_true",
                help="overwrite generated files that were modified outside loadout",
            )
        else:
            sub.add_argument(
                "--staged", action="store_true", help="validate the isolated Git index"
            )
            sub.add_argument(
                "--json", action="store_true", help="emit each out-of-sync path as JSON"
            )

    init = subparsers.add_parser(
        "init", help="adopt existing agent configuration into editable loadout source"
    )
    init_subparsers = init.add_subparsers(
        dest="init_command",
        required=True,
        metavar="{project,global}",
    )
    _add_init_project(init_subparsers.add_parser("project", help="adopt project configuration"))
    _add_init_global(
        init_subparsers.add_parser(
            "global", help="adopt global configuration and register its source on this machine"
        )
    )

    _add_kit(subparsers, add_root)

    integrate = subparsers.add_parser(
        "integrate", help="wire loadout into another system so it runs automatically"
    )
    integrate_subparsers = integrate.add_subparsers(dest="integrate_command")
    skill_help = "manage the bundled loadout skill"
    _add_skill(integrate_subparsers.add_parser("skill", help=skill_help, description=skill_help))
    _add_git_hooks(
        integrate_subparsers.add_parser(
            "git-hooks", help="optional repository-local Git integration"
        )
    )
    _add_completions(
        integrate_subparsers.add_parser("completions", help="shell tab completion for loadout")
    )

    # The generated hook scripts invoke this; nobody types it. Passing help=SUPPRESS
    # renders a literal "==SUPPRESS==" row, so omit help to drop the row and set the
    # metavar to keep the name out of the command list as well.
    hook_event = subparsers.add_parser("hook-event")
    hook_event.add_argument("event", choices=EVENTS)
    hook_event.add_argument("git_arguments", nargs="*")
    hook_event.add_argument(
        "--root", type=Path, default=Path.cwd(), help="loadout source root the hook runs against"
    )
    hook_event.add_argument(
        "--profile",
        default=None,
        help="active profile to render (default: resolved when the hook runs, as for sync)",
    )
    _add_stealth(subparsers)
    subparsers.metavar = "{" + ",".join(n for n in subparsers.choices if n != "hook-event") + "}"

    return parser


def _add_kit(subparsers: Any, add_root: Callable[..., None]) -> None:
    kit = subparsers.add_parser(
        "kit",
        help=KIT_HELP,
        description=f"{KIT_HELP} Add, list, sync and remove a project's kits; add, list and "
        "remove a stealth source's with --stealth NAME.",
    )
    kit_subparsers = kit.add_subparsers(dest="kit_command")
    add_kit = kit_subparsers.add_parser(
        "add",
        help="choose a kit and how a project uses it, or link it into a stealth source, then sync",
    )
    add_kit.add_argument("name", nargs="?", help="kit name; choose interactively when omitted")
    add_mode = add_kit.add_mutually_exclusive_group()
    add_mode.add_argument(
        "--linked",
        dest="kit_mode",
        action="store_const",
        const="linked",
        help="resolve the kit from a source on every render",
    )
    add_mode.add_argument(
        "--vendored",
        dest="kit_mode",
        action="store_const",
        const="vendored",
        help="copy the kit into this project and record its content hash",
    )
    add_root(
        add_kit,
        help_text=KIT_ROOT_HELP,
        stealth_help="link the kit into the registered stealth source NAME instead",
    )
    add_kit.add_argument(
        "--yes",
        action="store_true",
        help="apply a change to shared kit parts without a prompt",
    )
    add_kit.add_argument("--no-sync", action="store_true", help=NO_SYNC_HELP)
    for sub_name, sub_help in (
        ("list", "show each kit of a project or stealth source and how it resolves"),
        ("sync", "update the vendored copy from its source, then sync"),
    ):
        kit_sub = kit_subparsers.add_parser(sub_name, help=sub_help)
        add_root(
            kit_sub,
            help_text=KIT_ROOT_HELP,
            stealth_help=(
                "list the kits the registered stealth source NAME links instead"
                if sub_name == "list"
                else argparse.SUPPRESS
            ),
        )
        if sub_name == "sync":
            kit_sub.add_argument("name", help="kit name")
            kit_sub.add_argument(
                "--yes",
                action="store_true",
                help="apply a change to shared kit parts without a prompt",
            )
            kit_sub.add_argument("--no-sync", action="store_true", help=NO_SYNC_HELP)
    remove_kit = kit_subparsers.add_parser(
        "remove", help="take a kit out of a project or a stealth source, then sync"
    )
    remove_kit.add_argument("name", help="kit name")
    add_root(
        remove_kit,
        help_text=KIT_ROOT_HELP,
        stealth_help="unlink the kit from the registered stealth source NAME instead",
    )
    remove_kit.add_argument("--no-sync", action="store_true", help=NO_SYNC_HELP)


def _add_stealth(subparsers: Any) -> None:
    stealth = subparsers.add_parser(
        "stealth",
        help=STEALTH_HELP,
        description=f"{STEALTH_HELP} Start, register, list and remove stealth sources; sync and "
        "check them with --stealth NAME.",
    )
    commands = stealth.add_subparsers(dest="stealth_command", required=True)
    init = commands.add_parser(
        "init",
        help="start a stealth source: write its loadout.toml and register the folder",
        description="Start a stealth source: write a minimal loadout.toml for it, then register "
        "the folder.",
    )
    init.add_argument(
        "directory",
        nargs="?",
        type=Path,
        default=None,
        help="folder to hold the new loadout.toml, created if missing (default: cwd)",
    )
    init.add_argument(
        "--targets",
        action="append",
        default=None,
        metavar="PATTERN",
        help='absolute or "~/" pattern of the checkouts to render into (repeatable; required)',
    )
    init.add_argument(
        "--name", default=None, help="stealth source name (default: the folder's name)"
    )
    init.add_argument(
        "--harness",
        dest="harnesses",
        action="append",
        choices=sorted(KNOWN_HARNESSES),
        default=None,
        help="harness to declare (repeatable); otherwise use machine defaults, then detection",
    )
    add = commands.add_parser(
        "add",
        help="register a stealth source folder",
        description="Register a folder whose loadout.toml has a [stealth] table, so it can write "
        "into the checkouts its targets match.",
    )
    add.add_argument(
        "directory",
        nargs="?",
        type=Path,
        default=None,
        help="folder holding a loadout.toml with a [stealth] table (default: cwd)",
    )
    add.add_argument(
        "--name", default=None, help="stealth source name (default: the folder's name)"
    )
    commands.add_parser("list", help="list registered stealth sources")
    remove = commands.add_parser(
        "remove", help="retire every output a stealth source wrote, then unregister it"
    )
    remove.add_argument("name", help="stealth source name, or the name of an unregistered record")
    remove.add_argument(
        "--force",
        action="store_true",
        help="retire hand-edited outputs, and drop targets that cannot be reached",
    )
    remove.add_argument("--yes", action="store_true", help="remove without a prompt")


def _add_skill(parser: argparse.ArgumentParser) -> None:
    commands = parser.add_subparsers(dest="skill_command")
    for sub_name, sub_help in (
        ("install", "vendor the bundled skill into a global loadout source and sync"),
        ("status", "show the bundled skill's global source state"),
        ("uninstall", "remove the owned source copy and its generated outputs"),
    ):
        skill_sub = commands.add_parser(sub_name, help=sub_help)
        skill_sub.add_argument(
            "--profile",
            default=None,
            help="global profile whose sources and configured harnesses to use",
        )
        skill_sub.add_argument(
            "--source",
            default=None,
            help="global source to hold the skill when more than one offers skills",
        )
        if sub_name != "status":
            skill_sub.add_argument(
                "--yes",
                action="store_true",
                help="apply the displayed source change without confirmation",
            )
    copy = commands.add_parser(
        "copy",
        help="copy the skill into each harness's user skills folder, outside any source",
    )
    copy.add_argument(
        "--harness",
        dest="harnesses",
        action="append",
        required=True,
        choices=sorted(KNOWN_HARNESSES),
        help="harness to copy the skill for (repeatable)",
    )


def _resolve_root_and_profile(args: argparse.Namespace, root: Path) -> tuple[Path, str]:
    if getattr(args, "use_global", False):
        return _resolve_global(args.profile)
    return root, resolve_profile(root, args.profile)


def _add_git_hooks(parser: argparse.ArgumentParser) -> None:
    commands = parser.add_subparsers(dest="git_hook_command", required=True)
    install = commands.add_parser("install", help="install only safely absent local hooks")
    install.add_argument(
        "--regenerate",
        action="store_true",
        help="also install the post-checkout and post-merge sync hooks, and rewrite "
        "out-of-date hooks loadout wrote",
    )
    install.add_argument("--dry-run", action="store_true", help="preview without writing any hook")
    status = commands.add_parser("status", help="show which hooks are installed and whose they are")
    uninstall = commands.add_parser("uninstall", help="remove only the hooks loadout wrote")
    uninstall.add_argument(
        "--yes", action="store_true", help="remove the displayed hooks without confirmation"
    )
    for command in (install, status, uninstall):
        command.add_argument(
            "--root",
            type=Path,
            default=Path.cwd(),
            help="source root: the folder holding loadout.toml, or a project root holding loadout/ (default: cwd)",
        )


def _add_completions(parser: argparse.ArgumentParser) -> None:
    commands = parser.add_subparsers(dest="completions_command", required=True)
    for sub_name, sub_help in (
        ("install", "write the completion script where the shell loads it"),
        ("status", "show whether the installed script is present and current"),
        ("uninstall", "remove the completion script loadout wrote"),
    ):
        commands.add_parser(sub_name, help=sub_help).add_argument(
            "--shell",
            choices=SHELLS,
            help="shell to manage (default: the shell running loadout)",
        )


def _dispatch_completions(args: argparse.Namespace) -> int:
    shell = resolve_shell(args.shell)
    action = {
        "install": install_completions,
        "status": status_completions,
        "uninstall": uninstall_completions,
    }[args.completions_command]
    return action(shell, build_parser())


def _resolve_global(profile: str | None) -> tuple[Path, str]:
    config_path = machine_config_path()
    config = load_machine_config(config_path)
    if config is None:
        require_no_target_session()
        raise LoadoutError(f"no machine config at {config_path}; run `loadout init global` first")
    return config.source, profile_for(config.source, profile, config)


def _sync_command(target: Path | str) -> str:
    if isinstance(target, str):
        return f"loadout sync --stealth {target}"
    if target == _nearest_manifest(Path.cwd().resolve()):
        return "loadout sync"
    return f"loadout sync --root {shlex.quote(str(target))}"


def _kit_selection(target: Path | str) -> Selection:
    if isinstance(target, str):
        return stealth_selection(target)
    return resolve_selection(
        target,
        use_global=False,
        stealth=None,
        profile=None,
        force=False,
        staged=False,
        resolve=lambda: (target, resolve_profile(target, None)),
    )


def _then_sync(edit: Callable[[], int], target: Path | str, *, no_sync: bool) -> int:
    """Run a kit command that edits the configuration of `target`, a project root or a stealth
    source's name, then sync it; a declined prompt changed nothing, so nothing syncs."""
    try:
        code = edit()
    except Declined:
        return 0
    if code:
        return code
    if no_sync:
        print(f"not synced (--no-sync); `{_sync_command(target)}` applies it")
        return 0
    return cmd_sync_selection(_kit_selection(target), force=False)


KIT_OUTSIDE_PROJECT = (
    "kit commands manage a project's kits, or a stealth source's with `--stealth NAME`; "
    "to author one, add a `kits/<name>/` folder or `kits/<name>.toml` manifest to your "
    "global source. To see the kits your sources offer, run `loadout kit add` with no name "
    "in a project."
)


def _dispatch_stealth_kit(args: argparse.Namespace, stealth: str) -> int:
    if args.kit_command == "list":
        return cmd_stealth_kit_list(stealth)
    if getattr(args, "yes", False) and args.kit_command == "add":
        raise UsageError(
            "--yes has nothing to confirm for a stealth source, which keeps no vendored "
            "copy; drop it"
        )
    if args.kit_command == "sync":
        raise UsageError(
            "a stealth source links its kits and keeps no vendored copy, so `kit sync` has "
            f"nothing to update; `loadout sync --stealth {stealth}` picks up their contents"
        )
    edit = (
        (lambda: cmd_stealth_kit_remove(stealth, args.name))
        if args.kit_command == "remove"
        else (lambda: cmd_stealth_kit_add(stealth, args.name, args.kit_mode))
    )
    return _then_sync(edit, stealth, no_sync=args.no_sync)


def _dispatch_kit(args: argparse.Namespace) -> int:
    stealth = getattr(args, "stealth", None)
    if stealth is not None:
        return _dispatch_stealth_kit(args, stealth)
    root = _nearest_manifest(args.root.resolve())
    if not project_config_path(root).is_file():
        here = registered_stealth_at(root)
        if here is not None:
            return _dispatch_stealth_kit(args, here.name)
        raise LoadoutError(KIT_OUTSIDE_PROJECT)
    refuse_unregistered_global(root)
    if args.kit_command == "list":
        return cmd_kit_list(root)
    edits: dict[str, Callable[[], int]] = {
        "add": lambda: cmd_kit_add(root, args.name, args.kit_mode, yes=args.yes),
        "remove": lambda: cmd_kit_remove(root, args.name),
        "sync": lambda: cmd_kit_sync(root, args.name, yes=args.yes),
    }
    return _then_sync(edits[args.kit_command], root, no_sync=args.no_sync)


def _add_init_choices(init: argparse.ArgumentParser) -> None:
    init.add_argument(
        "--harness",
        dest="harnesses",
        action="append",
        choices=sorted(KNOWN_HARNESSES),
        default=None,
        help="configured harness (repeatable); otherwise use machine defaults, then detection",
    )
    init.add_argument(
        "--dry-run",
        action="store_true",
        help="preview without changing source, Git or destinations",
    )
    init.add_argument("--json", action="store_true", help="emit machine-readable preview or result")
    init.add_argument(
        "--yes",
        action="store_true",
        help="approve a fully resolved migration and its Git operations",
    )


def _add_init_project(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "--root",
        type=Path,
        default=None,
        help="project directory to initialise, as given (default: the Loadout or Git root "
        "enclosing cwd)",
    )
    _add_init_choices(parser)


def _add_init_global(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "directory",
        nargs="?",
        type=Path,
        default=None,
        help="existing global source root, or directory to hold a new source (default: cwd)",
    )
    parser.add_argument(
        "--registration",
        choices=("keep", "replace"),
        help="resolve a conflicting global machine registration",
    )
    _add_init_choices(parser)


def _dispatch_init(args: argparse.Namespace) -> int:
    if args.init_command == "global":
        source = (
            args.directory.expanduser().absolute()
            if args.directory
            else Path.cwd().expanduser().absolute()
        )
        return run_init(
            InitOptions(
                root=source,
                scope="global",
                harnesses=tuple(args.harnesses or ()),
                registration=args.registration,
                dry_run=args.dry_run,
                json=args.json,
                yes=args.yes,
            )
        )
    root = args.root.expanduser().absolute() if args.root is not None else project_root(Path.cwd())
    return run_init(
        InitOptions(
            root=root,
            scope="project",
            harnesses=tuple(args.harnesses or ()),
            dry_run=args.dry_run,
            json=args.json,
            yes=args.yes,
            stealth_written=stealth_written_files(root),
        )
    )


def _dispatch_skill(args: argparse.Namespace) -> int:
    if args.skill_command == "copy":
        return cmd_skill_copy(tuple(args.harnesses))
    root, profile = _resolve_global(args.profile)
    if args.skill_command == "status":
        return cmd_skill_status(root, profile, args.source)
    if args.skill_command == "install":
        return cmd_skill_install(root, profile, args.source, yes=args.yes)
    return cmd_skill_uninstall(root, profile, args.source, yes=args.yes)


def _dispatch(args: argparse.Namespace) -> int:  # noqa: PLR0911
    if args.command == "hook-event":
        root = args.root.resolve()
        profile = resolve_profile(root, args.profile, lenient=True)
        return run_hook(args.event, root, profile, args.git_arguments, args.profile)
    if args.command == "integrate":
        if args.integrate_command == "completions":
            return _dispatch_completions(args)
        return (
            _dispatch_git_hooks(args)
            if args.integrate_command == "git-hooks"
            else _dispatch_skill(args)
        )
    if args.command == "init":
        return _dispatch_init(args)
    if args.command == "kit":
        return _dispatch_kit(args)
    if args.command == "stealth":
        return _dispatch_stealth(args)
    return _dispatch_outputs(args)


def _dispatch_stealth(args: argparse.Namespace) -> int:
    if args.stealth_command == "init":
        return cmd_stealth_init(
            args.directory,
            args.targets,
            name=args.name,
            harnesses=args.harnesses,
        )
    if args.stealth_command == "add":
        return cmd_stealth_add(args.directory, args.name)
    if args.stealth_command == "remove":
        return cmd_stealth_remove(args.name, force=args.force, yes=args.yes)
    return cmd_stealth_list()


def _dispatch_git_hooks(args: argparse.Namespace) -> int:
    root = args.root.resolve()
    if args.git_hook_command == "install":
        return install_hooks(root, regenerate=args.regenerate, dry_run=args.dry_run)
    if args.git_hook_command == "status":
        return status_hooks(root)
    return uninstall_hooks(root, yes=args.yes)


def _nearest_manifest(root: Path) -> Path:
    return manifest_root(root, resolve_destination("~", "HOME").resolve())


def _dispatch_target(args: argparse.Namespace) -> int:
    for given, flag, why in (
        (args.profile is not None, "--profile", "whose profile is the one targets.toml names"),
        (getattr(args, "staged", False), "--staged", "which has no Git index to read"),
    ):
        if given:
            raise UsageError(f"{flag} cannot be used with --target, {why}")
    if args.command == "sync":
        return cmd_sync_target(args.target, args.force)
    return cmd_check_target(args.target, as_json=args.json)


def _dispatch_outputs(args: argparse.Namespace) -> int:
    if args.target is not None:
        return _dispatch_target(args)
    staged = getattr(args, "staged", False)
    root = args.root.resolve()
    if not args.use_global and args.stealth is None:
        root = _nearest_manifest(root)
    selection = resolve_selection(
        root,
        use_global=args.use_global,
        stealth=args.stealth,
        profile=args.profile,
        force=getattr(args, "force", False),
        staged=staged,
        resolve=lambda: _resolve_root_and_profile(args, root),
    )
    if args.command == "sync":
        return cmd_sync_selection(selection, force=args.force)
    if staged and selection.root is not None and selection.profile is not None:
        if args.json:
            raise UsageError("--json is not available with --staged")
        return check_staged(selection.root, selection.profile)
    return cmd_check_selection(selection, as_json=args.json)


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    given = sys.argv[1:] if argv is None else argv
    try:
        args = parser.parse_args(argv)
    except _ArgumentError as error:
        renamed = _renamed_spelling(given)
        refusal = error if renamed is None else _ArgumentError(error.usage, renamed)
        if _json_requested(given):
            _print_error_json(2, refusal)
        sys.stderr.write(refusal.usage)
        print(f"loadout: error: {refusal}", file=sys.stderr)
        return 2
    if (
        args.command is None
        or (args.command == "kit" and args.kit_command is None)
        or (args.command == "integrate" and args.integrate_command is None)
        or (
            args.command == "integrate"
            and args.integrate_command == "skill"
            and args.skill_command is None
        )
    ):
        parser.print_usage(file=sys.stderr)
        return 2
    # Notices and drift reports carry the same em dashes the fragments do, and
    # `print` would raise UnicodeEncodeError under a POSIX/C locale. loadout opens
    # every file as UTF-8 explicitly; its own output gets the same treatment.
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")
    # Line by line, so a refusal on stderr follows what stdout printed before it, piped or not.
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(line_buffering=True)
    return _run(args)


def _run(args: argparse.Namespace) -> int:
    try:
        return _dispatch(args)
    except UsageError as error:
        return _refused(args, 2, error)
    except LoadoutError as error:
        return _refused(args, INTERRUPTED if isinstance(error, Interrupted) else 3, error)
    except KeyboardInterrupt:
        # Init raises Interrupted for each phase it can name; this is any other moment.
        stopped = "stopped with Ctrl-C"
        if args.command == "init":
            stopped = f"init {stopped}"
        elif args.command == "sync":
            stopped = f"sync {stopped}; run it again to finish"
        return _refused(args, INTERRUPTED, LoadoutError(stopped))
    except Exception as error:  # noqa: BLE001 - top-level handler reports unexpected errors
        if isinstance(error, OSError) and write_denied(error):
            return _refused(args, 3, LoadoutError(f"{error.filename}: {error.strerror}"))
        traceback.print_exc()
        _error_json(args, 4, error)
        return 4


def _refused(args: argparse.Namespace, code: int, error: LoadoutError) -> int:
    _error_json(args, code, error)
    print(f"loadout: {error}", file=sys.stderr)
    return code


def _renamed_spelling(argv: Sequence[str]) -> str | None:
    command = argv[0] if argv else None
    if command == "overlay":
        return (
            f"`overlay` is now `stealth`; {FIRST_REMOVE}, "
            "then use `loadout stealth add`, `list` or `remove`"
        )
    if command == "template":
        return "`template` is now `kit`; use `loadout kit add`, `list` or `sync`"
    if command == "kit" and any(arg == "--tracked" for arg in argv[1:]):
        return "`--tracked` is now `--linked`; use `loadout kit add NAME --linked`"
    if command in {"sync", "check"} and any(
        arg == "--overlay" or arg.startswith("--overlay=") for arg in argv[1:]
    ):
        return (
            f"`--overlay` is now `--stealth`; {FIRST_REMOVE}, "
            f"then use `loadout {command} --stealth NAME`"
        )
    return None


def _json_requested(argv: list[str]) -> bool:
    return bool(argv) and argv[0] in {"init", "check"} and "--json" in argv


def _error_json(args: argparse.Namespace, code: int, error: Exception) -> None:
    if args.command in {"init", "check"} and getattr(args, "json", False):
        _print_error_json(code, error)


def _print_error_json(code: int, error: Exception) -> None:
    print(json.dumps({"status": "error", "exit_code": code, "error": str(error)}, indent=2))
