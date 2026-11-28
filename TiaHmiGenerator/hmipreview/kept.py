"""Kept: values that never change for their key (a blob by its id, the files of a commit by its id, what is read of a
document's bytes), the newest up to a size, for a process that asks the same again and again (the VS Code worker).
TiaChangeReports.source has its twin, as it does not import this package."""
import collections


class Kept:
    """Values by key, the newest up to most, each of size(key, value); the newest is kept whatever its size."""

    def __init__(self, most, size=lambda k, v: 1):
        self.most, self.size = most, size
        self._items = collections.OrderedDict()
        self.held = 0

    def get(self, k):
        """The value of k, None when none is kept."""
        v = self._items.get(k)
        if v is not None:
            self._items.move_to_end(k)
        return v

    def put(self, k, v):
        if k in self._items:
            self.held -= self.size(k, self._items.pop(k))
        self._items[k] = v
        self.held += self.size(k, v)
        while self.held > self.most and len(self._items) > 1:
            self.held -= self.size(*self._items.popitem(last=False))
        return v
