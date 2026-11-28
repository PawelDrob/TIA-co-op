"""The tests of the worker of the VS Code extension. Importing the change report's test package first does for these
what it does for its own: the names git reads a repo from leave this process, and no report reads the user's own
default theme. The agent status tools' test package gives the records of running HMI previews a folder of their own.

No test reaches what this PC holds by an argument it leaves out: the bridge's settings file (state.BRIDGE_SETTINGS) is
a file of a temp folder, which none writes, and the folders a default is made of are that temp folder too:
%USERPROFILE% (the bridge's default projects root, %USERPROFILE%\\TIA-Projects, with its _bridge folder) and
%LOCALAPPDATA% (the diff cache's default folder, the previews' and the theme's). The two names are in the environment,
so a worker a test starts takes them as well; the settings file's path is this process's only."""
import atexit
import os
import shutil
import tempfile

import TiaChangeReports.tests  # noqa: F401
import TiaAgentStatus.tests  # noqa: F401
from TiaAgentStatus import state

THIS_PC = {name: os.environ.get(name) for name in ('USERPROFILE', 'LOCALAPPDATA')}
GUARD = tempfile.mkdtemp(prefix='tia-vscode-worker-tests-')
atexit.register(shutil.rmtree, GUARD, True)
state.BRIDGE_SETTINGS = os.path.join(GUARD, 'settings.json')
os.environ['USERPROFILE'] = os.environ['LOCALAPPDATA'] = GUARD
