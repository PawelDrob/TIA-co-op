"""First setup of a clone, also its check: what is there stays as it is, what is missing it sets up or names.

    powershell -NoProfile -ExecutionPolicy Bypass -File tools/setup/setup.ps1 [--projects-root <path>] [--client <name> ...] [--dev]

--client adds the MCP server tia to an AI client: vscode, cursor, claude-code or codex, once each for more than one. For
Claude Code it also adds the allow rules for the projects folder. Setup checks every client it finds, and adds the server
only to one named so. It adds Claude Code's missing allow rules without --client too, where Claude Code already starts
this clone's bridge. --dev also sets up what working on this repo takes: the commit checks, and for Claude Code the
plugin, the tracked settings and the status line, which it writes without Claude Code on the PATH too. With VS Code's
command code on the PATH, setup installs the VS Code extension from the .vsix in TiaVsCode, and names this clone in VS
Code's settings (tiaCoop.clonePath); without code it skips that and says so, and nothing of it is ever missing.

Exit code 0 is done, 1 something is missing (a question may wait as well), 3 only the question about the projects root waits for an answer.

Each step looks first and returns its findings; a change it would make is a finding of its own, made when its make() is
called: here at once, in the setup window (tools\\setup\\window, Setup.wsf) when its button is pressed.
"""
import argparse
import datetime
import json
import math
import os
import re
import shutil
import subprocess
import sys
import tomllib
from pathlib import Path
from typing import Callable, NamedTuple

CLONE = Path(__file__).resolve().parents[2]
BRIDGE_SCRIPT = CLONE / 'TiaBridge' / 'TiaBridge.ps1'
BRIDGE_COMMAND = ('powershell.exe', '-NoProfile', '-STA', '-ExecutionPolicy', 'Bypass', '-File', str(BRIDGE_SCRIPT))
BRIDGE_SETTINGS = CLONE / 'TiaBridge' / 'settings.json'
TRACKED_SETTINGS = CLONE / '.claude' / 'settings.json'
HOOKS = '.githooks'
PLUGIN = 'mattpocock-skills@claude-plugins-official'
MARKETPLACE = 'anthropics/claude-plugins-official'
# Every name git reads a repo from, as git rev-parse --local-env-vars lists them (a test holds this list to git's).
# Left by a parent, git prefers them to -C: it would act on the parent's repo.
GIT_CONTEXT = ('GIT_ALTERNATE_OBJECT_DIRECTORIES', 'GIT_CONFIG', 'GIT_CONFIG_PARAMETERS', 'GIT_CONFIG_COUNT', 'GIT_OBJECT_DIRECTORY',
               'GIT_DIR', 'GIT_WORK_TREE', 'GIT_IMPLICIT_WORK_TREE', 'GIT_GRAFT_FILE', 'GIT_INDEX_FILE', 'GIT_NO_REPLACE_OBJECTS',
               'GIT_REPLACE_REF_BASE', 'GIT_PREFIX', 'GIT_SHALLOW_FILE', 'GIT_COMMON_DIR')
COMMAND_SECONDS = 300
NO_WINDOW = getattr(subprocess, 'CREATE_NO_WINDOW', 0)
OUTPUT_HEAD_LINES = 20
OUTPUT_TAIL_LINES = 10
DEPTH_LIMIT = 102  # of ConvertFrom-Json, as TiaArchiveCompare\runner\powershell_json.py has it
TOO_DEEP = f'nesting over {DEPTH_LIMIT} levels'
DEFAULT_TIA_ROOT = r'C:\Program Files\Siemens\Automation\Portal V20'  # as Get-BridgeSettings, TiaBridge\Repo.ps1
OPENNESS_GROUP = 'Siemens TIA Openness'
ARCHIVE_LIMIT = 143
ARCHIVE_PATH_AROUND_NAMES = 39  # around the project's name, which it holds twice: ConvertTo-ArchiveName, TiaBridge\Tools\Session.ps1
PROJECT_NAME_WANTED = 30


# What a finding is about: the window groups and finds them by it. A client's topic is its name as a person knows it.
TOPIC_GIT, TOPIC_HOOK, TOPIC_PLUGIN, TOPIC_TRACKED, TOPIC_STATUS, TOPIC_ROOT, TOPIC_TIA, TOPIC_GROUP, TOPIC_UV = (
    'git', 'commit hook', 'plugin', 'tracked settings', 'status line', 'projectsRoot', 'TIA Portal', 'Openness group', 'uv')
TOPIC_VSCODE, TOPIC_CURSOR, TOPIC_CLAUDE, TOPIC_CODEX = 'VS Code', 'Cursor', 'Claude Code', 'Codex'   # CLIENTS holds them
TOPIC_EXTENSION = 'VS Code extension'
PREFIXES = {'ok': 'ok       ', 'done': 'done     ', 'warning': 'warning  ', 'missing': 'missing  ', 'offer': 'found    ', 'note': '         ',
            'skipped': 'skipped  '}


class Finding:
    """One thing a step found. kind: ok, done, warning, missing, note (a line under the one before it), question,
    skipped (an optional part left out, and why: no VS Code), offer (an AI client found that has no server tia, and how
    the command adds it), or change: a change not made yet, its text saying what it changes and where; make() makes it,
    from what is there then, and gives the findings of that. A step looks only, and changes nothing until make() is
    called: setup calls it at once, the window when the person says so.

    What the window shows, written for it, as text is the command's line: shown, sentences with short paths (short());
    commands, each a command a person or the change runs, one a line; details, what changes one thing a line with full
    paths, which the window keeps one click away; label, a change's button where its topic has more than one change.
    text is the window's when a change has no shown: the command makes a change at once and prints its outcome, never
    its text."""

    def __init__(self, kind, text, topic, make=None, person_step=None, shown='', commands=(), details=(), label=''):
        self.kind, self.text, self.topic, self.make, self.person_step = kind, text, topic, make, person_step
        self.shown, self.commands, self.details, self.label = shown, list(commands), list(details), label

    def __repr__(self):
        return f'Finding({self.kind!r}, {self.text!r}, {self.topic!r})'


def counted(n, thing):
    """'1 allow rule', '6 allow rules'."""
    return f'{n} {thing}' + ('' if n == 1 else 's')


def short(path):
    """A path as the window says it: under the clone from its folder, under the user's folder from ~."""
    for base, head in ((CLONE, ''), (Path.home(), '~\\')):
        try:
            return head + str(Path(path).resolve().relative_to(Path(base).resolve()))
        except (ValueError, OSError):
            continue
    return str(path)


class Report:
    """What the run found, one line each in the order it found it, and at the end what is left for a person."""

    def __init__(self):
        self.missing = 0
        self.question = None
        self.person_steps = []
        self.flagged, self.offered = set(), set()     # the topics of a warning or a missing finding, and of an offer

    def show(self, finding):
        """Prints a finding; a change is made first, and its outcome printed."""
        if finding.kind == 'change':
            for made in finding.make():
                self.show(made)
            return
        if finding.kind == 'question':
            self.question = finding.text
            return
        if finding.kind == 'missing':
            self.missing += 1
        if finding.kind in ('warning', 'missing'):
            self.flagged.add(finding.topic)
        if finding.kind == 'offer':
            self.offered.add(finding.topic)
        if finding.person_step:
            self.person_steps.append(finding.person_step)
        print(PREFIXES[finding.kind] + finding.text)


def run(*command):
    """Exit code and output of a command; 127 when it could not run."""
    env = {k: v for k, v in os.environ.items() if k not in GIT_CONTEXT}
    try:
        # no console of its own: from the window, which has none, a console program would open one
        done = subprocess.run(command, cwd=CLONE, env=env, capture_output=True, text=True, encoding='utf-8', errors='replace',
                              stdin=subprocess.DEVNULL, timeout=COMMAND_SECONDS, creationflags=NO_WINDOW)
    except (OSError, subprocess.TimeoutExpired) as e:
        return 127, str(e)
    return done.returncode, done.stdout + done.stderr


def output_lines(output):
    """A failed command's output, indented under the line that names it: its cause can stand anywhere, and a retry's words come last.
    A real clone failure ran to some 900 lines of one error, so a long one keeps its head and tail and says how much went."""
    lines = output.strip().splitlines()
    if len(lines) > OUTPUT_HEAD_LINES + OUTPUT_TAIL_LINES:
        lines = [*lines[:OUTPUT_HEAD_LINES], f'... {len(lines) - OUTPUT_HEAD_LINES - OUTPUT_TAIL_LINES} lines left out ...', *lines[-OUTPUT_TAIL_LINES:]]
    return ''.join(f'\n         {line}' for line in lines) or ' no message'


def user_settings_file():
    return Path(os.environ.get('CLAUDE_CONFIG_DIR') or Path.home() / '.claude') / 'settings.json'


def claude_state_file():
    """Where Claude Code keeps its servers. Read without starting them: `claude mcp get` starts a bridge to check it."""
    config = os.environ.get('CLAUDE_CONFIG_DIR')
    return Path(config) / '.claude.json' if config else Path.home() / '.claude.json'


BOMS = ((b'\xef\xbb\xbf', 'utf-8'), (b'\xff\xfe\x00\x00', 'utf-32-le'), (b'\x00\x00\xfe\xff', 'utf-32-be'),
        (b'\xff\xfe', 'utf-16-le'), (b'\xfe\xff', 'utf-16-be'))


def as_windows_powershell_reads(raw):
    """Get-Content of Windows PowerShell 5.1, which the bridge reads its settings with: by the BOM, else ANSI. Its twins,
    as setup runs before the Python environment: TiaAgentStatus\\state.py and TiaArchiveCompare\\runner\\checks.py."""
    for bom, encoding in BOMS:
        if raw.startswith(bom):
            return raw[len(bom):].decode(encoding, 'replace')
    return raw.decode('mbcs', 'replace')


def read_json(path):
    """A file's object, {} when there is no file. A file that cannot be read raises ValueError, naming it: it stays as it is."""
    if not path.exists():
        return {}
    try:
        data = json.loads(path.read_bytes().decode('utf-8-sig'))
    except (OSError, ValueError) as e:
        raise ValueError(f'{path} cannot be read ({e}); fix the file, then run this again') from e
    if not isinstance(data, dict):
        raise ValueError(f'{path} is not a JSON object; fix the file, then run this again')
    return data


def folded(name):
    """A name as the bridge compares the names of its settings, without case (StringComparison.OrdinalIgnoreCase): each
    character's own upper case, where that is one character and not an ASCII one for a character outside ASCII. Its
    twins: TiaAgentStatus\\state.py and TiaArchiveCompare\\runner\\powershell_json.py."""
    def upper(c):
        u = c.upper()
        return u if len(u) == 1 and (u >= '\x80' or c < '\x80') else c
    return ''.join(upper(c) for c in name)


def spelled(settings, name):
    """The name as the settings spell it, whatever its case, else as given."""
    return next((n for n in settings if folded(n) == folded(name)), name)


