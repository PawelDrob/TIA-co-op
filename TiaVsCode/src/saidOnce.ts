// A worker's error said once for errors in a row of all the views: the extension makes one (extension.ts) and gives
// it to the TIA Viewer, TIA Changes, TIA History and the TIA Diff tab, so that a worker that is down is said once,
// not by each view open.
//
//   failed(e)   a request failed: e is said through say, unless an error was said and no request succeeded since
//   ok()        a request of any view did not fail: the next error is said again
export class SaidOnce {
    private failing = false;
    constructor(private readonly say: (e: unknown) => Promise<void>) {}
    ok(): void {
        this.failing = false;
    }
    failed(e: unknown): void {
        if (!this.failing) {
            this.failing = true;
            void this.say(e);
        }
    }
}
