// Shells: the webviews that show a fragment of the worker, each in the page of webview.ts, kept up with the theme.
//
//   Shells.options        the webview options a shell needs: scripts on, no local files
//   show(host, title, body) the page of that fragment or notice in the host's webview, in the theme's colours; the host
//                         (a WebviewPanel or WebviewView) is followed until it is disposed
//
// When the theme's block changes, each page gets it as a message, which keeps where the page stands. A webview that
// is hidden and not kept drops messages, and VS Code makes it again from its html when shown: such a page gets its
// html again, in the new theme.
import * as vscode from 'vscode';
import type { ThemeService } from './themeService';
import { newNonce, shellHtml, themeMessage } from './webview';

export interface ShellHost {
    readonly webview: vscode.Webview;
    readonly onDidDispose: vscode.Event<void>;
}

interface Shown {
    title: string;
    body: string;
    disposal: vscode.Disposable;
}

export class Shells implements vscode.Disposable {
    static readonly options: vscode.WebviewOptions = { enableScripts: true, localResourceRoots: [] };
    private readonly shown = new Map<ShellHost, Shown>();
    private readonly subscription: vscode.Disposable;

    constructor(private readonly themes: ThemeService) {
        this.subscription = themes.onDidChange((css) => {
            for (const [host, s] of this.shown) {
                void host.webview.postMessage(themeMessage(css)).then((delivered) => {
                    if (!delivered && this.shown.get(host) === s) {
                        this.write(host, s);
                    }
                });
            }
        });
    }

    async show(host: ShellHost, title: string, body: string): Promise<void> {
        await this.themes.css();
        const old = this.shown.get(host);
        const s: Shown = { title, body, disposal: old?.disposal ?? host.onDidDispose(() => this.forget(host)) };
        this.shown.set(host, s);
        this.write(host, s);
    }

    dispose(): void {
        this.subscription.dispose();
        for (const host of [...this.shown.keys()]) {
            this.forget(host);
        }
    }

    // The theme's block as last read, at the moment the html is set: a change after it comes as a message
    private write(host: ShellHost, s: Shown): void {
        host.webview.html = shellHtml({
            cspSource: host.webview.cspSource, nonce: newNonce(), title: s.title, themeCss: this.themes.latest,
            body: s.body,
        });
    }

    private forget(host: ShellHost): void {
        this.shown.get(host)?.disposal.dispose();
        this.shown.delete(host);
    }
}