def refused_in(value, depth=1):
    """Why the bridge refuses a parsed JSON value, '' when it takes it: nesting over DEPTH_LIMIT levels, an empty name,
    or two names that differ in case only, in the value or anywhere inside it. Its twin: TiaAgentStatus\\state.py."""
    if depth > DEPTH_LIMIT:
        return TOO_DEEP
    if isinstance(value, list):
        return next(filter(None, (refused_in(item, depth + 1) for item in value)), '')
    if not isinstance(value, dict):
        return ''
    seen = {}
    for name in value:
        first = seen.setdefault(folded(name), name)
        if first != name:
            return f'two names that differ in case only, {first} and {name}'
        if name == '':
            return 'an empty name'
    return next(filter(None, (refused_in(member, depth + 1) for member in value.values())), '')


def blank(text):
    """A text the bridge takes for an empty file. The four separators U+001C to U+001F are white space to Python and
    not to .NET, which refuses a file of them. Its twin: TiaAgentStatus\\state.py."""
    return not text.strip() and not any('\x1c' <= c <= '\x1f' for c in text)


class TooLarge(ValueError):
    """A number of the settings that overflows a double, which the bridge refuses the file for."""


def number(token):
    """A JSON number as json.loads makes it, TooLarge where it makes infinity of it. Its twin: TiaAgentStatus\\state.py."""
    if math.isinf(float(token)):
        raise TooLarge(f'the number {token}, too large for it')
    return int(token) if token.lstrip('-').isdigit() else float(token)


def read_bridge_settings():
    """The bridge's settings, decoded as the bridge decodes them; Claude Code's files are UTF-8 (read_json). {} without a
    file, and for an empty file or a value that is no object, where the bridge runs on its defaults. Strict JSON only:
    what else the bridge takes (single quotes, names without quotes) raises ValueError, naming the file, as does what
    the bridge refuses in strict JSON: a number too large for a double (number), deep nesting and names (refused_in). A
    name has one value then, whatever its case (spelled). Its twin: bridge_settings, TiaAgentStatus\\state.py."""
    if not BRIDGE_SETTINGS.exists():
        return {}
    try:
        text = as_windows_powershell_reads(BRIDGE_SETTINGS.read_bytes())
        settings = json.loads(text, parse_float=number, parse_int=number) if not blank(text) else None
        refused = refused_in(settings)
    except TooLarge as e:
        refused = str(e)
    except RecursionError:      # deeper than Python parses
        refused = TOO_DEEP
    except (OSError, ValueError) as e:
        raise ValueError(f'{BRIDGE_SETTINGS} cannot be read ({e}); fix the file, then run this again') from e
    if refused:
        raise ValueError(f'{BRIDGE_SETTINGS} holds {refused}, which the bridge refuses; fix the file, then run this again')
    return settings if isinstance(settings, dict) else {}


def replace_file(path, data):
    """The bytes written to a file beside the path, then put in its place: no reader sees half of them."""
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_name(path.name + '.setup')
    temp.write_bytes(data)
    os.replace(temp, path)


def write_json(path, data, ascii_only):
    replace_file(path, (json.dumps(data, indent=2, ensure_ascii=ascii_only) + '\n').encode('utf-8'))


def uv_path():
    """uv as a double-click finds it: on the PATH, else where its installer puts it, which a PATH read before the install
    lacks. setup.ps1 and Setup.wsf look for it themselves, as they run before this Python does."""
    found = shutil.which('uv')
    if found:
        return found
    installed = Path(os.environ.get('USERPROFILE') or Path.home()) / '.local' / 'bin' / 'uv.exe'
    return str(installed) if installed.exists() else None


def uv_step():
    if uv_path():
        return [Finding('ok', 'uv', TOPIC_UV, shown='Found.')]
    return [Finding('missing', 'uv, which makes the Python environment of this repo: install it (https://docs.astral.sh/uv/)', TOPIC_UV,
                    shown='Not found. Install it as https://docs.astral.sh/uv/ says, then open Setup again.')]


# A new terminal opens in a folder of its own, where the relative path to setup.ps1 leads nowhere. pushd, not cd: cmd's cd
# stays on the drive it is on, and pushd changes the drive in cmd, Windows PowerShell and Git Bash alike.
PUSHD_CLONE = f'pushd "{CLONE}"'
IN_A_NEW_TERMINAL = f'then open a new terminal, {PUSHD_CLONE} and run this again'


def git_step():
    if shutil.which('git'):
        return [Finding('ok', 'git', TOPIC_GIT, shown='On the PATH.')]
    return [Finding('missing', f'git: install it (https://git-scm.com/downloads/win), {IN_A_NEW_TERMINAL}', TOPIC_GIT,
                    shown='Not found. Install it from https://git-scm.com/downloads/win, then open Setup again.')]


HOOK_COMMAND = f'git -C "{CLONE}" config core.hooksPath {HOOKS}'


def hook_step(write=False):
    if not shutil.which('git'):
        return []
    code, value = run('git', 'config', '--local', '--get', 'core.hooksPath')
    value = value.strip()
    if value == HOOKS:
        return [Finding('ok', f'commit hook: core.hooksPath is {HOOKS}', TOPIC_HOOK)]
    if code == 0:
        return [Finding('missing', f'commit hook: core.hooksPath is {value}, so the checks in {HOOKS} do not run on a commit; left as it is. They run after: {HOOK_COMMAND}', TOPIC_HOOK)]
    if not write:
        return [Finding('change', f'commit hook: sets core.hooksPath to {HOOKS} in the git settings of {CLONE} ({HOOK_COMMAND}), so a commit runs the checks in {HOOKS}',
                        TOPIC_HOOK, lambda: hook_step(write=True))]
    code, output = run('git', 'config', '--local', 'core.hooksPath', HOOKS)
    if code:
        return [Finding('missing', f'commit hook: without core.hooksPath a commit skips the checks, and setting it failed:{output_lines(output)}', TOPIC_HOOK)]
    return [Finding('done', f'commit hook: core.hooksPath set to {HOOKS}', TOPIC_HOOK)]


def value_text(value):
    """A value of a person's file as setup names it: TOML's dates and times as TOML writes them, any other as JSON."""
    if isinstance(value, (datetime.date, datetime.time)):
        return value.isoformat()
    return json.dumps(value, ensure_ascii=False, default=str)


def dict_or_empty(value):
    """An object of a person's file, {} for a value of another type, where setup reads its names."""
    return value if isinstance(value, dict) else {}


# The one form of an entry tia that setup reads, the one it writes and its texts give a person to paste.
THIS_CLONES = subprocess.list2cmdline(BRIDGE_COMMAND)


def there(entry):
    """A client's entry tia is there: a value of any type, an empty one too. A missing key or null is none. Every place
    that asks whether an entry is there asks this. Claude Code's entries of its state, your Windows user's and each
    folder's, come through Claude Code's reader (claude_entry) first; the clone's .mcp.json, VS Code's, Cursor's and
    Codex's do not."""
    return entry is not None


def is_server(entry):
    """An entry tia that setup reads as a server: an object with a command that is a text and not empty, for every
    client; Codex's table is asked only once Codex loads it (codex_refusal). said_of reads an entry by it."""
    return isinstance(entry, dict) and isinstance(entry.get('command'), str) and entry['command'] != ''


def claude_entry(entry):
    """An entry tia of Claude Code's state as claude 2.1.332 reads it: "", 0 and false as null, over each of which mcp add
    writes and in each of which mcp remove finds no server; {} and [] are there."""
    return None if isinstance(entry, (str, int, float)) and not entry else entry


def is_this_clone(entry):
    """The entry is this clone's bridge. Setup reads the one form it writes (BRIDGE_COMMAND): a type stdio or none,
    powershell.exe and its parameters in any case, then this clone's script as text, with case, the kind of slash, . and
    .. and doubled slashes set aside (same_path). Nothing is read from the disk, so no link and no short name is followed."""
    if not isinstance(entry, dict):
        return False
    command, args = entry.get('command'), entry.get('args')
    return (entry.get('type', 'stdio') == 'stdio' and 'url' not in entry and isinstance(command, str) and command.lower() == BRIDGE_COMMAND[0]
            and isinstance(args, list) and len(args) == len(BRIDGE_COMMAND) - 1 and all(isinstance(a, str) for a in args)
            and [a.lower() for a in args[:-1]] == [a.lower() for a in BRIDGE_COMMAND[1:-1]] and same_path(args[-1], BRIDGE_SCRIPT))


def names_the_bridge(entry):
    """An entry that is not this clone's and names TiaBridge.ps1 somewhere in its value."""
    return not is_this_clone(entry) and BRIDGE_SCRIPT.name.lower() in value_text(entry).lower()


def written(entry):
    """An entry tia as a person reads it: its command line, else its JSON."""
    args = entry.get('args', []) if isinstance(entry, dict) else None
    if isinstance(entry, dict) and isinstance(entry.get('command'), str) and isinstance(args, list) and all(isinstance(a, str) for a in args):
        return subprocess.list2cmdline([entry['command'], *args])
    return value_text(entry)


THIS_CLONES_BRIDGE = "this clone's bridge"


class Said(NamedTuple):
    """What an entry tia that is there is. kind, in the order setup reads it: 'none', no server setup reads (is_server);
    'this', this clone's (is_this_clone); 'unsure', one that names TiaBridge.ps1 (names_the_bridge), which setup cannot
    tell; 'other', another command. line: what a line says after "tia"; shown: what the window says after "tia is";
    detail: "is <value>" or "runs <value>", after "tia"."""
    kind: str
    line: str
    shown: str
    detail: str


def said_of(entry, off=False):
    """What an entry tia that is there is, and only that: this clone's bridge; for any other server (is_server) the
    command it runs; for any other value the value, which setup cannot read as a server. off: tia is turned off there,
    said after it. Nothing of what a session or a client does with it: that is the client's verdict."""
    value, then = written(entry), ', turned off' if off else ''
    if not is_server(entry):
        return Said('none', f'is {value}, which setup cannot read as a server{then}', f'{value}, which setup cannot read as a server{then}', f'is {value}')
    if is_this_clone(entry):
        return Said('this', f'is {THIS_CLONES_BRIDGE}{then}', f'{THIS_CLONES_BRIDGE}{then}', f'runs {value}')
    if names_the_bridge(entry):
        return Said('unsure', f'runs {value}{then}', f"a server setup cannot tell is this clone's{then}", f'runs {value}')
    return Said('other', f'runs {value}{then}', f"a server that is not this clone's{then}", f'runs {value}')


def fact(topic, where, entry, off=False, shown_where=None):
    """The fact line of one entry tia that is there, a note under its client's verdict: where it is and what it is
    (said_of), nothing else. where: as "in this folder"; shown_where: the same for the window, where it differs. entry:
    None for a folder that has tia turned off and no entry of its own."""
    place = shown_where or where
    place = place[:1].upper() + place[1:]
    if not there(entry):
        return Finding('note', f'{topic}: {where}, tia is turned off', topic, shown=f'{place}, tia is turned off.')
    said = said_of(entry, off)
    return Finding('note', f'{topic}: {where}, tia {said.line}', topic, shown=f'{place}, tia is {said.shown}.', details=[f'{place}, tia {said.detail}.'])


