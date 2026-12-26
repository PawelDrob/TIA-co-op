"""The worker of the VS Code extension (TiaVsCode): one long-lived Python process on the clone's .venv that draws TIA
objects and their diffs with the change report's own code, so that a click starts no process. JSON-RPC 2.0 over stdin
and stdout, a line each (server.py, with the error codes); started as python -X utf8 -m TiaVsCode.worker (__main__.py).

Its methods, their parameters named, each in the head of its module:

  view_object(path, lang)                    objects.py   one export file drawn: a block, a PLC tag table, an HMI
                                                          object, else raw_fallback with why
  project_tree(repo, lang, since, afresh)    project.py   every object of a project, in the order of its tree
  project_index(repo, lang, ms)              project.py   a step of reading the project's cross-references
  project_find(repo, text, lang, limit)      project.py   the objects, tags, members, networks that hold a text
  project_uses(repo, path, lang)             project.py   who calls or holds a block, and what it calls
  diff_manifest(repo, rev1, rev2, lang)      changes.py   the objects that changed between two commits, the index
                                                          (STAGED) and the working tree (WORKTREE), as the report pairs
                                                          them, with the other files and those not compared
  diff_object(manifest, object)              changes.py   one object of a manifest drawn as the report draws it,
                                                          through the diff cache (cache.py)
  xref_tag(path, key, blk, dev, lang)        xref.py      PLC tag cross-references across a project on disk
  xref_manifest_tag(manifest, key, side, blk, dev)
                                             xref.py      diff-aware PLC tag cross-references across a manifest's sides
  xref_manifest_index(manifest, ms)          xref.py      a step of reading those ahead of the first tag clicked
  commits(repo, skip, limit, rev, paths)     history.py   a page of the git log, with the reports and tool logs of each
  status_snapshot(projectsRoot, workspace)   status.py    what the TIA dashboard shows, across the projects: what
                                                          needs a person, each project's line, the bridges and TIAs
                                                          of none
  status_project(name, projectsRoot)         status.py    the dashboard's parts of one project, its links

Every fragment is in TIA's own colours (the report's --theme tia), so neither a fragment nor the cache depends on a
theme: the extension lays the block of the theme over the fragment (python -m TiaChangeReports.vscode_theme <theme
file>), in the page's head, where it wins by its selector; TiaVsCode\\src\\webview.ts has how.
"""
