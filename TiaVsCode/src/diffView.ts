// The TIA Diff tab: one webview panel (DIFF_VIEW), reused for each object clicked in TIA Changes or TIA History,
// which shows the object's diff as the change report draws it (the worker's diff_object), in a shell (shells.ts),
// with a bar of the page's controls above it.
//
//   DiffPanel.open(cmp, object)  the object's diff in the tab: the tab made when there is none, else given the
//                   object's name and shown, keeping the focus where it is
//   DiffPanel.wrote(top)         files of a repo were written, or its HEAD is another: when the tab shows a change of
//                   its working tree, the object is drawn again from a new manifest of the same revisions; a page the
//                   same as the one shown leaves it as it stands. Asked while the tab is hidden, it is drawn when shown
//   DiffPanel.openRaw(cmp, object | path)  VS Code's diff editor (vscode.diff) on the object's file (its .s7dcl or
//                   .xml) or on the file of that path: the before side's path at rev1 (of an object new, the after
//                   side's), the after side's at rev2 (of one removed, the before side's), the file itself where rev2
//                   is the working tree and it is there. A side at a revision is a resource of REV_SCHEME naming the
//                   file's blob there (git.blob), its text from git; a side that has no such file is empty. As the
//                   resource names the blob, not the revision, a raw diff opened after a stage or a commit shows the
//                   text as it is then, not a document VS Code keeps of an earlier one. It asks for the text editor
//                   (override: false): VS Code opens a diff in the default editor of its files too, which for an
//                   export is the TIA Viewer
//   diffPage(fragment, layout, notes) -> the page's body: the bar, the notes, the fragment and the bar's script
//   notes(manifest, object)     -> the notes of the comparison the fragment does not hold: the files it changed that
//                   the report does not read (otherFiles), and those it does not compare (notCompared) but the
//                   object's own files, which the fragment names itself
//
// The bar: Side by Side / Stacked (the LAD networks' before above after, as the report's stacked view lays them, each
// half with its title and comment and a strip naming its side; text stays side by side, as its line diff is one
// table); LAD zoom out and in (each ladder one step of the report's Ctrl+wheel zoom about its middle, from fit up to
// four times); Collapse All and Expand All (every block's own buttons of the report); Raw Text Diff (openRaw). The
// layout and zoom buttons are there only when a network is drawn as LAD, the fold buttons when a block has them. The
// layout chosen is kept for the next pages of the tab while the window is open; the zoom and what is folded start
// afresh with each page, as in the TIA Viewer.
//
// A draw, from the click until the next click or the tab is closed:
//   - a notice that it is drawn after delays.notice (DIFF_DELAYS); a drawing that comes sooner is shown with no notice
//     before it.
//   - asks diff_object of the manifest it was clicked in. When the worker no longer has the manifest
//     (UNKNOWN_MANIFEST: a new worker, or 16 newer manifests) or the working tree changed since it was made
//     (STALE_MANIFEST), it asks diff_manifest of the same repo and revisions again, finds the object there by its id
//     and draws it from that one, which the tab keeps; an object no longer there is a notice saying so.
//   - an error is a notice in the tab and is said through SaidOnce.
//   - only the answer of the last click is shown; one that comes after another click, or after the tab closed, is
//     dropped. A page the same as the last written leaves the tab as it stands.
//   - once shown for delays.ahead, the cross-references of the change are read ahead (xref_manifest_index), a step at a
//     time until they are read or another draw begins, so that the first tag clicked finds them read.
// Each draw's time is logged, from the request to the page made (or the error).
import * as fs from 'node:fs';
import * as path from 'node:path';
import * as vscode from 'vscode';
import { blob, blobText } from './git';
import {
    notice, openAndReveal, sentence, XREF_ASK, XREF_OPEN, XREF_RESULT, XREF_REVEAL, type RevealTarget,
} from './objectViewer';
import type { SaidOnce } from './saidOnce';
import { Shells, type ShellHost } from './shells';
import { count, errorText, objectPaths, why, type Comparison } from './tiaTree';
import { escapeHtml } from './webview';
import {
    STALE_MANIFEST, UNKNOWN_MANIFEST, WORKTREE, WorkerError, type DiffResult, type Log, type Manifest,
    type ManifestObject, type XrefResult,
} from './workerClient';