SET_UP = 'Set up for this clone.'      # the window's words of an ok verdict


REMOVE_USER = 'claude mcp remove --scope user tia'
REMOVE_LOCAL = 'claude mcp remove --scope local tia'    # of the folder it runs in
AGAIN_CLAUDE = 'then run this again with --client claude-code'


def in_a_terminal(*commands):
    """Commands a person runs one after the other, from wherever they stand."""
    return 'in a terminal, ' + ', then '.join(commands)


def add_server(claude, scope, done_text):
    code, output = run(claude, 'mcp', 'add', '--scope', scope, 'tia', '--', *BRIDGE_COMMAND)
    if code:
        return [Finding('missing', f'Claude Code: MCP server tia: claude mcp add failed:{output_lines(output)}', TOPIC_CLAUDE)]
    return [Finding('done', done_text, TOPIC_CLAUDE)]


def server_change(claude, scope, plan, write, done_text, now='Not registered.', chosen=True):
    """now: the row's first sentence in the window, what is registered for this clone before the change. chosen:
    --client claude-code names it, or the window shows Claude Code found; else what the command would add, as an offer."""
    if write:
        return add_server(claude, scope, done_text)
    command = subprocess.list2cmdline(['claude', 'mcp', 'add', '--scope', scope, 'tia', '--', *BRIDGE_COMMAND])
    if not chosen:
        return [Finding('offer', f'Claude Code: no MCP server tia of this clone {plan}. --client claude-code adds it: {command}', TOPIC_CLAUDE)]
    return [Finding('change', f'Claude Code: MCP server tia: registers it {plan}: {command}. Claude Code keeps it in {claude_state_file()}', TOPIC_CLAUDE,
                    lambda: server_step(claude, write=True), commands=[command],
                    shown=f'{now} Register adds it {plan}, in {short(claude_state_file())}, with:')]


class ClaudeTia(NamedTuple):
    """Claude Code's entries tia, as its state holds them: your Windows user's and this folder's, None for none; whether
    this folder has it turned off; and [(key, its tia or None, turned off)] for each other spelling of this folder."""
    user: object
    local: object
    off: bool
    spellings: list


def folder_tia(folder):
    """(the tia of a folder of Claude Code's state, None for none; whether the folder has it turned off)."""
    folder = dict_or_empty(folder)
    disabled = folder.get('disabledMcpServers')
    return claude_entry(dict_or_empty(folder.get('mcpServers')).get('tia')), isinstance(disabled, list) and 'tia' in disabled


def claude_tia(state):
    """Claude Code's entries tia in its state. Claude Code keeps a folder's under the path a session was started in, with
    forward slashes and the drive in capitals, and a session reads that key only: one in another case is read by a session
    started in that spelling. This folder's are under the key of setup's spelling of the clone, which claude mcp add
    writes, as setup runs it in the clone; the other spellings are each such key that is this folder as text, with case,
    ., .. and doubled slashes set aside (same_path). A link or a short name of the folder is not followed."""
    projects = dict_or_empty(state.get('projects'))
    here = CLONE.as_posix()
    local, off = folder_tia(projects.get(here))
    spellings = [(key, *folder_tia(folder)) for key, folder in projects.items()
                 if key != here and '\\' not in key and not key.endswith('/') and not key[:1].islower() and same_path(key, CLONE)]
    return ClaudeTia(claude_entry(dict_or_empty(state.get('mcpServers')).get('tia')), local, off, spellings)


def claude_facts(tia, project):
    """A fact line for each of Claude Code's entries tia that is there, and for each folder that has tia turned off: your
    Windows user's, this folder's, each other spelling of this folder's and this clone's .mcp.json's. No step is given
    for a spelling."""
    found = [fact(TOPIC_CLAUDE, 'for your Windows user', tia.user)] if there(tia.user) else []
    places = [('in this folder', tia.local, tia.off), *((f'in {key}, this folder in another spelling', entry, off) for key, entry, off in tia.spellings)]
    found += [fact(TOPIC_CLAUDE, where, entry, off) for where, entry, off in places if there(entry) or off]
    mcp = CLONE / '.mcp.json'
    return found + ([fact(TOPIC_CLAUDE, f'in {mcp}', project, shown_where="in this clone's .mcp.json")] if there(project) else [])


def claude_here():
    """(this folder's entry tia where it is there, else your Windows user's, None for none; whether this folder has tia
    turned off). None for a state it cannot read."""
    try:
        tia = claude_tia(read_json(claude_state_file()))
    except ValueError:
        return None
    return (tia.local if there(tia.local) else tia.user), tia.off


def claude_project_tia():
    """The entry tia of this clone's .mcp.json, Claude Code's project scope, as the file holds it; None for none, or a file
    it cannot read."""
    try:
        servers = read_settings(CLONE / '.mcp.json')[0].get('mcpServers')
    except ValueError:
        return None
    return servers.get('tia') if isinstance(servers, dict) else None


def server_step(claude, write=False, chosen=True):
    """Claude Code's server tia: its verdict (registration), and where this folder has tia turned off no ok and the step
    to turn it on; then a fact line for each entry that is there (claude_facts). chosen: --client claude-code names it,
    or the window shows Claude Code found; else a change is only offered. write: the change only, made."""
    try:
        state = read_json(claude_state_file())
    except ValueError as e:
        return [Finding('missing' if chosen else 'warning', f'Claude Code: MCP server tia: {e}', TOPIC_CLAUDE, shown=f'{short(claude_state_file())} cannot be read: fix it, then press Refresh.',
                        details=[str(e)])]
    tia, project = claude_tia(state), claude_project_tia()
    found = registration(claude, tia.user, tia.local, write, chosen, project)
    if write:
        return found
    if tia.off:
        found = [f for f in found if f.kind != 'ok']
        found.append(Finding('warning', f'Claude Code: MCP server tia: to turn it on in this folder: /mcp in a session started in {CLONE}', TOPIC_CLAUDE,
                             shown=f'To turn it on in this folder, use /mcp in a session started in {CLONE}, then press Refresh.'))
    return found + claude_facts(tia, project)


# One sentence beside the verdict ok, where this clone's .mcp.json has another tia: no file shows whether a person has
# approved that one, so setup says ok and what taking it out does.
MCP_JSON_KEEPS = f"Taking tia out of {CLONE / '.mcp.json'} keeps this clone's bridge the one that starts here"
MCP_JSON_KEEPS_SHOWN = "Taking tia out of .mcp.json keeps this clone's bridge the one that starts here."


def registration(claude, user, local, write, chosen, project=None):
    """Claude Code's verdict on its server tia, from your Windows user's entry and this folder's, this folder's first:
    ok only where that one is this clone's, or is none and the user's is, with a choice after it where one stands; else
    the steps. project: the clone's .mcp.json's, for the one sentence beside ok where it is another. User scope for the
    first clone. A second clone, or any clone whose user entry is not its own, takes the name for its own folder: the
    user's stays, and no question stops the setup. With a stand-in server, `claude mcp list` started only the local definition in that folder and only the user
    one elsewhere; a real session has not been tried."""
    if there(local) and not is_this_clone(local):
        too = ' too' if is_this_clone(user) else ''     # with too, yours is this clone's: once this folder's is out, nothing is left to add
        again, refresh = ('then run this again', 'then press Refresh') if too else (AGAIN_CLAUDE, 'then press Refresh and Register')
        return [Finding('missing' if chosen else 'warning', f"Claude Code: MCP server tia of this folder stays as it is. To start this clone here{too}: "
                        f'{in_a_terminal(PUSHD_CLONE, REMOVE_LOCAL)}, {again}', TOPIC_CLAUDE,
                        shown=f"This folder's MCP server tia stays as it is. To start this clone here{too}, run these in a terminal, {refresh}:",
                        commands=[PUSHD_CLONE, REMOVE_LOCAL])]
    add = subprocess.list2cmdline(['claude', 'mcp', 'add', '--scope', 'user', 'tia', '--', *BRIDGE_COMMAND])
    if not there(user) and there(local):
        return [Finding('ok', f"Claude Code: MCP server tia. To have this clone's for your Windows user too, for sessions in other folders: {in_a_terminal(add)}",
                        TOPIC_CLAUDE, commands=[add], shown=f"{SET_UP} To have this clone's for your Windows user too, for sessions in other folders, "
                                                            'run this in a terminal, then press Refresh:')]
    if not there(user):
        return server_change(claude, 'user', 'for your Windows user', write, 'Claude Code: MCP server tia registered, user scope', chosen=chosen)
    if is_this_clone(user):
        keeps = not there(local) and there(project) and not is_this_clone(project)
        return [Finding('ok', 'Claude Code: MCP server tia' + (f'. {MCP_JSON_KEEPS}' if keeps else ''), TOPIC_CLAUDE,
                        shown=SET_UP + (f' {MCP_JSON_KEEPS_SHOWN}' if keeps else ''))]
    choice = f"To have this clone's for all folders, in place of the tia of your Windows user: {in_a_terminal(REMOVE_USER, add)}, then run this again"
    if not there(local):
        return server_change(claude, 'local', "for this folder only, beside your Windows user's", write,
                             f'Claude Code: MCP server tia registered for this folder. {choice}', now='Not registered for this folder.', chosen=chosen)
    return [Finding('ok', f'Claude Code: MCP server tia. {choice}', TOPIC_CLAUDE, commands=[REMOVE_USER, add],
                    shown=f"{SET_UP} To have this clone's for all folders, in place of the tia of your Windows user, run these in a terminal, then press Refresh:")]


def plugin_installed(claude):
    """Claude Code has been seen to add an entry of project scope for clones and worktrees where sessions ran: only one of user scope serves every clone."""
    code, output = run(claude, 'plugin', 'list', '--json')
    if code:
        return False
    try:
        return any(p.get('id') == PLUGIN and p.get('scope') == 'user' for p in json.loads(output))
    except (ValueError, AttributeError):
        return False


PLUGIN_COMMANDS = (('adding its marketplace', ('plugin', 'marketplace', 'add', MARKETPLACE)), ('installing it', ('plugin', 'install', PLUGIN, '--scope', 'user')))


def plugin_step(claude, write=False):
    """Looking asks claude plugin list; the change does not ask again, and installing an installed plugin is no harm."""
    if not write:
        if plugin_installed(claude):
            return [Finding('ok', f'plugin {PLUGIN}', TOPIC_PLUGIN)]
        commands = [subprocess.list2cmdline(['claude', *command]) for _, command in PLUGIN_COMMANDS]
        return [Finding('change', f'plugin {PLUGIN}: installs it for your Windows user: {" and ".join(commands)}', TOPIC_PLUGIN,
                        lambda: plugin_step(claude, write=True))]
    for what, command in PLUGIN_COMMANDS:
        code, output = run(claude, *command)
        if code:
            return [Finding('missing', f'plugin {PLUGIN}: {what} failed:{output_lines(output)}', TOPIC_PLUGIN)]
    return [Finding('done', f'plugin {PLUGIN} installed, user scope', TOPIC_PLUGIN)]


