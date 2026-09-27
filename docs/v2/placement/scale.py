"""Build padded libraries: an eval state + N distractor subjects interleaved among the real subjects."""
import json, random, sys
from pathlib import Path
from lib import Library, Node


def padded(lib: Library, distractors: list[dict], n_subjects: int, seed: int = 7) -> Library:
    rng = random.Random(seed)
    subjects = distractors[:n_subjects]
    real_roots = lib.roots()
    order = [("real", r) for r in real_roots] + [("d", s) for s in subjects]
    rng.shuffle(order)
    out = Library(next_id=lib.next_id)
    nid = lib.next_id
    def add(node):
        out.nodes[node.id] = node
    for kind, x in order:
        if kind == "real":
            for i in [x, *sorted(lib.descendants(x), key=lambda i: (lib.depth(i), int(i[1:])))]:
                add(Node(**lib.nodes[i].__dict__))
        else:
            rid = f"n{nid}"; nid += 1
            add(Node(rid, x["title"], x["summary"], None))
            for a in x["areas"]:
                aid = f"n{nid}"; nid += 1
                add(Node(aid, a["title"], "", rid))
                for c in a["children"]:
                    add(Node(f"n{nid}", c, "", aid)); nid += 1
    out.links = list(lib.links)
    out.next_id = nid
    return out


if __name__ == "__main__":
    lib = Library.load(Path(sys.argv[1]))
    d = json.load(open("runs/distractors.json"))
    for n in (40, 120):
        p = padded(lib, d, n)
        print(n, len(p.nodes), len(p.outline()), "chars")