export const DIFF_VIEW = 'tiaCoop.diff';
export const REV_SCHEME = 'tia-rev';
export const LAYOUT_MESSAGE = 'tia-layout';           // the page's: {type, layout}, a layout chosen
export const RAW_MESSAGE = 'tia-raw';                 // the page's: Raw Text Diff clicked
export type Layout = 'side' | 'stacked';

export interface DiffDelays {
    notice: number;           // ms before a notice while a drawing takes longer
    ahead: number;            // ms a change is shown before its cross-references are read ahead
}
export const DIFF_DELAYS: DiffDelays = { notice: 150, ahead: 500 };

export interface DiffServices {
    worker: {
        diffObject(manifest: string, object: string): Promise<DiffResult>;
        diffManifest(repo: string, rev1: string, rev2?: string): Promise<Manifest>;
        xrefManifestTag?(manifest: string, key: string, side?: string, blk?: string, dev?: string): Promise<XrefResult>;
        xrefManifestIndex?(manifest: string): Promise<{ ready: boolean }>;
    };
    shells: { show(host: ShellHost, title: string, body: string): Promise<void> };
    said: SaidOnce;
    log: Log;
}

// A file's blob in a repo ('' for none), as a resource of REV_SCHEME, and its text
export function revUri(top: string, id: string, p: string): vscode.Uri {
    return vscode.Uri.from({ scheme: REV_SCHEME, path: '/' + p, query: JSON.stringify({ top, blob: id }) });
}

export async function revText(uri: vscode.Uri): Promise<string> {
    const { top, blob: id } = JSON.parse(uri.query) as { top: string; blob: string };
    return blobText(top, id);
}

export function notes(m: Manifest, o: ManifestObject): string[] {
    const own = new Set(objectPaths(o));
    const out: string[] = [];
    const n = m.otherFiles.length;
    if (n) {
        out.push(`${count(n, 'other file')} changed, not read: ${m.otherFiles.join(', ')}.`);
    }
    const left = m.notCompared.filter((x) => !own.has(x.path));
    if (left.length) {
        out.push(`Not compared: ${left.map((x) => `${x.path} (${why(x.reason)})`).join('; ')}.`);
    }
    return out;
}

const PAGE_CSS = '.tia-bar{position:sticky;top:0;z-index:40;display:flex;flex-wrap:wrap;gap:6px 14px;'
    + 'align-items:center;padding:6px 12px;background:var(--vscode-editor-background);'
    + 'border-bottom:1px solid var(--vscode-panel-border,transparent);font-family:var(--vscode-font-family);'
    + 'font-size:var(--vscode-font-size);color:var(--vscode-foreground)}'
    + '.tia-bar [hidden]{display:none!important}.tia-bar .tia-g{display:inline-flex;gap:2px}'
    + '.tia-bar button{font:inherit;color:var(--vscode-button-secondaryForeground);'
    + 'background:var(--vscode-button-secondaryBackground);border:none;border-radius:2px;padding:2px 10px;'
    + 'cursor:pointer}.tia-bar button:hover{background:var(--vscode-button-secondaryHoverBackground)}'
    + '.tia-bar button[aria-pressed="true"]{color:var(--vscode-button-foreground);'
    + 'background:var(--vscode-button-background)}'
    + '.tia-notes{padding:4px 12px;font-family:var(--vscode-font-family);font-size:var(--vscode-font-size);'
    + 'color:var(--vscode-descriptionForeground);background:var(--vscode-editor-background)}.tia-notes p{margin:2px 0}'
    // the cross-references over the whole tab, the bar too, as their own Close is at its place
    + '.tia-page .ldiff .xrfs{z-index:41}'
    // Stacked: as the report stacks a LAD network (TiaChangeReports\page.py, .nw.stk and labels())
    + '.tia-stacked .ldiff .nw.tia-lad>.nwt,.tia-stacked .ldiff .nw.tia-lad>.nwc{display:none}'
    + '.tia-stacked .ldiff .nw.tia-lad>.panes{grid-template-columns:1fr}'
    + '.tia-stacked .ldiff .nw.tia-lad>.panes>.pane{position:relative;min-height:64px;padding-left:22px;'
    + 'border-right:0}'
    + '.tia-stacked .ldiff .nw.tia-lad>.panes>.pane+.pane{border-top:1px solid var(--line)}'
    + '.ldiff .pane>.tia-sh,.ldiff .pane>.tia-sl{display:none}'
    + '.tia-stacked .ldiff .nw.tia-lad .pane>.tia-sh{display:block}'
    + '.tia-stacked .ldiff .nw.tia-lad .pane>.tia-sl{display:block;position:absolute;left:0;top:0;bottom:0;'
    + 'width:22px;padding:6px 0;writing-mode:vertical-rl;transform:rotate(180deg);text-align:end;'
    + 'background:var(--row);border-left:1px solid var(--grid);font-size:12px;line-height:21px;color:var(--muted);'
    + 'white-space:nowrap;overflow:hidden;text-overflow:ellipsis}'
    + '.ldiff .pane>.tia-sl b{color:var(--text);font-weight:600;margin-inline-end:8px}'
    + '.ldiff .pane>.tia-sh .nwt,.ldiff .pane>.tia-sh .nwc{grid-template-columns:1fr;cursor:auto;user-select:text}'
    + '.ldiff .pane>.tia-sh .nwt::before{display:none}.ldiff .pane>.tia-sh .nwt .side{padding:0 8px 0 4px}'
    + '.ldiff .pane>.tia-sh .nwc .side{padding:4px 8px 5px}';