def tracked_settings_step():
    """A plugin command of project scope rewrites this tracked file, and has been seen to empty it."""
    try:
        settings = read_json(TRACKED_SETTINGS)
    except ValueError as e:
        return [Finding('missing', f'.claude/settings.json: {e}', TOPIC_TRACKED)]
    found = []
    if not dict_or_empty(settings.get('enabledPlugins')).get(PLUGIN):
        found.append(Finding('missing', f'.claude/settings.json does not enable {PLUGIN}, so a Claude Code session here goes without it. To bring it back: {RESTORE_TRACKED}', TOPIC_TRACKED))
    if not str(dict_or_empty(settings.get('env')).get('LANG', '')).upper().replace('-', '').endswith('UTF8'):
        found.append(Finding('missing', '.claude/settings.json sets no LANG of UTF-8 for a Claude Code session here, and without one the grep of Git Bash aborts '
                             f'on -i with fixed strings. To bring it back: {RESTORE_TRACKED}', TOPIC_TRACKED))
    return found


RESTORE_TRACKED = f'git -C "{CLONE}" restore .claude/settings.json'


def is_full_path(text):
    return isinstance(text, str) and '"' not in text and bool(re.match(r'^[A-Za-z]:[\\/]', text))


class NotAFullPath(ValueError):
    """A folder that is no full path on a drive; text is what was given."""

    def __init__(self, text):
        super().__init__(f'{text} is not a full path on a drive. Give one such as --projects-root "C:\\TIA-Projects"')
        self.text = text


def normal_root(text):
    """The folder as it is stored: with an upper-case drive letter and one kind of slash."""
    if not is_full_path(text):
        raise NotAFullPath(text)
    path = os.path.normpath(text)
    return path[0].upper() + path[1:]


def same_path(a, b):
    """The same path as text, with case, the kind of slash, . and .. and doubled slashes set aside; nothing is read from the disk."""
    return os.path.normcase(os.path.normpath(a)) == os.path.normcase(os.path.normpath(b))


def forward_slashes(root):
    return root.replace('\\', '/').rstrip('/')


def allow_rules(root):
    """Read, edit and git under the folder. Claude Code takes one rule per tool, so "the rule" is these together."""
    forward = forward_slashes(root)
    posix = '/' + forward[0].lower() + forward[2:]
    rules = [f'Read(/{posix}/**)', f'Edit(/{posix}/**)']
    for tool in ('Bash', 'PowerShell'):
        rules += [f'{tool}(git -C {forward}/*)', f'{tool}(git -C "{forward}/*)']
    return rules


def ensure_allow_list(user, user_file):
    permissions = user.setdefault('permissions', {})
    allow = permissions.setdefault('allow', []) if isinstance(permissions, dict) else None
    if not isinstance(allow, list):
        raise ValueError(f'{user_file} holds no list at permissions.allow; fix the file, then run this again')
    return allow


STATUS_PYTHON = '/.venv/Scripts/python.exe'
STATUS_TOOL = '/TiaAgentStatus'
# A word Git Bash reads as written: in double quotes, with a backslash before each $, backtick, " and \ it holds; or bare, of
# characters bash leaves alone.
BASH_WORD = r'"(?:[^"\\$`]|\\.)*"|[\w/.:-]+'
STATUS_PATTERN = re.compile(rf'(?P<python>{BASH_WORD}) -X utf8 (?P<tool>{BASH_WORD}) statusline')


def bash_quoted(text):
    return '"' + re.sub(r'([$`"\\])', r'\\\1', text) + '"'


def bash_word(word):
    return re.sub(r'\\([$`"\\])', r'\1', word[1:-1]) if word.startswith('"') else word


def status_command(clone):
    """In double quotes, escaped where bash needs it, with forward slashes: Claude Code runs it through Git Bash on Windows. clone_of reads it back."""
    forward = forward_slashes(str(clone))
    return f'{bash_quoted(forward + STATUS_PYTHON)} -X utf8 {bash_quoted(forward + STATUS_TOOL)} statusline'


def clone_of(status_line):
    """The clone whose TIA row a statusLine entry runs, as Git Bash reads it: as status_command writes it, or as the README had
    it by hand, without quotes. Its python must be of the same clone. None for another command or one Git Bash changes."""
    command = status_line.get('command') if isinstance(status_line, dict) else None
    found = STATUS_PATTERN.fullmatch(command.strip()) if isinstance(command, str) else None
    if not found:
        return None
    python, tool = (bash_word(found[word]).replace('\\', '/') for word in ('python', 'tool'))  # only a quoted word holds a backslash
    if not (python.endswith(STATUS_PYTHON) and tool.endswith(STATUS_TOOL)):
        return None
    # with the slash before the tail: D: alone is the folder in use on that drive, D:/ its root
    python_clone = os.path.normpath(python[:len(python) - len(STATUS_PYTHON) + 1])
    clone = os.path.normpath(tool[:len(tool) - len(STATUS_TOOL) + 1])
    return clone if same_path(python_clone, clone) else None


def status_line_step(write=False):
    user_file = user_settings_file()
    try:
        user = read_json(user_file)
    except ValueError as e:
        return [Finding('missing', f'status line: {e}', TOPIC_STATUS)]
    clone = clone_of(user.get('statusLine'))
    if clone and same_path(clone, CLONE):
        return [Finding('ok', f'status line: the TIA row, in {user_file}', TOPIC_STATUS)]
    if clone:
        return [Finding('ok', f"status line: the TIA row of {clone}, left as it is. To make it this clone's: remove statusLine from {user_file}, then run this again with --dev", TOPIC_STATUS)]
    if 'statusLine' in user:
        return [Finding('ok', f'status line: your own, left as it is. For the TIA row in it too, it can run {status_command(CLONE)}, '
                        f'which prints the row or nothing: "Status line" in {CLONE / "TiaAgentStatus" / "README.md"}', TOPIC_STATUS)]
    if not write:
        return [Finding('change', f'status line: adds the TIA row to Claude Code, as statusLine in {user_file}: {status_command(CLONE)}', TOPIC_STATUS,
                        lambda: status_line_step(write=True))]
    user['statusLine'] = {'type': 'command', 'command': status_command(CLONE), 'refreshInterval': 5}
    try:
        write_json(user_file, user, ascii_only=False)
    except OSError as e:
        return [Finding('missing', f'status line: writing failed: {e}', TOPIC_STATUS)]
    return [Finding('done', f'status line: the TIA row, in {user_file}', TOPIC_STATUS)]


def default_projects_root():
    return str(Path.home() / 'TIA-Projects')


def long_path_warning(root, subject='projectsRoot is long'):
    """The warning on a folder that leaves little room for a project's name in an archive path, '' for one that does not.
    subject: how it starts; the window's says "This folder's path is long"."""
    room = (ARCHIVE_LIMIT - len(root.rstrip('\\')) - ARCHIVE_PATH_AROUND_NAMES) // 2
    if room < PROJECT_NAME_WANTED:
        return f'{subject}: TIA refuses an archive path over {ARCHIVE_LIMIT} characters, and this folder leaves room for a project name of {max(room, 0)} characters'
    return ''


WINDOW_LONG_PATH = "This folder's path is long"


def stored_root(bridge):
    """(name, the stored folder or None, no_folder): no_folder is the JSON of a value that names no folder (no text, or an
    empty one, which the bridge takes over its default), '' for any other."""
    name = spelled(bridge, 'projectsRoot')
    stored = bridge.get(name)
    no_folder = json.dumps(stored) if name in bridge and not (stored and isinstance(stored, str)) else ''
    return name, None if no_folder else stored, no_folder


def moved_rules(stored, root):
    """Claude Code's allow rules on the old folder moved to the new one: (user file, its settings, the list as it is, the list
    after), or None where no old folder is stored or its settings hold none of its rules, as with no Claude Code.
    ValueError for settings it cannot read."""
    if not (stored and is_full_path(stored)):
        return None
    user_file = user_settings_file()
    user = read_json(user_file)
    permissions = user.get('permissions')
    allow = permissions.get('allow') if isinstance(permissions, dict) else None
    old = allow_rules(normal_root(stored))
    if not isinstance(allow, list) or not any(r in allow for r in old):
        return None
    kept = [r for r in allow if r not in old]
    return user_file, user, allow, kept + [r for r in allow_rules(root) if r not in kept]


def projects_root_step(answer=None, write=False):
    """Stores the answer in the bridge's settings. A new folder takes Claude Code's allow rules of the old one with it, where
    its settings hold them; claude_rules_step adds them for a client that has none. Bridge settings that cannot be read
    stop it with nothing written. Claude Code's settings that cannot be read stay as they are: the folder is saved, and its
    preview and its result say the rules did not move."""
    try:
        bridge = read_bridge_settings()
        name, stored, no_folder = stored_root(bridge)
        root = normal_root(answer or stored) if answer or stored else None
    except ValueError as e:
        shown = (f'{e.text} is not a full path on a drive, such as C:\\TIA-Projects.' if isinstance(e, NotAFullPath)
                 else f'{short(BRIDGE_SETTINGS)} cannot be read: fix it, then press Refresh.')
        return [Finding('missing', f'projectsRoot: {e}', TOPIC_ROOT, shown=shown, details=[] if isinstance(e, NotAFullPath) else [str(e)])]
    if not root:
        question = ((f'{BRIDGE_SETTINGS} holds {no_folder} as projectsRoot, which names no folder. ' if no_folder else '')
                    + f'Where should the project repos live? The default is {default_projects_root()}.')
        return [Finding('question', question + ' Ask the user, then run this again with --projects-root "<path>", the default too.', TOPIC_ROOT,
                        shown='Not set yet.' + (f' {short(BRIDGE_SETTINGS)} holds {no_folder}, which names no folder.' if no_folder else ''))]
    changed = not (stored and same_path(stored, root))
    if not changed:
        root = normal_root(stored)
    move, unmoved = None, ''
    if changed:
        try:
            move = moved_rules(stored, root)
        except ValueError as e:
            unmoved = str(e)
    if changed and not write:
        shown = f'Not saved. Save writes:\nFolder: {root}' + (f' (in place of {stored})' if stored else '') + f'\nSaved in: {short(BRIDGE_SETTINGS)}'
        details = [f'{BRIDGE_SETTINGS}: projectsRoot = {root}']
        if move:
            user_file, _, allow, updated = move
            shown += f"\nClaude Code's allow rules on the old folder move to this one, in {short(user_file)}."
            details += [f'{user_file}, permissions.allow:'] + [f'+ {r}' for r in updated if r not in allow] + [f'- {r}' for r in allow if r not in updated]
        if unmoved:
            shown += f"\nClaude Code's allow rules on the old folder do not move: {short(user_settings_file())} cannot be read."
            details.append(unmoved)
        return [Finding('change', shown, TOPIC_ROOT, lambda: projects_root_step(answer, write=True), shown=shown, details=details)]
    try:
        if changed:
            bridge[name] = root      # never a second spelling: the bridge refuses two
            write_json(BRIDGE_SETTINGS, bridge, ascii_only=True)  # Windows PowerShell 5.1 reads a file with no byte order mark as ANSI
        if move:
            user_file, user, _, updated = move
            user['permissions']['allow'] = updated
            write_json(user_file, user, ascii_only=False)
    except OSError as e:
        return [Finding('missing', f'projectsRoot: writing failed: {e}', TOPIC_ROOT)]
    if not changed:
        found = [Finding('ok', f'projectsRoot {stored}. To change it: --projects-root "<path>"', TOPIC_ROOT, shown=f'Folder: {stored}')]
    elif stored:
        found = [Finding('done', f'projectsRoot changed from {stored} to {root}. No repo moved: those in the old folder stay there. A bridge already running keeps the old value until it restarts', TOPIC_ROOT)]
        if move:
            found.append(Finding('done', f"Claude Code's allow rules moved from {stored} to {root}, in {move[0]}. Another clone on the old folder loses them, as they are per user: run setup in it to bring them back", TOPIC_ROOT))
        if unmoved:
            found.append(Finding('warning', f"Claude Code's allow rules on {stored} were not moved: {unmoved}", TOPIC_ROOT))
    else:
        found = [Finding('done', f'projectsRoot {root}, in {BRIDGE_SETTINGS}' + (f', in place of {no_folder}, which named no folder' if no_folder else ''), TOPIC_ROOT)]
    found.append(Finding('note', f'Setup makes no folder there: the bridge makes {root}\\_bridge\\sessions when a client runs it.', TOPIC_ROOT,
                         shown='The bridge makes its sessions folder there, _bridge\\sessions, when a client runs it.'))
    warning = long_path_warning(root)
    return found + ([Finding('warning', warning, TOPIC_ROOT, shown=long_path_warning(root, WINDOW_LONG_PATH) + '.')] if warning else [])


