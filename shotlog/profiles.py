"""Local jersey profiles. Keep camera layouts and uniforms separate."""
import json
import threading

import numpy as np

from shotlog.shirts import Shirts


class Profiles:
    def __init__(self, folder):
        self.path = folder / "jerseys.json"
        self.lock = threading.RLock()
        self.data = json.loads(self.path.read_text(encoding="utf8")) if self.path.exists() else {}
        self.mode = self.data.get("mode", "semi")

    def write(self):
        self.data["mode"] = self.mode
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(self.data), encoding="utf8")
        tmp.replace(self.path)

    def keys(self, players, groups, view):
        for i, player in enumerate(players):
            g = groups[i]
            if groups.count(g) != 1:
                continue
            identity = ["id", player["id"]] if player.get("id") else ["name", player["name"].casefold()]
            yield g, json.dumps([identity, player["shirt"], player.get("secondary", ""), view])

    def save(self, players, groups, shirts):
        with self.lock:
            for g, key in self.keys(players, groups, shirts.taught):
                if shirts.rows.get(g) or shirts.isolated.get(g):
                    self.data[key] = dict(rows=np.round(shirts.rows[g], 5).tolist(), spots=shirts.spots[g],
                                          isolated=shirts.isolated.get(g, []))
            self.write()

    def forget(self, players, groups, view, group):
        with self.lock:
            for g, key in self.keys(players, groups, view):
                if g == group:
                    self.data.pop(key, None)
            self.write()

    def restore(self, players, groups, view):
        shirts = Shirts(max(groups) + 1, view)
        with self.lock:
            for g, key in self.keys(players, groups, view):
                if key in self.data:
                    shirts.rows[g] = [np.array(row) for row in self.data[key]["rows"]]
                    shirts.spots[g] = list(self.data[key]["spots"])
                    shirts.isolated[g] = list(self.data[key].get("isolated", []))
        return shirts