// The bar's buttons, and the halves' titles of a stacked network, made once as the report's labels() makes them
const PAGE_JS = `(function () {
  var page = document.getElementById('tia-page'), bar = page.querySelector('.tia-bar');
  var cols = page.querySelector('.ldiff .cols');
  var lads = [].slice.call(page.querySelectorAll('.ldiff .nw')).filter(function (n) {
    return n.querySelector(':scope>.panes svg.lad');
  });
  function labels(n) {
    var t = n.querySelectorAll(':scope>.nwt>.side'), c = n.querySelectorAll(':scope>.nwc>.side');
    n.querySelectorAll(':scope>.panes>.pane').forEach(function (p, i) {
      var d = cols && cols.children[i];
      if (t[i] && t[i].firstChild) {
        var h = document.createElement('div');
        h.className = 'tia-sh';
        [t[i], c[i]].forEach(function (x, k) {
          var w = document.createElement('div');
          w.className = k ? 'nwc' : 'nwt';
          if (x) w.appendChild(x.cloneNode(true));
          h.appendChild(w);
        });
        p.insertBefore(h, p.querySelector('.pb'));
      }
      if (d) {
        var l = document.createElement('div');
        l.className = 'tia-sl';
        l.innerHTML = d.innerHTML;
        l.title = d.textContent;
        p.insertBefore(l, p.firstChild);
      }
    });
  }
  lads.forEach(function (n) { n.classList.add('tia-lad'); labels(n); });
  function post(m) { if (window.tiaVsCode) window.tiaVsCode.postMessage(m); }
  function press() {
    var s = page.classList.contains('tia-stacked');
    bar.querySelectorAll('[data-layout]').forEach(function (b) {
      b.setAttribute('aria-pressed', String(s === (b.getAttribute('data-layout') === 'stacked')));
    });
  }
  bar.querySelectorAll('[data-layout]').forEach(function (b) {
    b.addEventListener('click', function () {
      var layout = b.getAttribute('data-layout'), s = layout === 'stacked';
      if (s === page.classList.contains('tia-stacked')) return;
      lads.forEach(function (n) { if (n.ldiffFit) n.ldiffFit(); });
      page.classList.toggle('tia-stacked', s);
      press();
      lads.forEach(function (n) { if (n.ldiffResize) n.ldiffResize(); });
      post({ type: ${JSON.stringify(LAYOUT_MESSAGE)}, layout: layout });
    });
  });
  bar.querySelectorAll('[data-zoom]').forEach(function (b) {
    b.addEventListener('click', function () {
      var step = +b.getAttribute('data-zoom');
      lads.forEach(function (n) {
        var p = n.querySelector(':scope>.panes .pb'), s = p && p.querySelector('svg.lad');
        if (!s || !p.clientWidth) return;
        var r = s.getBoundingClientRect();
        p.dispatchEvent(new WheelEvent('wheel', { ctrlKey: true, deltaY: -100 * step, deltaMode: 0,
          clientX: r.left + r.width / 2, clientY: r.top + Math.min(r.height, innerHeight) / 2,
          bubbles: true, cancelable: true }));
      });
    });
  });
  bar.querySelectorAll('[data-fold]').forEach(function (b) {
    b.addEventListener('click', function () {
      var i = +b.getAttribute('data-fold');
      page.querySelectorAll('.ldiff .fa').forEach(function (f) {
        var x = f.querySelectorAll('button')[i];
        if (x) x.click();
      });
    });
  });
  bar.querySelector('[data-raw]').addEventListener('click', function () {
    post({ type: ${JSON.stringify(RAW_MESSAGE)} });
  });
  if (!lads.length) bar.querySelectorAll('.tia-lad-only').forEach(function (x) { x.hidden = true; });
  if (!page.querySelector('.ldiff .fa')) bar.querySelector('.tia-fold').hidden = true;
})();`;

