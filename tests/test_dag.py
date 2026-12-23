"""Independent set-ancestry model for interleaved merges across many branches."""
from itertools import combinations
import random

from native import StoreCase, records


class DagTests(StoreCase):
    def assert_branch(self, branch, expected):
        self.assertEqual({r["id"]: r["text"] for r in records(self.raw("scan", "--branch", branch))}, expected)

    def test_interleaved_independent_heads_and_all_maximal_bases(self):
        names = ["main", "b", "c", "d", "e"]
        heads = dict.fromkeys(names, 0)
        data = {0: {}}
        ancestors = {0: {0}}
        links = {}
        rng = random.Random(9204)
        for name in names[1:]:
            self.raw("branch", "create", name)
        serial = len(names)-1
        ambiguous = conflicts = 0

        for step in range(285):
            target, source = rng.sample(names, 2)
            x, y = heads[target], heads[source]
            state = data[x].copy()
            if step < 15 or rng.random() < 0.53:
                key = "task/" + str(rng.randrange(9))
                if key in state and rng.random() < 0.24:
                    del state[key]
                    self.raw("delete", key, "--branch", target, "--if-head", str(x))
                else:
                    state[key] = "v" + str(step)
                    self.raw("put", key, "--type", "text", state[key], "--branch", target, "--if-head", str(x))
                parents = [x] if x else []
            else:
                common = ancestors[x] & ancestors[y]
                maximal = {p for p in common if all(p == q or p not in ancestors[q] for q in common)}
                base = min(maximal)
                flags = [source, "--branch", target, "--if-head", str(x), "--if-source", str(y)]
                if len(maximal) > 1:
                    ambiguous += 1
                    failure = self.fail_with("ERR_AMBIGUOUS_BASE", "merge", *flags, "--dry-run", rc=5)
                    self.assertEqual(set(failure["bases"]), maximal)
                    flags += ["--base", str(base)]
                preview = self.result("merge", *flags, "--dry-run")
                self.assertEqual((preview["base"], preview["ours"], preview["theirs"]), (base, x, y))
                clashing = set()
                policy = rng.choice(["ours", "theirs"])
                for key in data[base].keys() | data[x].keys() | data[y].keys():
                    old, a, b = [data[point].get(key) for point in (base, x, y)]
                    if a == b or b == old:
                        continue
                    if a != old:
                        clashing.add(key)
                        if policy == "ours":
                            continue
                    if b is None:
                        del state[key]
                    else:
                        state[key] = b
                conflicts += len(clashing)
                self.assertEqual([v["id"] for v in preview["conflicts"]], sorted(clashing))
                result = self.result("merge", *flags, "--"+policy)
                if y in ancestors[x]:
                    self.assertTrue(result["up_to_date"])
                    self.assertEqual(result["commit"], x)
                    continue
                parents = [x, y]
                self.assertEqual(result["commit"], serial+1)
            serial += 1
            heads[target] = serial
            data[serial] = state
            links[serial] = parents
            ancestors[serial] = {0, serial}.union(*(ancestors[p] for p in parents))
            if step % 17 == 0:
                self.assert_branch(target, state)
                self.raw("verify")
        self.assertGreater(ambiguous, 0)
        self.assertGreater(conflicts, 0)
        for branch, tip in heads.items():
            self.assert_branch(branch, data[tip])
            log = records(self.raw("log", "--branch", branch))
            self.assertEqual([r["commit"] for r in log], sorted(ancestors[tip] - {0}, reverse=True))
            for r in log:
                self.assertEqual(r["parents"], links[r["commit"]])
        for a, b in combinations(names, 2):
            x, y = data[heads[a]], data[heads[b]]
            expected = [k for k in sorted(x.keys()|y.keys()) if x.get(k) != y.get(k)]
            self.assertEqual([r["id"] for r in self.result("diff", a, b)["changes"]], expected)
        packed = self.dir / "packed"
        self.raw("compact", "--output", packed)
        self.call("verify", packed)
        for branch in names:
            self.assertEqual(self.raw("scan", "--branch", branch), self.call("scan", packed, "--branch", branch))
