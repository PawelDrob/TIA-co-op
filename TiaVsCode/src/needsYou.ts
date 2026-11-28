// NeedsYou: a notification for each new thing that needs a person, once, across the snapshots of the polls, the
// windows of VS Code and its starts.
//
//   new NeedsYou(memento, say, now = Date.now)
//   seen(needs, focused, enabled)   the needs of a snapshot (status_snapshot's needs, in its order): each one not said
//                                   yet is said by say, in that order, when the window has the focus
//
// A need is the same thing as long as its key is the same: the worker makes the key of what the thing is (a TIA's
// process, a bridge and its prompt, its call, ...: TiaVsCode\worker\status.py, NEED_KEYS), so a thing gone and there
// again under the same key is the same thing still, and is not said again; a new key is a new thing. The keys said are
// kept in the memento (the extension's globalState, which every window of VS Code shares and which outlives a
// restart) with when each was last seen, and forgotten KEEP_MS after that.
//
// - A window without the focus says nothing: what came up meanwhile is said when it gets the focus, if it is still
//   there and no other window said it. Of two windows, the one a person works in says it.
// - With tiaCoop.notifyOnNeedsYou off (enabled false) nothing is said, but what is there is kept as said, so that
//   turning it on says only what comes up after.
// - The memento is written only when a key is said, forgotten, or last seen over SEEN_MS before: not each poll.
export const SAID = 'tiaCoop.needsSaid';
export const KEEP_MS = 7 * 24 * 3600_000;
export const SEEN_MS = 3600_000;

export interface Memento {
    get<T>(key: string): T | undefined;
    update(key: string, value: unknown): Thenable<void>;
}

export interface SaidNeed {
    key: string;
}

export class NeedsYou<N extends SaidNeed> {
    constructor(private readonly memento: Memento, private readonly say: (n: N) => void,
        private readonly now: () => number = Date.now) {}

    seen(needs: readonly N[], focused: boolean, enabled: boolean): void {
        const now = this.now();
        const said: Record<string, number> = { ...this.memento.get<Record<string, number>>(SAID) ?? {} };
        let changed = false;
        for (const n of needs) {
            if (!n.key) {
                continue;
            }
            if (!(n.key in said)) {
                if (!focused && enabled) {
                    continue;               // said when the window has the focus
                }
                if (enabled) {
                    this.say(n);
                }
                said[n.key] = now;
                changed = true;
            } else if (now - said[n.key] > SEEN_MS) {
                said[n.key] = now;
                changed = true;
            }
        }
        for (const [key, at] of Object.entries(said)) {
            if (now - at > KEEP_MS) {
                delete said[key];
                changed = true;
            }
        }
        if (changed) {
            void this.memento.update(SAID, said);
        }
    }
}
