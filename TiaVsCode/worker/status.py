"""status_snapshot: the bridges that run, across every project of projectsRoot, as their state files tell
(TiaAgentStatus.state: <projectsRoot>\\_bridge\\sessions\\<pid>.json, written by TiaBridge\\State.ps1).

  status_snapshot(projectsRoot=None) -> {projectsRoot, sessionsDir, bridges, error?}

projectsRoot: the folder whose bridges are read; None: TiaBridge\\settings.json's, else the bridge's default
(state.projects_root). bridges: the state file of each bridge that runs (state.live_states), as the bridge wrote it.
A settings file the bridge's folder cannot be read from gives no bridges and error, which says why.
"""
from TiaAgentStatus import state

_procs = None


def snapshot(projects_root=None, procs=None):
    global _procs
    try:
        root = projects_root or state.projects_root()
    except state.SettingsUnreadable as ex:
        return {'projectsRoot': None, 'sessionsDir': None, 'bridges': [], 'error': str(ex)}
    if procs is None:
        if _procs is None:
            from TiaAgentStatus.procs import WinProcesses
            _procs = WinProcesses()
        procs = _procs
    folder = state.sessions_dir(root)
    return {'projectsRoot': root, 'sessionsDir': folder, 'bridges': state.live_states(folder, procs)}
