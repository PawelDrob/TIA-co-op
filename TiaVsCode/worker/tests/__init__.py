"""The tests of the worker of the VS Code extension. Importing the change report's test package first does for these
what it does for its own: the names git reads a repo from leave this process, and no report reads the user's own
default theme. The agent status tools' test package gives the records of running HMI previews a folder of their own,
and the bridge's settings file (state.BRIDGE_SETTINGS) a file of a temp folder, GUARD, its guard for both suites.

No test reaches what this PC holds by an argument it leaves out: the folders a default is made of are GUARD too,
%USERPROFILE% (the bridge's default projects root, %USERPROFILE%\\TIA-Projects, with its _bridge folder) and
%LOCALAPPDATA% (the diff cache's default folder, the previews' and the theme's). The two names are in the environment,
so a worker a test starts takes them as well. THIS_PC holds what they were before; test_base holds what each reaches."""
import os

import TiaChangeReports.tests  # noqa: F401
from TiaAgentStatus.tests import GUARD

THIS_PC = {name: os.environ.get(name) for name in ('USERPROFILE', 'LOCALAPPDATA')}
os.environ['USERPROFILE'] = os.environ['LOCALAPPDATA'] = GUARD
