// Pictures of the version-control jobs for a person, written only with JOB_PAGES set to a folder, in a light and a
// dark VS Code: the TIA Status tab with its buttons (Job_free: nothing waits; Job_bridge: an agent's bridge on the
// repo, the buttons on TIA disabled with why; Job_running: a job running), on the projects of the worker's grid
// (TiaVsCode\worker\tests\grid.py); a drawing of what VS Code shows of a full export with failed objects and files
// kept: its progress notification at each line, its lines in the TIA Bridge output and the warning at its end; and a
// drawing of the question before a full export over files not committed (Job_overwrite); each text the one the
// extension gives it, on the stand-ins of VS Code and of the job's process, with the words of the grid's snapshot.
import * as assert from 'node:assert/strict';
import { spawnSync } from 'node:child_process';
import * as fs from 'node:fs';
import * as path from 'node:path';
import { test } from 'node:test';
import { FULL_EXPORT, registerJobCommands, SHOW_OUTPUT, START } from '../src/jobCommands';
import { TiaStatusTabs } from '../src/tiaStatus';
import { escapeHtml, shellHtml } from '../src/webview';
import type { ProjectStatus, StatusSnapshot } from '../src/workerClient';
import { jobs, project, snapshot } from './jobSupport';
import { CLONE, delay, PYTHON } from './support';
import { agents, EventEmitter, jobsUi, stub } from './vscodeStub';

const PAGES = process.env.JOB_PAGES;
const THEMES: Record<string, string> = {
    light: '--vscode-foreground:#3b3b3b;--vscode-descriptionForeground:#717171;--vscode-widget-border:#e5e5e5;'
        + '--vscode-editorWarning-foreground:#bf8803;--vscode-errorForeground:#a1260d;'
        + '--vscode-textLink-foreground:#005fb8;--vscode-button-background:#005fb8;--vscode-button-foreground:#ffffff;'
        + '--vscode-button-hoverBackground:#0258a8;--vscode-button-secondaryBackground:#e5e5e5;'
        + '--vscode-button-secondaryForeground:#3b3b3b;--vscode-button-secondaryHoverBackground:#cccccc;'
        + '--vscode-button-border:#0000001a;--n-bg:#f8f8f8;--n-border:#e5e5e5;--n-bar:#005fb8;--o-bg:#f8f8f8;'
        + '--vscode-font-family:"Segoe WPC","Segoe UI",sans-serif;--vscode-font-size:13px;background:#ffffff',
    dark: '--vscode-foreground:#cccccc;--vscode-descriptionForeground:#9d9d9d;--vscode-widget-border:#313131;'
        + '--vscode-editorWarning-foreground:#cca700;--vscode-errorForeground:#f85149;'
        + '--vscode-textLink-foreground:#4daafc;--vscode-button-background:#0078d4;--vscode-button-foreground:#ffffff;'
        + '--vscode-button-hoverBackground:#026ec1;--vscode-button-secondaryBackground:#313131;'
        + '--vscode-button-secondaryForeground:#cccccc;--vscode-button-secondaryHoverBackground:#3c3c3c;'
        + '--vscode-button-border:#ffffff12;--n-bg:#202020;--n-border:#454545;--n-bar:#0078d4;--o-bg:#181818;'
        + '--vscode-font-family:"Segoe WPC","Segoe UI",sans-serif;--vscode-font-size:13px;background:#1f1f1f',
};

function page(title: string, body: string, vars: string): string {
    const html = shellHtml({ cspSource: '', nonce: 'n', title, themeCss: '', body })
        .replace('window.tiaVsCode = acquireVsCodeApi();',
            'window.tiaVsCode = { postMessage: function () {} };')
        .replace('</head>', `<style>html{${vars}}</style></head>`);
    assert.ok(!html.includes('acquireVsCodeApi()'), 'review page must stub acquireVsCodeApi');
    return html;
}