def claude_rules_step(write=False):
    """Claude Code's allow rules for read, edit and git in the projects folder, in its user settings: without them it asks
    for each. Nothing while no folder is stored, or while the bridge's settings cannot be read: projects_root_step says so."""
    try:
        _, stored, _ = stored_root(read_bridge_settings())
        root = normal_root(stored) if stored and is_full_path(stored) else None
    except ValueError:
        return []
    if not root:
        return []
    user_file = user_settings_file()
    try:
        user = read_json(user_file)
        allow = ensure_allow_list(user, user_file)
    except ValueError as e:
        return [Finding('missing', f'Claude Code allow rules: {e}', TOPIC_CLAUDE, shown=f'{short(user_file)} cannot be read: fix it, then press Refresh.', details=[str(e)])]
    rules = allow_rules(root)
    lacking = [r for r in rules if r not in allow]
    git_form = f'git -C "{forward_slashes(root)}/<repo>"'
    listed = [f'{user_file}, permissions.allow:', *rules, f'Git runs without asking when written as {git_form}; with a backslash or a cd first it asks.']
    if lacking and not write:
        return [Finding('change', f'Claude Code allow rules: adds {counted(len(lacking), "allow rule")} for read, edit and git in {root}, in {user_file}', TOPIC_CLAUDE,
                        lambda: claude_rules_step(write=True), label='Add rules',
                        shown=f'It may not read, edit and use git in the project repos folder yet. Add rules writes {counted(len(lacking), "allow rule")} in {short(user_file)}.',
                        details=[f'{user_file}, permissions.allow:', *(f'+ {r}' for r in lacking)])]
    if lacking:
        user['permissions']['allow'] = allow + lacking
        try:
            write_json(user_file, user, ascii_only=False)
        except OSError as e:
            return [Finding('missing', f'Claude Code allow rules: writing failed: {e}', TOPIC_CLAUDE)]
    return [Finding('done' if lacking else 'ok', f'Claude Code allow rules for read, edit and git in {root}, in {user_file}. Git goes by {git_form}: with a backslash or a cd first it asks', TOPIC_CLAUDE,
                    shown=f'It may read, edit and use git in the project repos folder: {counted(len(rules), "allow rule")}, in {short(user_file)}.', details=listed)]


def tia_step():
    """As the bridge finds it: tiaRoot of its settings, the Openness API of V20 under it (Import-Openness, TiaBridge\\Tia.ps1)."""
    try:
        bridge = read_bridge_settings()
    except ValueError:
        return []  # projects_root_step names the file
    name = spelled(bridge, 'tiaRoot')
    tia_root = bridge.get(name, DEFAULT_TIA_ROOT)
    if not (tia_root and isinstance(tia_root, str)):    # the bridge takes it over its default
        return [Finding('missing', f'TIA Portal V20 with TIA Openness: {BRIDGE_SETTINGS} holds {json.dumps(tia_root)} as tiaRoot, which names no folder', TOPIC_TIA,
                        shown=f'tiaRoot in {short(BRIDGE_SETTINGS)} names no folder. Set it to the folder of TIA Portal V20, or take it out for the default, {DEFAULT_TIA_ROOT}.',
                        person_step=f'Set tiaRoot in {BRIDGE_SETTINGS} to the folder of TIA Portal V20, or take it out for the default, {DEFAULT_TIA_ROOT}.')]
    if (Path(tia_root) / 'PublicAPI' / 'V20' / 'Siemens.Engineering.dll').exists():
        return [Finding('ok', f'TIA Portal V20 with TIA Openness, {tia_root}', TOPIC_TIA, shown=f'Found in {tia_root}.')]
    return [Finding('missing', f'TIA Portal V20 with TIA Openness: not found in {tia_root}', TOPIC_TIA,
                    shown=f'Not found in {tia_root}. Install TIA Portal V20 with the TIA Openness option; if V20 is in another folder, set tiaRoot in {short(BRIDGE_SETTINGS)}.',
                    person_step=f'Install TIA Portal V20 with the TIA Openness option. If V20 is in another folder, set tiaRoot in {BRIDGE_SETTINGS}.')]


def openness_step():
    """The groups of this logon, as the bridge's Test-OpennessGroup sees them: a user added since then counts only after logging on again."""
    # By its folder: in Git Bash the first whoami on the PATH is Git's own, which ignores these arguments.
    whoami = shutil.which('whoami', path=os.path.join(os.environ['SystemRoot'], 'System32'))
    code, output = run(whoami, '/groups', '/fo', 'csv', '/nh') if whoami else (127, '')
    if code == 0 and re.search(r'^"(?:[^"\\]*\\)?' + OPENNESS_GROUP + '"', output, re.IGNORECASE | re.MULTILINE):
        return [Finding('ok', f"the Windows group '{OPENNESS_GROUP}'", TOPIC_GROUP, shown='You are a member.')]
    return [Finding('missing', f"the Windows group '{OPENNESS_GROUP}': TIA refuses Openness to a user outside it", TOPIC_GROUP,
                    shown='You are not a member. An administrator or IT adds you; then log off and on.',
                    person_step=f"Join the Windows group '{OPENNESS_GROUP}' (an administrator or IT adds you), then log off and on.")]


def app_data():
    return Path(os.environ.get('APPDATA') or Path.home() / 'AppData' / 'Roaming')


def vscode_file():
    """VS Code's MCP servers of the user, the file its command MCP: Open User Configuration opens (of the default profile)."""
    return app_data() / 'Code' / 'User' / 'mcp.json'


def cursor_file():
    return Path.home() / '.cursor' / 'mcp.json'


def codex_file():
    """Codex's settings, which its command line, its IDE extension and its desktop app share."""
    return Path(os.environ.get('CODEX_HOME') or Path.home() / '.codex') / 'config.toml'


def server_entry(with_type):
    """The server tia as a JSON settings file of a client holds it: the command that starts this clone's bridge."""
    entry = {'type': 'stdio'} if with_type else {}
    return {**entry, 'command': BRIDGE_COMMAND[0], 'args': list(BRIDGE_COMMAND[1:])}


def snippet():
    """The server tia in the shape most clients take in their MCP settings, on one line to paste."""
    return json.dumps({'mcpServers': {'tia': server_entry(with_type=False)}}, ensure_ascii=False)


# Codex ends a server's start after 10 s and a call after 60 s unless its table says more. The bridge loads its scripts
# before it answers, and a full export takes minutes.
CODEX_STARTUP_SECONDS, CODEX_TOOL_SECONDS = 60, 3600
# Each time limit of a table: (its key in seconds, its key in milliseconds or None, what setup gives, Codex's default, what
# it ends, why it takes longer). Codex 0.167 takes the seconds first, the milliseconds where they are missing; it has no
# tool_timeout_ms.
CODEX_LIMITS = (('startup_timeout_sec', 'startup_timeout_ms', CODEX_STARTUP_SECONDS, 10, 'the start of tia', 'the bridge loads its scripts before it answers'),
                ('tool_timeout_sec', None, CODEX_TOOL_SECONDS, 60, 'a call of tia', 'a full export takes minutes'))


def codex_refusal(entry):
    """What Codex 0.167 refuses in the table tia, for which it loads none of its config.toml, '' for none: of the keys
    setup reads, a value of another type, a time below 0 or too large for it, and a table with neither command nor url."""
    if not isinstance(entry, dict):
        return 'mcp_servers.tia is no table'
    if 'command' not in entry and 'url' not in entry:
        return 'mcp_servers.tia has neither command nor url'
    for key in ('command', 'cwd'):
        if key in entry and not isinstance(entry[key], str):
            return f'{key} is no text'
    args = entry.get('args', [])
    if not (isinstance(args, list) and all(isinstance(a, str) for a in args)):
        return 'args is no list of texts'
    if not isinstance(entry.get('enabled', True), bool):
        return 'enabled is neither true nor false'
    for key, ms_key, *_ in CODEX_LIMITS:
        value = entry.get(key, 0)
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not 0 <= value < 2 ** 64:     # NaN is not
            return f'{key} = {value_text(entry[key])} is no number of seconds from 0'
        value = entry.get(ms_key, 0) if ms_key else 0
        if type(value) is not int or value < 0:
            return f'{ms_key} = {value_text(entry[ms_key])} is no whole number of milliseconds from 0'
    return ''


def codex_limit(entry, key, ms_key):
    """A time limit of the table tia as Codex reads it: (its seconds, None for Codex's default; the key that gives it)."""
    if key in entry:
        return entry[key], key
    if ms_key and ms_key in entry:
        return entry[ms_key] / 1000, ms_key
    return None, key


def seconds_text(seconds):
    return str(int(seconds)) if seconds == int(seconds) else str(seconds)


