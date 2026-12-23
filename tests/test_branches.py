"""A snapshot-copy oracle independent of the persistent index and its wire format."""
import base64
import json
import random

from native import StoreCase, lines, records


def payload(n):
    if n % 3 == 0:
        return {"doc": {"n": n, "label": "é"}}
    if n % 3 == 1:
        return {"text": f"note\n{n}"}
    return {"base64": base64.b64encode(bytes([n, 0, 255])).decode()}


def projected(data):
    return {k: v for k, v in data.items() if k in {"doc", "text", "base64"}}


class BranchTests(StoreCase):
    def test_scoped_updates_leave_active_head_alone_even_at_genesis(self):
        self.raw("branch", "create", "lab")
        self.raw("put", "x", "--type", "text", "v1", "--branch", "lab")
        self.fail_with("ERR_NOT_FOUND", "get", "x", rc=3)
        self.assertEqual(self.result("status")["head_rev"], 0)
        self.raw("put", "x", "--type", "text", "main")
        self.raw("put", "x", "--type", "text", "v3", "--branch", "lab")
        self.assertEqual(self.result("get", "x", "--branch", "lab", "--rev", "2")["text"], "v1")
        self.assertEqual(self.result("get", "x", "--rev", "3")["text"], "main")
        self.assertEqual(self.result("get", "x", "--commit", "2")["text"], "v1")
        self.fail_with("ERR_NOT_FOUND", "get", "x", "--commit", "1", rc=3)
        self.assertEqual([x["commit"] for x in records(self.raw("log", "--branch", "lab"))], [4, 2])
        self.assertEqual([x["commit"] for x in records(self.raw("log"))], [3])
        self.raw("branch", "drop", "lab")
        self.fail_with("ERR_NOT_FOUND", "get", "x", "--branch", "lab", rc=3)
        self.fail_with("ERR_INVALID_ARG", "branch", "drop", "main")
        self.raw("verify")

    def test_diff_is_by_content_and_kind(self):
        self.atomic(dict(op="put", id="a", text="same"), dict(op="put", id="b", text="bye"),
                    dict(op="put", id="c", doc={}))
        self.raw("snapshot", "create", "before")
        self.raw("branch", "create", "before")
        self.atomic(dict(op="put", id="a", text="same"), dict(op="delete", id="b"),
                    dict(op="put", id="c", text="{}"), dict(op="put", id="d", base64="AAE="))
        r = self.result("diff", "snapshot:before", "@", "--values")
        self.assertEqual([(x["id"], x["change"]) for x in r["changes"]],
                         [("b", "removed"), ("c", "modified"), ("d", "added")])
        self.assertEqual(r["changes"][-1]["after"]["base64"], "AAE=")
        self.assertEqual(self.result("diff", "before", "snapshot:before")["count"], 0)
        self.assertEqual(self.result("diff", "before", "@", "--prefix", "b")["count"], 1)
        self.raw("branch", "create", "rescue", "--snapshot", "before")
        self.raw("snapshot", "drop", "before")
        self.raw("use", "rescue")
        self.assertEqual(self.result("get", "b")["text"], "bye")

    def test_copy_on_write_split_and_reopen(self):
        items = [dict(op="put", id=f"id/{n:05}/" + "k" * 220, doc={"n": n}) for n in range(3000)]
        self.atomic(*items)
        self.raw("snapshot", "create", "base")
        self.raw("branch", "create", "lab")
        start = self.db.stat().st_size
        patch = [dict(op="put", id=items[91]["id"], text=f"v{i}") for i in range(513)]
        self.raw("batch", "--atomic", "--branch", "lab", data=lines(patch))
        # One path in a multi-level tree, not another 750 KiB index.
        self.assertLess(self.db.stat().st_size - start, 190000)
        self.assertEqual(self.result("get", patch[0]["id"], "--branch", "lab")["text"], "v512")
        self.assertEqual(self.result("get", patch[0]["id"], "--snapshot", "base")["doc"], {"n": 91})
        self.assertEqual(self.result("diff", "main", "lab")["count"], 1)
        self.assertGreater(self.result("verify")["pages"], 100)
        self.assertEqual(len(records(self.raw("scan", "--prefix", "id/000", "--branch", "lab"))), 100)

    def test_sequential_log_tail_limits(self):
        queries = [dict(op="put", id=f"p-{i}", text="t") for i in range(200)]
        self.call("--durability", "buffered", "batch", self.db, data=lines(queries))
        self.assertLessEqual(self.result("status")["tail_rows"], 64)
        self.raw("put", "big", "--type", "bytes", "--stdin", data=bytes(262145))
        self.assertEqual(self.result("status")["tail_bytes"], 0)
        self.assertEqual(self.result("verify")["latest_rev"], 201)

    def test_randomized_branch_oracle(self):
        for seed in [19, 51, 97]:
            with self.subTest(seed=seed):
                self.db = self.dir / f"model-{seed}"
                self.raw("init")
                self.compare_random(seed, 250)

    def compare_random(self, seed, steps):
        rng = random.Random(seed)
        active = "main"
        views = {"main": {}}
        heads = {"main": 0}
        snapshots = {}
        ancestors = {0: []}
        counter = rev = 0

        def choose(d):
            return rng.choice(list(d))

        for step in range(steps):
            branch = choose(views)
            option = rng.randrange(12)
            counter += 1
            if option == 0 and len(views) < 9:
                name = f"b-{step}"
                if snapshots and rng.randrange(2):
                    snap = choose(snapshots)
                    self.raw("branch", "create", name, "--snapshot", snap)
                    original, head = snapshots[snap]
                else:
                    self.raw("branch", "create", name, "--from", branch)
                    original, head = views[branch], heads[branch]
                views[name], heads[name] = original.copy(), head
            elif option == 1 and len(views) > 1 and branch != active:
                self.raw("use", branch)
                active = branch
            elif option == 2:
                snap = f"s-{step}"
                self.raw("snapshot", "create", snap)
                snapshots[snap] = (views[active].copy(), heads[active])
            elif option == 3 and branch != active:
                self.raw("branch", "drop", branch)
                del views[branch], heads[branch]
            elif option == 4 and snapshots:
                snap = choose(snapshots)
                self.raw("snapshot", "drop", snap)
                del snapshots[snap]
            else:
                changes = []
                state = views[branch]
                for _ in range(rng.randint(1, 4)):
                    rev += 1
                    if state and not rng.randrange(5):
                        key = choose(state)
                        changes.append(dict(op="delete", id=key))
                        del state[key]
                    else:
                        key = "k-" + str(rng.randrange(18))
                        value = payload(rng.randrange(12))
                        state[key] = (value, rev)
                        changes.append(dict(op="put", id=key, **value))
                result = records(self.raw("batch", "--atomic", "--branch", branch, data=lines(changes)))
                self.assertEqual(result[-1]["rev"], rev)
                ancestors[counter] = [counter] + ancestors[heads[branch]]
                heads[branch] = counter
            if step % 11 == 0 or step + 1 == steps:
                self.assertEqual(self.result("status")["branch"], active)
                self.assertEqual(self.result("verify")["latest_rev"], rev)
                self.assertEqual({x["name"]: x["commit"] for x in self.result("branch", "list")["branches"]}, heads)
                a, b = choose(views), choose(views)
                got = records(self.raw("scan", "--branch", a))
                self.assertEqual({r["id"]: (projected(r), r["rev"]) for r in got}, views[a])
                changes = self.result("diff", a, b)["changes"]
                expected = sorted(k for k in set(views[a]) | set(views[b])
                                  if views[a].get(k, (None,))[0] != views[b].get(k, (None,))[0])
                self.assertEqual([x["id"] for x in changes], expected)
                log = records(self.raw("log", "--branch", b))
                self.assertEqual([x["commit"] for x in log], ancestors[heads[b]])
                if snapshots:
                    snap = choose(snapshots)
                    got = records(self.raw("scan", "--snapshot", snap))
                    self.assertEqual({r["id"]: (projected(r), r["rev"]) for r in got}, snapshots[snap][0])
        archive = self.dir / f"{seed}.dump"
        new = self.dir / f"{seed}.db"
        self.raw("dump", "--output", archive)
        self.call("load", new, archive)
        self.assertEqual(self.db.read_bytes(), new.read_bytes())
