"""Stands in for VS Code's command line, code: logs each call and keeps the extensions it installed in FAKE_CODE_DIR,
a folder of the test's. No test reaches the VS Code of the PC: this file is the only code on the PATH a test gives
setup."""
import json
import os
import re
import sys
from pathlib import Path


def main(args):
    state = Path(os.environ['FAKE_CODE_DIR'])
    state.mkdir(parents=True, exist_ok=True)
    with open(state / 'code-calls.log', 'a', encoding='utf-8') as log:
        log.write(json.dumps(args) + '\n')
    failing = os.environ.get('FAKE_CODE_FAIL', '')
    if failing and ' '.join(args).startswith(failing):
        print(f'Failed Installing Extensions: {args[-1]}', file=sys.stderr)
        return 1
    extensions = state / 'extensions.json'
    installed = json.loads(extensions.read_text()) if extensions.exists() else {}
    if args == ['--list-extensions', '--show-versions']:
        print(''.join(f'{name}@{version}\n' for name, version in installed.items()), end='')
    elif args[:1] == ['--install-extension']:
        # the real one reads the id and the version from the package.json in the .vsix; this one from the name
        version = re.fullmatch(r'tia-vscode-([0-9.]+)\.vsix', Path(args[1]).name)[1]
        installed['tia-co-op.tia-vscode'] = version
        extensions.write_text(json.dumps(installed))
        print(f"Extension 'tia-vscode-{version}.vsix' was successfully installed.")
    return 0


sys.exit(main(sys.argv[1:]))