class JsonSettings(NamedTuple):
    """A client that keeps its servers in a JSON file of the user: its topic, the file, the name of its servers there, and
    its command, which on the PATH tells setup the client is there, as the file's folder does. Both write "type": "stdio",
    which their docs list."""
    topic: str
    file: Callable[[], Path]
    key: str
    command: str

    def found(self):
        return bool(shutil.which(self.command)) or self.file().parent.is_dir()

    def servers(self):
        """(the settings, their servers, whether the file is strict JSON). ValueError, naming the file, for one that
        cannot be read or whose servers are no object."""
        data, strict = read_settings(self.file())
        servers = data.get(self.key, {})
        if not isinstance(servers, dict):
            raise ValueError(f'{self.file()} holds no object at {self.key}; fix the file, then run this again')
        return data, servers, strict


JSON_CLIENTS = {'vscode': JsonSettings(TOPIC_VSCODE, vscode_file, 'servers', 'code'),
                'cursor': JsonSettings(TOPIC_CURSOR, cursor_file, 'mcpServers', 'cursor')}


def codex_found():
    return bool(shutil.which('codex')) or codex_file().parent.is_dir()


def without_comments(text):
    """JSON with comments (// and /* */) and commas before a closing bracket, as VS Code writes its settings, as strict JSON:
    each taken out where it stands outside a string."""
    out, i, n = [], 0, len(text)
    while i < n:
        c = text[i]
        if c == '"':
            j = i + 1
            while j < n and text[j] != '"':
                j += 2 if text[j] == '\\' else 1
            out.append(text[i:j + 1])
            i = j + 1
        elif text.startswith('//', i):
            end = text.find('\n', i)
            i = n if end < 0 else end
        elif text.startswith('/*', i):
            end = text.find('*/', i + 2)
            i = n if end < 0 else end + 2
        else:
            if c in '}]':
                while out and out[-1].isspace():
                    out.pop()
                if out and out[-1] == ',':
                    out.pop()
            out.append(c)
            i += 1
    return ''.join(out)


def read_settings(path):
    """A client's JSON settings: (the object, whether the file is strict JSON, which setup writes back without loss). {}
    for no file or an empty one. ValueError, naming the file, for one that cannot be read or holds no object."""
    if not path.exists():
        return {}, True
    try:
        text = path.read_bytes().decode('utf-8-sig')
    except (OSError, ValueError) as e:
        raise ValueError(f'{path} cannot be read ({e}); fix the file, then run this again') from e
    if not text.strip():
        return {}, True
    strict = True
    try:
        data = json.loads(text)
    except ValueError:
        strict = False
        try:
            data = json.loads(without_comments(text))
        except ValueError as e:
            raise ValueError(f'{path} cannot be read ({e}); fix the file, then run this again') from e
    if not isinstance(data, dict):
        raise ValueError(f'{path} is not a JSON object; fix the file, then run this again')
    return data, strict


def codex_servers():
    """(the text of Codex's file, its mcp_servers). ValueError for a file that cannot be read or whose mcp_servers is no table."""
    path = codex_file()
    try:
        text = path.read_bytes().decode('utf-8-sig') if path.exists() else ''
        servers = tomllib.loads(text).get('mcp_servers', {})
    except (OSError, ValueError) as e:     # TOMLDecodeError and UnicodeDecodeError are ValueErrors
        raise ValueError(str(e)) from e
    if not isinstance(servers, dict):
        raise ValueError('it holds no table at mcp_servers')
    return text, servers


def unreadable(topic, path, text, chosen):
    """A client's file that cannot be read: missing for a chosen client (--client names it, or the window shows it found),
    a warning for one the command only found."""
    return [Finding('missing' if chosen else 'warning', f'{topic}: {text}', topic, shown=f'{short(path)} cannot be read: fix it, then press Refresh.', details=[text])]


def entry_findings(topic, entry, where, take_out, name, off=False):
    """A client's one entry tia: its verdict, by said_of's kind, then its fact line. This clone's bridge is ok; no server
    setup reads and one setup cannot tell stay, with the form setup writes to put them in; another command stays, with
    how to make it this clone's. take_out: how a person takes it out, after which --client name adds this clone's. off:
    it is turned off, which its fact says; the client's step says what that changes."""
    said, again = said_of(entry), f'then run this again with --client {name}'
    if said.kind == 'this':
        verdict = Finding('ok', f'{topic}: MCP server tia', topic, shown=SET_UP)
    elif said.kind in ('none', 'unsure'):
        so = 'To have setup read it' if said.kind == 'none' else "For setup to tell it is this clone's"
        verdict = Finding('warning', f'{topic}: MCP server tia stays as it is. {so}, put it in the form setup writes, {THIS_CLONES}, then run this again; or {take_out}, {again}', topic,
                          shown=f'MCP server tia stays as it is. {so}, put it in the form below, then press Refresh; or {take_out}, then press Refresh and Add.', commands=[THIS_CLONES])
    else:
        verdict = Finding('warning', f"{topic}: MCP server tia stays as it is. To make it this clone's, {take_out}, {again}", topic,
                          shown=f"MCP server tia stays as it is. To make it this clone's, {take_out}, then press Refresh and Add.")
    return [verdict, fact(topic, f'in {where}', entry, off, shown_where=f'in {short(where)}')]


def json_client_step(name, chosen, write=False):
    """The server tia of VS Code or Cursor, in its JSON settings of the user. chosen: --client names it, or the window shows
    a client found; else a client found gets an offer and one not found nothing. A file that is not strict JSON (comments,
    a comma before a closing bracket) is read, and not written, as setup would lose what it holds."""
    client = JSON_CLIENTS[name]
    topic, path, key = client.topic, client.file(), client.key
    try:
        data, servers, strict = client.servers()
    except ValueError as e:
        return unreadable(topic, path, str(e), chosen) if chosen or client.found() else []
    if there(servers.get('tia')):
        return entry_findings(topic, servers['tia'], path, f'take tia out of {key} in {short(path)}', name)
    entry = {'tia': server_entry(with_type=True)}
    if not chosen:
        return [Finding('offer', f'{topic}: no MCP server tia. --client {name} adds it to {path}', topic)] if client.found() else []
    if not strict:
        by_hand = json.dumps(entry, ensure_ascii=False)
        return [Finding('missing', f'{topic}: {path} holds comments or extra commas, which setup would lose: add the server tia under {key} yourself: {by_hand}', topic,
                        shown=f'{short(path)} holds comments or extra commas, which setup would lose. Add this under {key} yourself, then press Refresh:',
                        commands=[by_hand], person_step=f'Add the server tia under {key} in {path}: {by_hand}')]
    if not write:
        return [Finding('change', f'{topic}: adds the MCP server tia under {key} in {path}', topic, lambda: json_client_step(name, chosen, write=True),
                        shown=f'No server tia. Add writes it under {key} in {short(path)}, to start:', commands=[subprocess.list2cmdline(BRIDGE_COMMAND)],
                        details=[f'{path}, {key}:', json.dumps(entry, ensure_ascii=False)])]
    data[key] = {**servers, **entry}
    try:
        write_json(path, data, ascii_only=False)
    except OSError as e:
        return [Finding('missing', f'{topic}: writing {path} failed: {e}', topic)]
    return [Finding('done', f'{topic}: MCP server tia added to {path}', topic)]


def toml_string(text):
    """A TOML basic string: JSON's escapes, which TOML shares, with the characters outside ASCII as they are."""
    return json.dumps(text, ensure_ascii=False)


def codex_table():
    args = ', '.join(toml_string(a) for a in BRIDGE_COMMAND[1:])
    return (f'[mcp_servers.tia]\ncommand = {toml_string(BRIDGE_COMMAND[0])}\nargs = [{args}]\n'
            f'startup_timeout_sec = {CODEX_STARTUP_SECONDS}\ntool_timeout_sec = {CODEX_TOOL_SECONDS}\n')


def codex_step(chosen, write=False):
    """Codex's server tia, as a table of its config.toml. A new table goes at the end of the file, which keeps the rest
    as it is; the file is read back before it is written, so one where the table does not fit (an inline table of
    mcp_servers) is left as it is, with the table for a person to put in. A table of this clone with less time than setup
    gives (CODEX_LIMITS, as Codex reads them) gets a warning for each limit, and one turned off says so; both stay. A
    table Codex refuses (codex_refusal) is named as a file it cannot read. chosen: --client codex names it, or the window shows
    Codex found; else Codex found gets an offer and not found nothing."""
    path = codex_file()
    try:
        text, servers = codex_servers()
    except ValueError as e:
        return unreadable(TOPIC_CODEX, path, f'{path} cannot be read ({e}); fix the file, then run this again', chosen) if chosen or codex_found() else []
    if there(servers.get('tia')):
        entry = servers['tia']
        refused = codex_refusal(entry)
        if refused:
            return unreadable(TOPIC_CODEX, path, f'Codex cannot load {path}: {refused}. Fix it, then run this again; or take [mcp_servers.tia] out of '
                                                 f'{short(path)}, then run this again with --client codex', chosen)
        off = entry.get('enabled') is False
        verdict, said = entry_findings(TOPIC_CODEX, entry, path, f'take [mcp_servers.tia] out of {short(path)}', 'codex', off)
        if verdict.kind != 'ok':
            return [verdict, said]
        found = [verdict] if not off else [
            Finding('warning', f'Codex: MCP server tia: to turn it on: enabled = true under [mcp_servers.tia] in {path}', TOPIC_CODEX,
                    shown=f'To turn it on, set this under [mcp_servers.tia] in {short(path)}:', commands=['enabled = true'])]
        for key, ms_key, wanted, default, what, why in CODEX_LIMITS:
            seconds, used = codex_limit(entry, key, ms_key)
            if seconds is not None and seconds >= wanted:
                continue
            ends = f'after {seconds_text(seconds)} s' if seconds is not None else f'after {default} s, its default'
            setting = f'{used} = {wanted * 1000 if used == ms_key else wanted}'
            found.append(Finding('warning', f'Codex: it ends {what} {ends}, and {why}: set {setting} under [mcp_servers.tia] in {path}', TOPIC_CODEX,
                                 shown=f'It ends {what} {ends}, and {why}. Set this under [mcp_servers.tia] in {short(path)}:',
                                 commands=[setting]))
        return found + [said]
    if not chosen:
        return [Finding('offer', f'Codex: no MCP server tia. --client codex adds it to {path}', TOPIC_CODEX)] if codex_found() else []
    table = codex_table()
    if not write:
        return [Finding('change', f'Codex: adds the MCP server tia as [mcp_servers.tia] at the end of {path}', TOPIC_CODEX, lambda: codex_step(chosen, write=True),
                        shown=f'No server tia. Add writes it at the end of {short(path)}, to start:', commands=[subprocess.list2cmdline(BRIDGE_COMMAND)],
                        details=[f'{path}, at the end:', *table.splitlines()])]
    after = text + ('\n' if text and not text.endswith('\n') else '') + ('\n' if text.strip() else '') + table
    try:
        fits = is_this_clone(tomllib.loads(after)['mcp_servers']['tia'])
    except (ValueError, KeyError, TypeError):
        fits = False
    if not fits:
        return [Finding('missing', f'Codex: the table [mcp_servers.tia] does not fit at the end of {path}, which stays as it is. Put it in yourself:{output_lines(table)}', TOPIC_CODEX,
                        shown=f'The server tia does not fit at the end of {short(path)}, which stays. Put this table in it yourself, then press Refresh:',
                        commands=table.splitlines(), person_step=f'Put the table [mcp_servers.tia] shown above in {path}.')]
    try:
        replace_file(path, after.encode('utf-8'))
    except OSError as e:
        return [Finding('missing', f'Codex: writing {path} failed: {e}', TOPIC_CODEX)]
    return [Finding('done', f'Codex: MCP server tia added to {path}, calls up to {CODEX_TOOL_SECONDS} s', TOPIC_CODEX)]


