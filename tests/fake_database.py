"""In-memory Firebase boundary for tests; never connects to a live database."""

from copy import deepcopy


class FakeDatabase:
    def __init__(self, data):
        self.data = deepcopy(data)
        self.fail_on = None

    def reference(self, path):
        return FakeReference(self, path)


class FakeReference:
    def __init__(self, database, path):
        self.database = database
        self.path = path.strip("/")

    def get(self):
        if self.database.fail_on == self.path:
            raise TimeoutError("simulated Firebase timeout")
        value = self.database.data
        for key in self.path.split("/"):
            if not isinstance(value, dict) or key not in value:
                return None
            value = value[key]
        return deepcopy(value)

    def set(self, value):
        if self.database.fail_on == self.path:
            raise TimeoutError("simulated Firebase timeout")
        node = self.database.data
        parts = self.path.split("/")
        for key in parts[:-1]:
            node = node.setdefault(key, {})
        node[parts[-1]] = deepcopy(value)

    def transaction(self, update):
        self.set(update(self.get()))

    def delete(self):
        node = self.database.data
        parts = self.path.split("/")
        for key in parts[:-1]:
            if key not in node:
                return
            node = node[key]
        node.pop(parts[-1], None)
