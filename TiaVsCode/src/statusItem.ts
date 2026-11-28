// The TIA item of the status bar, from the last snapshot (agents.ts): the row of the project the window has open, and
// how many things need a person across every project, in the worker's words.
//
//   TIA Plant: ▸ export blocks 31/115 2:15 · 2.4 GB · ● 2 need you   a project open: its row, the memory of its TIA,
//                                                                     the needs
//   TIA Plant: ○ Bridge idle · 2.4 GB                                 a project open, nothing needs a person
//   TIA: ● 2 need you, TIA: Nothing needs you                         no project open
//   TIA: not read                                                     no snapshot: its error in the tooltip, a click
//                                                                     shows the output
//
// The words "Free" or "busy" are not there: whether a TIA is free for a job is the job's to find out, and a person
// may be working in a TIA whose bridge is idle.
//
// The project open is the first of the snapshot's opened: the first folder of the workspace that is a project repo or
// lies in one. A click opens its TIA Status tab; with none open, it shows the TIA Agents view. Hidden until the first
// answer or error.
import * as vscode from 'vscode';
import type { Agents } from './agents';
import { agentWords, AGENTS_VIEW, OPEN_STATUS } from './agentsTree';
import type { StatusSnapshot } from './workerClient';

export const STATUS_ITEM = 'tiaCoop.status';

// A name shown as written: "$(" would start an icon in the status bar, so a zero-width space breaks it
export function plain(text: string): string {
    return text.replace(/\$\(/g, '$​(');
}

export interface Shown {
    text: string;
    tooltip: string;
    command: vscode.Command;
}

export function shown(s: StatusSnapshot | undefined, error: string | undefined): Shown {
    const agents = { command: `${AGENTS_VIEW}.focus`, title: 'Show TIA Agents' };
    if (error || !s || s.error) {
        return {
            text: 'TIA: not read', tooltip: `The agents could not be read: ${error ?? s?.error ?? ''}`,
            command: { command: 'tiaCoop.showOutput', title: 'Show the TIA Bridge output' },
        };
    }
    const summary = s.summary!;
    const needs = summary.count ? `${summary.mark} ${summary.text}` : '';
    const p = s.projects!.find((x) => x.name === s.opened![0]);
    if (!p) {
        return { text: `TIA: ${needs || summary.text}`, tooltip: 'TIA Agents: what the agents do in TIA', command: agents };
    }
    const tooltip = [p.name, ...p.agents.map(agentWords), needs].filter((x) => x).join('\n');
    const memory = p.memory.length ? ` · ${p.memory.join(', ')}` : '';
    return {
        text: plain(`TIA ${p.name}: ${p.row.mark} ${p.row.text}`) + memory + (needs ? ` · ${needs}` : ''), tooltip,
        command: { command: OPEN_STATUS, title: 'Open TIA Status', arguments: [p.name] },
    };
}

export class StatusItem implements vscode.Disposable {
    private readonly item: vscode.StatusBarItem;
    private readonly subscription: vscode.Disposable;
    private drawn = '';

    constructor(private readonly agents: Agents) {
        this.item = vscode.window.createStatusBarItem(STATUS_ITEM, vscode.StatusBarAlignment.Left, 0);
        this.item.name = 'TIA';
        this.subscription = agents.onDidChange(() => this.update());
    }

    // Each setter of VS Code's item sends it to the window: only what changed is set
    private update(): void {
        const s = shown(this.agents.latest, this.agents.error);
        const now = JSON.stringify(s);
        if (now === this.drawn) {
            return;
        }
        this.drawn = now;
        this.item.text = s.text;
        this.item.tooltip = s.tooltip;
        this.item.command = s.command;
        this.item.show();
    }

    dispose(): void {
        this.subscription.dispose();
        this.item.dispose();
    }
}