# The VS Code extension of this clone, TiaVsCode: its id (publisher.name of its package.json, a test holds them alike),
# the .vsix that npm run package writes in its folder, and the setting that names the clone it runs on.
EXTENSION = 'tia-co-op.tia-vscode'
EXTENSION_FOLDER = CLONE / 'TiaVsCode'
VSIX = re.compile(r'tia-vscode-(\d+(?:\.\d+)*)\.vsix', re.IGNORECASE)
CLONE_SETTING = 'tiaCoop.clonePath'
BUILD_VSIX = f'npm ci, then npm run package, in {EXTENSION_FOLDER} (they need Node.js)'


def vscode_command():
    """VS Code's command line, code, from the PATH, None for none. Only VS Code's: in the bin folder of a VS Code, with
    Code.exe in the folder above, as another editor may have a code of its own, and the settings setup writes are VS
    Code's."""
    code = shutil.which('code')
    return code if code and (Path(code).parent.parent / 'Code.exe').is_file() else None


def vscode_settings_file():
    """VS Code's settings of the user, of its default profile: the file its command Preferences: Open User Settings
    (JSON) opens."""
    return app_data() / 'Code' / 'User' / 'settings.json'


def version_key(version):
    return tuple(int(n) for n in version.split('.'))


def newest_vsix():
    """(the .vsix of the extension in its folder, its version) with the highest version, None for none."""
    found = [(path, VSIX.fullmatch(path.name)[1]) for path in EXTENSION_FOLDER.glob('*.vsix') if VSIX.fullmatch(path.name)]
    return max(found, key=lambda f: version_key(f[1]), default=None)


def installed_extension(code):
    """(the version of the extension VS Code has installed, None for none; '' or the output of code --list-extensions
    where it failed)."""
    status, output = run(code, '--list-extensions', '--show-versions')
    if status:
        return None, output or f'exit code {status}'
    for line in output.splitlines():
        name, _, version = line.strip().partition('@')
        if name.lower() == EXTENSION:
            return version, ''
    return None, ''


def extension_step(write=False):
    """The extension in VS Code, by VS Code's command line (code): ok when it has the .vsix's version or a newer one, else
    the .vsix installed. Without VS Code's code on the PATH (vscode_command), or with no .vsix and none installed, it is
    skipped: VS Code is no part of what the bridge needs, so nothing of it is missing, and a failure is a warning."""
    code = vscode_command()
    if not code:
        return [Finding('skipped', f"{TOPIC_EXTENSION}: no VS Code command (code, with VS Code's Code.exe in the folder above) on the PATH, "
                        'so no extension is installed', TOPIC_EXTENSION,
                        shown='VS Code is not found on this PC. Once it is installed, press Refresh.')]
    installed, failed = installed_extension(code)
    if failed:
        return [Finding('warning', f'{TOPIC_EXTENSION}: code --list-extensions failed:{output_lines(failed)}', TOPIC_EXTENSION,
                        shown='VS Code did not list its extensions.', details=[failed.strip()])]
    vsix = newest_vsix()
    if not vsix:
        if installed:
            return [Finding('ok', f'{TOPIC_EXTENSION} {EXTENSION} {installed}', TOPIC_EXTENSION, shown=f'Installed, version {installed}.')]
        return [Finding('skipped', f'{TOPIC_EXTENSION}: no .vsix in {EXTENSION_FOLDER} to install. To build one: {BUILD_VSIX}; then run this again',
                        TOPIC_EXTENSION, shown=f'Not installed, and {short(EXTENSION_FOLDER)} holds no .vsix to install. '
                                               'Build one there with these, which need Node.js, then press Refresh:',
                        commands=[f'pushd "{EXTENSION_FOLDER}"', 'npm ci', 'npm run package'])]
    path, version = vsix
    if installed and version_key(installed) >= version_key(version):
        newer = f', newer than {path.name}, left as it is' if version_key(installed) > version_key(version) else ''
        return [Finding('ok', f'{TOPIC_EXTENSION} {EXTENSION} {installed}{newer}', TOPIC_EXTENSION, shown=f'Installed, version {installed}.')]
    command = subprocess.list2cmdline(['code', '--install-extension', str(path)])
    if not write:
        what = f'replaces version {installed} with' if installed else 'installs'
        return [Finding('change', f'{TOPIC_EXTENSION}: {what} {path.name}, for your Windows user: {command}', TOPIC_EXTENSION,
                        lambda: extension_step(write=True), label='Update' if installed else 'Install',
                        shown=(f'Version {installed} is installed. Update installs' if installed else 'Not installed. Install installs')
                              + f' {path.name} from {short(EXTENSION_FOLDER)}, for your Windows user, with:', commands=[command])]
    status, output = run(code, '--install-extension', str(path))
    if status:
        return [Finding('warning', f'{TOPIC_EXTENSION}: code --install-extension failed:{output_lines(output)}', TOPIC_EXTENSION,
                        shown='VS Code did not install it.', details=[output.strip()])]
    return [Finding('done', f'{TOPIC_EXTENSION} {EXTENSION} {version} installed from {path}', TOPIC_EXTENSION,
                    person_step='VS Code: a window open before setup takes the extension once reloaded (Developer: Reload Window).')]


def settings_start(text):
    """Where the members of a JSON-with-comments object begin, just after its {; -1 where the text starts with no {."""
    i = 0
    while i < len(text):
        if text[i].isspace():
            i += 1
        elif text.startswith('//', i):
            end = text.find('\n', i)
            i = len(text) if end < 0 else end
        elif text.startswith('/*', i):
            end = text.find('*/', i + 2)
            i = len(text) if end < 0 else end + 2
        else:
            return i + 1 if text[i] == '{' else -1
    return -1


def with_clone_path(text, data):
    """The text of VS Code's settings with tiaCoop.clonePath this clone's folder, the rest of it as it was, comments and
    layout too: the member written first in the object, or its value written over where the file has one. None where
    the text read back is not the settings it held with that one value changed, which leaves the file as it is."""
    value = json.dumps(str(CLONE), ensure_ascii=False)
    if CLONE_SETTING in data:
        member = re.compile(r'("' + re.escape(CLONE_SETTING) + r'"\s*:\s*)("(?:[^"\\]|\\.)*"|null|true|false|-?[0-9][0-9.eE+-]*)')
        after = member.sub(lambda m: m[1] + value, text, count=1) if len(member.findall(text)) == 1 else None
    else:
        start = settings_start(text)
        newline = '\r\n' if '\r\n' in text else '\n'
        indent = (re.search(r'\n([ \t]+)\S', text) or [None, '    '])[1]
        rest = text[start:] if data else newline + text[start:].lstrip()    # an empty object closes on a line of its own
        after = None if start < 0 else text[:start] + f'{newline}{indent}"{CLONE_SETTING}": {value}' + (',' if data else '') + rest
    if after is None:
        return None
    try:
        back = json.loads(without_comments(after))
    except ValueError:
        return None
    return after if back == {**data, CLONE_SETTING: str(CLONE)} else None


def clone_path_step(write=False):
    """tiaCoop.clonePath in VS Code's settings, where the extension is installed: VS Code puts it in a folder of its own,
    in no clone, so with a project repo open it finds none unless the setting names one. A folder of another clone
    stays; an empty one, or a value that is no text, takes this clone's. The file keeps its comments and layout
    (with_clone_path); one it cannot be written into so is left for a person. code --list-extensions runs again here,
    as the step before may have installed it."""
    code = vscode_command()
    if not code or not installed_extension(code)[0]:
        return []
    path = vscode_settings_file()
    try:
        data = read_settings(path)[0]
    except ValueError as e:
        return [Finding('warning', f'{TOPIC_EXTENSION}: {e}', TOPIC_EXTENSION, shown=f'{short(path)} cannot be read: fix it, then press Refresh.', details=[str(e)])]
    stored = data.get(CLONE_SETTING)
    if isinstance(stored, str) and stored.strip() and same_path(stored.strip(), CLONE):
        return [Finding('ok', f'{TOPIC_EXTENSION}: {CLONE_SETTING} is this clone, in {path}', TOPIC_EXTENSION, shown=f'It runs on this clone, as {short(path)} says.')]
    if isinstance(stored, str) and stored.strip():
        return [Finding('ok', f"{TOPIC_EXTENSION}: {CLONE_SETTING} is {stored}, left as it is. To make it this clone's: set it to {CLONE} in {path}", TOPIC_EXTENSION,
                        shown=f'It runs on the clone {stored}, as {short(path)} says. To have it run on this one, set its Clone Path to this folder in VS Code.')]
    member = f'"{CLONE_SETTING}": {json.dumps(str(CLONE), ensure_ascii=False)}'
    raw = path.read_bytes() if path.exists() else b''
    bom = raw.startswith(b'\xef\xbb\xbf')
    text = raw.decode('utf-8-sig') if raw.strip() else '{}\n'
    after = with_clone_path(text, data)
    if after is None:
        return [Finding('warning', f'{TOPIC_EXTENSION}: {CLONE_SETTING} cannot be written into {path} with the rest of it kept: add it yourself: {member}', TOPIC_EXTENSION,
                        shown=f'{short(path)} cannot take the clone with the rest of it kept. Add this to it yourself, then press Refresh:', commands=[member],
                        person_step=f'Add {member} to {path}.')]
    if not write:
        return [Finding('change', f'{TOPIC_EXTENSION}: sets {CLONE_SETTING} to {CLONE} in {path}, so it runs on this clone with any folder open', TOPIC_EXTENSION,
                        lambda: clone_path_step(write=True), label='Set',
                        shown=f'It finds no clone with a project repo open. Set writes this folder as its Clone Path in {short(path)}.',
                        details=[f'{path}:', member])]
    try:
        replace_file(path, (b'\xef\xbb\xbf' if bom else b'') + after.encode('utf-8'))
    except OSError as e:
        return [Finding('warning', f'{TOPIC_EXTENSION}: writing {path} failed: {e}', TOPIC_EXTENSION)]
    return [Finding('done', f'{TOPIC_EXTENSION}: {CLONE_SETTING} set to {CLONE}, in {path}', TOPIC_EXTENSION)]