export function diffPage(fragment: string, layout: Layout, pageNotes: string[]): string {
    const stacked = layout === 'stacked';
    const bar = '<div class="tia-bar" role="toolbar" aria-label="TIA Diff">'
        + '<span class="tia-g tia-lad-only" role="group" aria-label="Layout">'
        + `<button type="button" data-layout="side" aria-pressed="${!stacked}">Side by Side</button>`
        + `<button type="button" data-layout="stacked" aria-pressed="${stacked}">Stacked</button></span>`
        + '<span class="tia-g tia-lad-only" role="group" aria-label="LAD zoom">'
        + '<button type="button" data-zoom="-1" title="Zoom out the ladders" aria-label="Zoom out">−</button>'
        + '<button type="button" data-zoom="1" title="Zoom in the ladders" aria-label="Zoom in">+</button></span>'
        + '<span class="tia-g tia-fold" role="group" aria-label="Networks">'
        + '<button type="button" data-fold="0">Collapse All</button>'
        + '<button type="button" data-fold="1">Expand All</button></span>'
        + '<button type="button" data-raw title="The file\'s text in VS Code\'s diff editor">Raw Text Diff</button>'
        + '</div>';
    const shown = pageNotes.length
        ? `<div class="tia-notes">${pageNotes.map((n) => `<p>${escapeHtml(n)}</p>`).join('')}</div>` : '';
    return `<style>${PAGE_CSS}</style><div id="tia-page" class="tia-page${stacked ? ' tia-stacked' : ''}">`
        + `${bar}${shown}${fragment}</div><script>${PAGE_JS}</script>`;
}

interface Current {
    cmp: Comparison;
    object: ManifestObject;
}

export class DiffPanel implements vscode.Disposable {
    private panel?: vscode.WebviewPanel;
    private subscriptions: vscode.Disposable[] = [];
    private draws = 0;                  // the draws asked for: only the last one's answer is shown
    private shown?: string;             // the title and body last given to the shell
    private noticeTimer?: NodeJS.Timeout;
    private aheadTimer?: NodeJS.Timeout;
    private current?: Current;
    private pendingReveal?: RevealTarget;
    private behind = false;             // files were written while the tab was hidden
    layout: Layout = 'side';

    constructor(private readonly services: DiffServices, private readonly delays: DiffDelays = DIFF_DELAYS) {}

    open(cmp: Comparison, object: ManifestObject, reveal?: RevealTarget): void {
        this.current = { cmp, object };
        this.pendingReveal = reveal;
        const title = `${object.name} (TIA Diff)`;
        if (this.panel) {
            this.panel.title = title;
            this.panel.reveal(undefined, true);
        } else {
            const panel = vscode.window.createWebviewPanel(DIFF_VIEW, title,
                { viewColumn: vscode.ViewColumn.Active, preserveFocus: true }, Shells.options);
            this.panel = panel;
            this.shown = undefined;
            this.subscriptions = [
                panel.onDidDispose(() => this.closed(panel)),
                panel.onDidChangeViewState(() => {
                    if (this.behind && panel.visible) {
                        void this.draw(true);
                    }
                }),
                panel.webview.onDidReceiveMessage((m: unknown) => this.received(m)),
            ];
        }
        void this.draw();
    }

    wrote(top: string): void {
        if (this.panel && this.current?.cmp.top === top && this.current.cmp.rev2 === WORKTREE) {
            if (this.panel.visible) {
                void this.draw(true);
            } else {
                this.behind = true;
            }
        }
    }

