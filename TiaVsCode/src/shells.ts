// Shells: the webviews that show a fragment of the worker, each in the page of webview.ts, kept up with the theme.
//
//   Shells.options        the webview options a shell needs: scripts on, no local files
//   show(host, title, body) the page of that fragment or notice in the host's webview, in the theme's colours; the host
//                         (a WebviewPanel or WebviewView) is followed until it is disposed, from before the theme is
//                         read: one disposed meanwhile gets nothing. Of two shows of a host, the later one is
//                         written, though the earlier one's theme is read later
//
// When the theme's block changes, each page gets it as a message, which keeps where the page stands. A webview that
// is hidden and not kept drops messages, and VS Code makes it again from its html when shown: such a page gets its
// html again, in the new theme. A page that took the block by message keeps its html with the block before: when
// VS Code makes it again from that html, its script says so (THEME_LOADED) and it gets the block by message once
// more, drawn for a moment in the block before.
import * as vscode from 'vscode';
import type { ThemeService } from './themeService';
import { newNonce, shellHtml, THEME_LOADED, themeMessage } from './webview';

export interface ShellHost {
    readonly webview: vscode.Webview;
    readonly onDidDispose: vscode.Event<void>;
}

interface Followed {
    subscriptions: vscode.Disposable[];
    shows: number;                // the shows of the host so far: only the last one writes
}

interface Shown {
    title: string;
    body: string;
    written: string;              // the theme's block in the html
}

export class Shells implements vscode.Disposable {
    static readonly options: vscode.WebviewOptions = { enableScripts: true, localResourceRoots: [] };
    private readonly shown = new Map<ShellHost, Shown>();
    private readonly followed = new Map<ShellHost, Followed>();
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
        let f = this.followed.get(host);
        if (!f) {
            f = {
                subscriptions: [
                    host.onDidDispose(() => this.forget(host)),
                    host.webview.onDidReceiveMessage((m: unknown) => {
                        if ((m as { type?: unknown } | undefined)?.type === THEME_LOADED) {
                            this.made(host);
                        }
                    }),
                ],
                shows: 0,
            };
            this.followed.set(host, f);
        }
        const show = ++f.shows;
        await this.themes.css();
        if (this.followed.get(host) !== f || f.shows !== show) {
            return;                     // disposed, or shown again, while the theme was read
        }
        const s: Shown = { title, body, written: '' };
        this.shown.set(host, s);
        this.write(host, s);
    }

    dispose(): void {
        this.subscription.dispose();
        for (const host of [...this.followed.keys()]) {
            this.forget(host);
        }
    }

    // The theme's block as last read, at the moment the html is set: a change after it comes as a message
    private write(host: ShellHost, s: Shown): void {
        s.written = this.themes.latest;
        host.webview.html = shellHtml({
            cspSource: host.webview.cspSource, nonce: newNonce(), title: s.title, themeCss: s.written, body: s.body,
        });
    }

    // The page is made from its html: when the theme changed since, it gets the block by message
    private made(host: ShellHost): void {
        const s = this.shown.get(host);
        if (s && s.written !== this.themes.latest) {
            void host.webview.postMessage(themeMessage(this.themes.latest));
        }
    }

    private forget(host: ShellHost): void {
        for (const d of this.followed.get(host)?.subscriptions ?? []) {
            d.dispose();
        }
        this.followed.delete(host);
        this.shown.delete(host);
    }
}