function write(name: string, title: string, body: string): void {
    for (const [theme, vars] of Object.entries(THEMES)) {
        fs.writeFileSync(path.join(PAGES!, `${name}-${theme}.html`), page(title, body, vars));
    }
}

test('the pictures of the jobs for a person', { skip: !PAGES }, async (t) => {
    fs.mkdirSync(PAGES!, { recursive: true });
    const r = spawnSync(PYTHON, ['-X', 'utf8', '-m', 'TiaVsCode.worker.tests.grid'], { cwd: CLONE, encoding: 'utf8' });
    assert.equal(r.status, 0, r.stderr);
    const G = JSON.parse(r.stdout) as { projects: Record<string, ProjectStatus>; snapshot: StatusSnapshot };
    const running = 'Not now: editor-a runs the job full-export of Job.';
    assert.equal(G.snapshot.projects!.find((x) => x.name === 'Job')!.waits, running, "the snapshot's words");

    // the tab: three states
    const states: [string, string, string][] = [
        ['Job_free', 'NoBridge', ''],
        ['Job_bridge', 'Calling', 'Not now: a bridge is connected to this TIA.'],
        ['Job_running', 'Job', running],
    ];
    for (const [file, name, why] of states) {
        stub.reset();
        agents.reset();
        let body = '';
        const tabs = new TiaStatusTabs({
            agents: { onDidChange: new EventEmitter<void>().event, latest: { projectsRoot: 'C:\\P', sessionsDir: null,
                bridges: [], projects: [] }, error: undefined },
            worker: { statusProject: async (n) => G.projects[n] },
            shells: { show: async (_h, _title, b) => { body = b; } },
            log: () => undefined, openExternal: async () => true, showAgents: () => undefined,
            jobs: { waits: (_n, job) => (job === 'change-report' ? '' : why),
                onDidChange: new EventEmitter<void>().event,
                run: () => undefined },
        });
        tabs.open(name);
        await delay(10);
        tabs.dispose();
        assert.match(body, /data-job=/);
        write(file, `TIA Status: ${name}`, body);
    }

    // a full export with failed objects and files kept: what VS Code shows, drawn
    stub.reset();
    agents.reset();
    jobsUi.reset();
    const j = jobs(t);
    const latest = { ...snapshot([project()]), words: G.snapshot.words };
    j.j.seen(latest);
    const d = registerJobCommands({ jobs: j.j, agents: { latest },
        worker: { commits: async () => ({ commits: [], more: false }) },
        wrote: () => undefined, showOutput: () => undefined, showError: async () => undefined,
        openExternal: async () => true, log: () => undefined, overwrites: async () => [] });
    t.after(() => d.forEach((x) => x.dispose()));
    await stub.commands.get(FULL_EXPORT)!();
    const p = j.started[0];
    const events: object[] = [
        { type: 'started', pid: 23816 },
        { type: 'step', step: 'checks' }, { type: 'step', step: 'tia_status' }, { type: 'step', step: 'connect' },
        { type: 'step', step: 'full_export' },
        { type: 'progress', event: { event: 'part', part: 'blocks', device: 'PLC_1', state: 'start' },
            progress: { parts: 0, part: 'blocks', device: 'PLC_1', skipped: 0, failed: 0 } },
        { type: 'progress', event: { event: 'object', kind: 'block', name: 'FB_Motor', n: 31, of: 115 },
            progress: { parts: 0, part: 'blocks', device: 'PLC_1', n: 31, of: 115, skipped: 2, failed: 0 } },
        { type: 'progress', event: { event: 'object', kind: 'block', name: 'FB_Valve', n: 57, of: 115, ok: false },
            progress: { parts: 0, part: 'blocks', device: 'PLC_1', n: 57, of: 115, skipped: 2, failed: 1 } },
        { type: 'progress', event: { event: 'part', part: 'blocks', device: 'PLC_1', state: 'done', exported: 112,
            count: 115, failed: 1, ms: 41200 }, progress: { parts: 1 } },
        { type: 'progress', event: { event: 'part', part: 'hmi_screens', device: 'HMI_1', state: 'start' },
            progress: { parts: 1, part: 'hmi_screens', device: 'HMI_1', skipped: 0, failed: 0 } },
        { type: 'progress', event: { event: 'object', kind: 'hmi_screen', name: 'Main', n: 12, of: 40 },
            progress: { parts: 1, part: 'hmi_screens', device: 'HMI_1', n: 12, of: 40, skipped: 0, failed: 0 } },
        { type: 'progress', event: { event: 'part', part: 'hmi_screens', device: 'HMI_1', state: 'done', exported: 40,
            count: 40, ms: 18300 }, progress: { parts: 2 } },
    ];
    for (const e of events) {
        p.say(e);
        await delay(2);
    }
    const shown = jobsUi.progress[0];
    const messages = [...shown.messages];
    p.say({ type: 'result', outcome: 'warnings', started: '2026-11-28T17:00:00-05:00',
        text: 'Exported into the working tree: 14 files differ from the last commit, with warnings: 1 object did not '
            + 'export: FB_Valve: TIA could not export it, the block is inconsistent; files not committed stand in the '
            + 'export folders: plc/blocks/Old/FB_Old.s7dcl, plc/blocks/Old/FB_Old.s7res.',
        failed: ['FB_Valve: TIA could not export it, the block is inconsistent'],
        keptUncommitted: ['plc/blocks/Old/FB_Old.s7dcl', 'plc/blocks/Old/FB_Old.s7res'] });
    await delay(10);
    const warning = stub.messages.at(-1)!;
    assert.deepEqual(warning.items, [SHOW_OUTPUT]);
    const unique = messages.filter((m, i) => m !== messages[i - 1]);
    const box = (m: string, done = false) => `<div class="note"><div class="title">${escapeHtml(shown.options.title!)}`
        + `</div><div class="msg">${escapeHtml(m)}</div>${done ? '' : '<div class="bar"><i></i></div>'}</div>`;
    const body = '<style>.wrap{font-family:var(--vscode-font-family);font-size:var(--vscode-font-size);'
        + 'color:var(--vscode-foreground);padding:1rem 1.5rem;max-width:60rem}h3{font-size:.8125em;'
        + 'text-transform:uppercase;letter-spacing:.05em;color:var(--vscode-descriptionForeground);margin:1.25rem 0 '
        + '.5rem}.note{background:var(--n-bg);border:1px solid var(--n-border);border-radius:4px;padding:.5rem .75rem;'
        + 'margin:.4rem 0;max-width:28rem;box-shadow:0 0 8px #00000029}.title{font-weight:600}'
        + '.msg{color:var(--vscode-descriptionForeground);margin-top:.15rem}.bar{height:2px;margin-top:.4rem;'
        + 'background:linear-gradient(90deg,transparent,var(--n-bar),transparent)}.warn .title::before{content:"\\26A0 '
        + ' ";color:var(--vscode-editorWarning-foreground)}.btn{display:inline-block;margin-top:.5rem;padding:.15rem '
        + '.6rem;background:var(--vscode-button-background);color:var(--vscode-button-foreground);border-radius:2px}'
        + 'pre{background:var(--o-bg);border:1px solid var(--n-border);padding:.5rem .75rem;font:12px '
        + 'Consolas,monospace;white-space:pre-wrap;line-height:1.4}.n{color:var(--vscode-descriptionForeground)}'
        + '</style><div class="wrap"><p class="n">A drawing of what VS Code shows of the job, its texts as the '
        + 'extension gives them: the progress notification after each line of the job, the lines of the TIA Bridge '
        + 'output, and the warning at its end. The lines came at once here, so the time since the start reads 0:00; VS '
        + 'Code shows it again each second.</p>'
        + `<h3>The progress notification, ${unique.length} states</h3>${unique.map((m) => box(m)).join('')}`
        + '<h3>The TIA Bridge output</h3><pre>' + j.lines.map((l) => {
            const [level, ...rest] = l.split(' ');
            const at = `2026-11-28 17:00:00.000 [${level === 'warn' ? 'warning' : level}]`;
            return `<span class="n">${at}</span> ${escapeHtml(rest.join(' '))}`;
        }).join('\n') + '</pre>'
        + `<h3>The warning at its end</h3><div class="note warn"><div class="title">${escapeHtml(warning.text)}</div>`
        + '<div class="msg">Source: TIA co-op</div>'
        + `${warning.items.map((i) => `<span class="btn">${escapeHtml(i)}</span>`).join(' ')}</div>`
        + '</div>';
    write('Job_progress', 'Full export: progress, output and warning', body);

    // the question before a full export over files not committed: VS Code's modal, drawn
    stub.reset();
    // two staged, five edited and not staged
    const files = ['plc/blocks/Line/FB_Motor.s7dcl', 'plc/blocks/Line/FB_Motor.s7res', 'plc/blocks/Line/FB_Valve.s7dcl',
        'hmi/HMI_1/screens/Main.yml', 'plc/tags/IO.s7dcl', 'plc/types/UDT_Motor.s7dcl', 'library/types/Pump/Pump.xml']
        .map((file, i) => ({ file, staged: i < 2, unstaged: i >= 2 }));
    const q = registerJobCommands({ jobs: j.j, agents: { latest },
        worker: { commits: async () => ({ commits: [], more: false }) },
        wrote: () => undefined, showOutput: () => undefined, showError: async () => undefined,
        openExternal: async () => true, log: () => undefined, overwrites: async () => files });
    t.after(() => q.forEach((x) => x.dispose()));
    await stub.commands.get(FULL_EXPORT)!();
    const asked = stub.messages.at(-1)!;
    assert.equal(asked.options?.modal, true);
    assert.deepEqual(asked.items, [START]);
    const dialog = '<style>.wrap{font-family:var(--vscode-font-family);font-size:var(--vscode-font-size);'
        + 'color:var(--vscode-foreground);padding:1.5rem}.n{color:var(--vscode-descriptionForeground);max-width:40rem}'
        + '.dialog{background:var(--n-bg);border:1px solid var(--n-border);border-radius:6px;padding:1rem 1.25rem;'
        + 'max-width:30rem;margin:1rem 0;box-shadow:0 0 16px #00000040}.title{font-weight:600;margin-bottom:.5rem}'
        + '.title::before{content:"\\26A0  ";color:var(--vscode-editorWarning-foreground)}'
        + '.detail{color:var(--vscode-descriptionForeground);line-height:1.4}.buttons{display:flex;gap:.5rem;'
        + 'justify-content:flex-end;margin-top:1rem}.btn{padding:.25rem .9rem;border-radius:2px;'
        + 'background:var(--vscode-button-background);color:var(--vscode-button-foreground)}'
        + '.btn.second{background:var(--vscode-button-secondaryBackground);'
        + 'color:var(--vscode-button-secondaryForeground)}</style><div class="wrap"><p class="n">A drawing of the '
        + 'question VS Code asks before a full export when files not committed stand in the folders the export writes, '
        + 'its texts as the extension gives them. Cancel, Escape and closing it start nothing; with no such files it '
        + 'is not asked.</p>'
        + `<div class="dialog"><div class="title">${escapeHtml(asked.text)}</div>`
        + `<div class="detail">${escapeHtml(asked.options!.detail!)}</div><div class="buttons">`
        + `${asked.items.map((i) => `<span class="btn">${escapeHtml(i)}</span>`).join('')}`
        + '<span class="btn second">Cancel</span></div></div></div>';
    write('Job_overwrite', 'Full export: the question before it', dialog);
});