    async openRaw(cmp: Comparison, target: ManifestObject | string): Promise<unknown> {
        const before = typeof target === 'string' ? target : (target.before ?? target.after)!.path;
        const after = typeof target === 'string' ? target : (target.after ?? target.before)!.path;
        const file = path.join(cmp.top, ...after.split('/'));
        const right = cmp.rev2 === WORKTREE && fs.existsSync(file)
            ? vscode.Uri.file(file) : revUri(cmp.top, await blob(cmp.top, cmp.rev2, after), after);
        const left = revUri(cmp.top, await blob(cmp.top, cmp.rev1, before), before);
        return vscode.commands.executeCommand('vscode.diff', left, right,
            `${path.posix.basename(after)} (${cmp.manifest.before} ↔ ${cmp.manifest.after})`, { override: false });
    }

    dispose(): void {
        this.panel?.dispose();
    }

    private received(m: unknown): void {
        const msg = m as Record<string, unknown> | undefined;
        if (!msg || typeof msg.type !== 'string') {
            return;
        }
        if (msg.type === LAYOUT_MESSAGE && (msg.layout === 'side' || msg.layout === 'stacked')) {
            this.layout = msg.layout;
        } else if (msg.type === RAW_MESSAGE && this.current) {
            void this.openRaw(this.current.cmp, this.current.object);
        } else if (msg.type === XREF_ASK && typeof msg.id === 'number' && typeof msg.key === 'string' && this.current) {
            void this.handleXref(msg.id, msg.key, typeof msg.side === 'string' ? msg.side : 'a',
                typeof msg.blk === 'string' ? msg.blk : undefined, typeof msg.dev === 'string' ? msg.dev : undefined);
        } else if (msg.type === XREF_OPEN && typeof msg.path === 'string' && this.current) {
            void this.handleXrefOpen(msg.path,
                typeof msg.pageKey === 'string' ? msg.pageKey : null,
                typeof msg.side === 'string' ? msg.side : 'a',
                {
                    net: typeof msg.net === 'number' ? msg.net : null,
                    line: typeof msg.line === 'number' ? msg.line : null,
                    member: typeof msg.member === 'string' ? msg.member : null,
                });
        }
    }

    private async handleXref(id: number, key: string, side: string, blk?: string, dev?: string): Promise<void> {
        const panel = this.panel;
        if (!panel || !this.current) {
            return;
        }
        if (!this.services.worker.xrefManifestTag) {
            void panel.webview.postMessage({ type: XREF_RESULT, id, error: 'Cross-references are not available.' });
            return;
        }
        let { cmp, object } = this.current;
        try {
            let data: XrefResult;
            try {
                data = await this.services.worker.xrefManifestTag(cmp.manifest.manifest, key, side, blk, dev);
            } catch (e) {
                if (!(e instanceof WorkerError && (e.code === UNKNOWN_MANIFEST || e.code === STALE_MANIFEST))) {
                    throw e;
                }
                const manifest = await this.services.worker.diffManifest(cmp.top, cmp.rev1, cmp.rev2);
                cmp = { ...cmp, manifest };
                const again = manifest.objects.find((o) => o.id === object.id) ?? object;
                this.current = { cmp, object: again };
                data = await this.services.worker.xrefManifestTag(manifest.manifest, key, side, blk, dev);
            }
            if (this.panel === panel) {
                void panel.webview.postMessage({ type: XREF_RESULT, id, data });
            }
        } catch (e) {
            if (this.panel === panel) {
                void panel.webview.postMessage({ type: XREF_RESULT, id, error: sentence(errorText(e)) });
            }
        }
    }

    private async handleXrefOpen(rel: string, pageKey: string | null, side: string, target: RevealTarget): Promise<void> {
        if (!this.current) {
            return;
        }
        const { cmp } = this.current;
        if (pageKey) {
            const found = cmp.manifest.objects.find((o) => o.id === pageKey);
            if (found) {
                this.open(cmp, found, target);
                return;
            }
        }
        const file = path.join(cmp.top, ...rel.split('/'));
        if (cmp.rev2 === WORKTREE && fs.existsSync(file)) {
            await openAndReveal(file, target);
            return;
        }
        const rev = side === 'b' ? cmp.rev1 : cmp.rev2;
        const id = await blob(cmp.top, rev, rel);
        if (id) {
            await vscode.commands.executeCommand('vscode.open', revUri(cmp.top, id, rel));
        }
    }