def claude_starts_this_clone():
    """Claude Code's verdict is ok: this folder's entry tia where it is there, else your Windows user's (claude_here), is
    this clone's, and tia is not turned off in this folder."""
    here = claude_here()
    return bool(here) and not here[1] and is_this_clone(here[0])


def claude_turned_off():
    """This folder's entry tia where it is there, else your Windows user's (claude_here), is this clone's, and tia is
    turned off in this folder."""
    here = claude_here()
    return bool(here) and here[1] and is_this_clone(here[0])


NO_CLAUDE = f'claude is not on the PATH. Install Claude Code (https://code.claude.com/docs), {IN_A_NEW_TERMINAL}'


def claude_steps(claude, chosen):
    """Claude Code's server tia, then its allow rules on the projects folder where, after the server step, its verdict is
    ok (claude_starts_this_clone), and nowhere else. Without claude on the PATH, a line only when chosen."""
    if not claude:
        return [lambda: [Finding('missing', f'Claude Code: {NO_CLAUDE}', TOPIC_CLAUDE, shown='Not found. Install it from https://code.claude.com/docs, then open Setup again.')]] if chosen else []
    return [lambda: server_step(claude, chosen=chosen), lambda: claude_rules_step() if claude_starts_this_clone() else []]


def json_tia(name):
    """VS Code's or Cursor's entry tia, None for none or a file it cannot read."""
    try:
        return JSON_CLIENTS[name].servers()[1].get('tia')
    except ValueError:
        return None


def codex_tia():
    """Codex's table tia, None for none, a file it cannot read or a table Codex refuses."""
    try:
        entry = codex_servers()[1].get('tia')
    except ValueError:
        return None
    return entry if there(entry) and not codex_refusal(entry) else None


def codex_starts_this_clone():
    entry = codex_tia()
    return there(entry) and entry.get('enabled') is not False and is_this_clone(entry)


def codex_turned_off():
    entry = codex_tia()
    return there(entry) and entry.get('enabled') is False and is_this_clone(entry)


class Client(NamedTuple):
    """An AI client setup adds the server tia to: its topic; whether it is on this PC; its steps, given the claude command
    and whether it is chosen (steps() says when); whether its verdict is ok now, its entry this clone's and on, as its
    settings say; whether its entry is this clone's and turned off; and whether it has an entry tia at all, for Claude
    Code this folder's or your Windows user's (claude_here)."""
    topic: str
    found: Callable[[], bool]
    steps: Callable[[str, bool], list]
    starts_this_clone: Callable[[], bool]
    turned_off: Callable[[], bool]
    has_tia: Callable[[], bool]


# The clients, by the word --client takes, in setup's order.
CLIENTS = {
    'vscode': Client(TOPIC_VSCODE, JSON_CLIENTS['vscode'].found, lambda claude, chosen: [lambda: json_client_step('vscode', chosen)],
                     lambda: is_this_clone(json_tia('vscode')), lambda: False, lambda: there(json_tia('vscode'))),
    'cursor': Client(TOPIC_CURSOR, JSON_CLIENTS['cursor'].found, lambda claude, chosen: [lambda: json_client_step('cursor', chosen)],
                     lambda: is_this_clone(json_tia('cursor')), lambda: False, lambda: there(json_tia('cursor'))),
    'claude-code': Client(TOPIC_CLAUDE, lambda: bool(shutil.which('claude')), claude_steps, claude_starts_this_clone, claude_turned_off,
                          lambda: there((claude_here() or (None,))[0])),
    'codex': Client(TOPIC_CODEX, codex_found, lambda claude, chosen: [lambda: codex_step(chosen)], codex_starts_this_clone, codex_turned_off,
                    lambda: there(codex_tia())),
}


def registered():
    """The clients, by topic, whose verdict is ok now: their server tia starts this clone's bridge."""
    return [c.topic for c in CLIENTS.values() if c.starts_this_clone()]


def turned_off():
    """The clients, by topic, whose server tia is this clone's and turned off."""
    return [c.topic for c in CLIENTS.values() if c.turned_off()]


def pending(flagged, offered, now, off):
    """The clients, by topic, whose line above gives a step: one that warned or found something missing (flagged), or
    offered to add this clone's beside a tia it has (offered); not one whose tia starts this clone's bridge now (now) or
    is this clone's and turned off (off)."""
    return [c.topic for c in CLIENTS.values()
            if (c.topic in flagged or (c.topic in offered and c.has_tia())) and c.topic not in now and c.topic not in off]


def clients_found():
    return [c.topic for c in CLIENTS.values() if c.found()]


def main_tree_if_worktree():
    """The main working tree when this is a linked worktree of it, else None. Git absent or no repo: None, git_step names those."""
    code, output = run('git', 'rev-parse', '--path-format=absolute', '--git-dir', '--git-common-dir')
    lines = output.split('\n')[:2]
    if code or len(lines) != 2 or same_path(lines[0], lines[1]):
        return None
    return str(Path(lines[1]).parent)


def worktree_refusal(main_tree):
    return f'this is a worktree of {main_tree}. A worktree needs only uv sync; the server and the settings belong to the main tree, so run setup there.'


def dev_no_claude():
    return [Finding('warning', f'plugin {PLUGIN}: claude is not on the PATH, so --dev installs no plugin. Install Claude Code (https://code.claude.com/docs) for it, then run this again with --dev', TOPIC_PLUGIN)]


def steps(claude, answer=None, named=None, dev=False):
    """Setup's steps in the order it runs them, each a call that looks when it is made, so a change made before it counts.
    named: the clients --client names, whose server tia the command adds; None, as the window reads them, for each client
    found, whose change waits for its button. dev: the steps of working on this repo too."""
    core = [git_step, lambda: projects_root_step(answer), tia_step, openness_step]
    clients = [step for name, c in CLIENTS.items() for step in c.steps(claude, c.found() if named is None else name in named)]
    work = [hook_step, (lambda: plugin_step(claude)) if claude else dev_no_claude, tracked_settings_step, status_line_step] if dev else []
    return core + clients + [extension_step, clone_path_step] + work


def words(names):
    """'VS Code', 'VS Code and Codex', 'VS Code, Cursor and Codex'."""
    return ' and '.join(names) if len(names) < 3 else ', '.join(names[:-1]) + ' and ' + names[-1]


def claude_session_step(dev):
    plugin = ' and approve the plugin if it asks' if dev else ''
    return (f'Claude Code: if a session in {CLONE} ran this setup, end it and run claude --continue there: it comes back with that conversation and its task, '
            f'now with the server, so tell it to go on. Otherwise start a new session; one started before this run has no server tia. '
            f'Accept its trust prompt{plugin}. There, tia_status shows that the bridge starts.')


def restart_step(others):
    return f'Restart {words(others)} if open: a client reads its MCP servers when it starts. Then ask an agent there to run tia_status, which shows that the bridge starts.'


def other_client_step():
    return f'For an AI client setup does not know, add the server tia to its MCP settings. Most take it in this shape: {snippet()}'


def none_yet_step(found):
    return (f'None of {words([c.topic for c in CLIENTS.values()])} starts the bridge yet. To add the server tia to yours, run this again with --client '
            f'and its name: {", ".join(list(CLIENTS)[:-1])} or {list(CLIENTS)[-1]}.' + (f' Found on this PC: {words(found)}.' if found else ''))


def turn_on_step(off):
    one = len(off) == 1
    return f"Turn on tia in {words(off)}, as {'its line' if one else 'their lines'} above {'says' if one else 'say'}: there tia is {THIS_CLONES_BRIDGE}, turned off."


def line_step(waiting):
    one = len(waiting) == 1
    return f"For {words(waiting)}, do what {'its line' if one else 'their lines'} above {'says' if one else 'say'}."


def last_steps(registered, found, dev=False, off=(), waiting=()):
    """What a person does once, after what the steps named for a person. registered: the clients, by topic, whose server tia
    starts this clone's bridge now; found: the clients found; off: those whose tia is this clone's and turned off; waiting:
    those whose line above gives a step (pending). How to name a client with --client only where no line gives one."""
    others = [t for t in registered if t != TOPIC_CLAUDE]
    todo = [claude_session_step(dev)] if TOPIC_CLAUDE in registered else []
    todo += [restart_step(others)] if others else []
    todo += [turn_on_step(off)] if off else []
    todo += [line_step(waiting)] if waiting else []
    todo += [] if registered or off or waiting else [none_yet_step(found)]
    return todo + [other_client_step(), FIRST_CONNECT]


FIRST_CONNECT = 'At the first connect, TIA asks whether to allow access: answer Yes.'
WINDOW_OTHER = 'Another AI client'


def window_other_client():
    """The row of a client setup does not know: the server tia to paste, in the shape most take."""
    return Finding('note', other_client_step(), WINDOW_OTHER, commands=[snippet()],
                   shown='For a client this window does not know, add the server tia to its MCP settings. Most take it in this shape:')


def window_last_steps(registered):
    """last_steps() as the window shows them, a finding each, its topic the row's title. Without how to name a client
    with --client, as the window's page AI clients has a button on each client found, and without the server to paste,
    which is a row of that page (window_other_client)."""
    others = [t for t in registered if t != TOPIC_CLAUDE]
    rows = []
    if TOPIC_CLAUDE in registered:
        rows.append(Finding('note', claude_session_step(False), 'After setup: Claude Code', commands=['claude --continue'],
                             shown='A Claude Code session that started before setup has no server tia. End it and run this there, or start a new one, '
                                   'and accept its trust prompt.'))
    if others:
        rows.append(Finding('note', restart_step(others), 'After setup', shown=restart_step(others)))
    return rows + [Finding('note', FIRST_CONNECT, 'First connect', shown=FIRST_CONNECT)]


def main(argv=None):
    parser = argparse.ArgumentParser(description='First setup of a clone, also its check.')
    parser.add_argument('--projects-root', metavar='path', help='the folder of the project repos (TiaBridge\\settings.json projectsRoot)')
    parser.add_argument('--client', action='append', choices=list(CLIENTS), metavar='name',
                        help=f'add the MCP server tia to this AI client: {", ".join(CLIENTS)}; once each for more than one. '
                             'For claude-code also the allow rules for the projects folder')
    parser.add_argument('--dev', action='store_true', help='also set up what working on this repo takes: the commit checks, '
                        'and for Claude Code the plugin, the tracked settings and the status line')
    args = parser.parse_args(argv)
    main_tree = main_tree_if_worktree()
    if main_tree:
        print(f'refused  {worktree_refusal(main_tree)}')
        return 1
    report = Report()
    claude = shutil.which('claude')
    for step in steps(claude, args.projects_root, set(args.client or ()), args.dev):
        for finding in step():
            report.show(finding)
    print('\nA person does these, once:')
    now, off = registered(), turned_off()
    for step in report.person_steps + last_steps(now, clients_found(), args.dev, off, pending(report.flagged, report.offered, now, off)):
        print(f'- {step}')
    if report.question:
        print(f'\nQuestion: {report.question}')
    if report.missing:
        return 1
    return 3 if report.question else 0


if __name__ == '__main__':
    sys.exit(main())