    // afresh: from a new manifest, as the worker answers an old one from its cache
    private async draw(afresh = false): Promise<void> {
        const draw = ++this.draws;
        this.behind = false;
        const panel = this.panel!;
        let { cmp, object } = this.current!;
        const name = object.name;
        clearTimeout(this.noticeTimer);
        if (!afresh) {                  // the page shown stays until the new one is there
            this.noticeTimer = setTimeout(() => this.show(name, notice(`Drawing ${name}...`, false)),
                this.delays.notice);
        }
        const started = performance.now();
        let body: string, failed: unknown;
        // The object drawn from a new manifest of the same revisions; undefined when it is not among its objects
        const again = async (): Promise<DiffResult | undefined> => {
            const manifest = await this.services.worker.diffManifest(cmp.top, cmp.rev1, cmp.rev2);
            cmp = { ...cmp, manifest };
            const found = manifest.objects.find((o) => o.id === object.id);
            object = found ?? object;
            return found && this.services.worker.diffObject(manifest.manifest, found.id);
        };
        try {
            let r: DiffResult | undefined;
            try {
                r = await (afresh ? again() : this.services.worker.diffObject(cmp.manifest.manifest, object.id));
            } catch (e) {
                if (!(e instanceof WorkerError && (e.code === UNKNOWN_MANIFEST || e.code === STALE_MANIFEST))) {
                    throw e;
                }
                this.services.log('info', `diff_object ${object.id}: ${e.message}; the manifest asked again`);
                r = await again();
            }
            body = r ? diffPage(r.html, this.layout, notes(cmp.manifest, object))
                : notice(`${name} is no longer among these changes.`, false);
            this.services.log('info', `diff_object ${object.id}: ${r ? (r.cached ? 'cached' : 'drawn') : 'gone'} in `
                + `${Math.round(performance.now() - started)} ms`);
        } catch (e) {
            failed = e;
            this.services.log('warn', `diff_object ${object.id}: ${errorText(e)} after `
                + `${Math.round(performance.now() - started)} ms`);
            body = notice(`${name} could not be drawn: ${sentence(errorText(e))}`, false);
        }
        if (draw !== this.draws || this.panel !== panel) {
            return;
        }
        clearTimeout(this.noticeTimer);
        this.current = { cmp, object };
        this.show(name, body);
        if (failed === undefined) {
            this.services.said.ok();
            if (object.kind !== 'hmi') {
                void this.readAhead(draw, cmp.manifest.manifest);
            }
        } else {
            this.services.said.failed(failed);
        }
    }

    private async readAhead(draw: number, manifest: string): Promise<void> {
        const { worker } = this.services;
        clearTimeout(this.aheadTimer);
        await new Promise<void>((done) => {
            this.aheadTimer = setTimeout(() => {
                this.aheadTimer = undefined;
                done();
            }, this.delays.ahead);
        });
        if (!this.panel || draw !== this.draws) {
            return;
        }
        try {
            while (worker.xrefManifestIndex && this.panel && draw === this.draws) {
                if ((await worker.xrefManifestIndex(manifest)).ready) {
                    return;
                }
            }
        } catch (e) {                   // a tag clicked asks again, and says why it cannot
            this.services.log('warn', `xref_manifest_index ${manifest}: ${errorText(e)}`);
        }
    }

    private show(title: string, body: string): void {
        const panel = this.panel;
        const shown = `${title}\n${body}`;
        const deliverPending = () => {
            if (!panel || this.panel !== panel || !this.pendingReveal) {
                return;
            }
            const target = this.pendingReveal;
            this.pendingReveal = undefined;
            setTimeout(() => {
                if (this.panel === panel) {
                    void panel.webview.postMessage({ type: XREF_REVEAL, ...target });
                }
            }, 40);
        };
        if (!panel || shown === this.shown) {
            deliverPending();
            return;
        }
        this.shown = shown;
        this.services.shells.show(panel, title, body).then(deliverPending, (e: unknown) => {
            if (this.shown === shown) {
                this.shown = undefined;         // not written: the same page is written when it comes again
            }
            this.services.log('error',
                `the TIA Diff of ${title} could not be shown: ${e instanceof Error ? e.stack : e}`);
        });
    }

    private closed(panel: vscode.WebviewPanel): void {
        if (this.panel !== panel) {
            return;
        }
        this.panel = undefined;
        clearTimeout(this.noticeTimer);
        clearTimeout(this.aheadTimer);
        this.subscriptions.forEach((d) => d.dispose());
        this.subscriptions = [];
    }
}
