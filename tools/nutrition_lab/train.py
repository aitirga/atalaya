"""Teach the network (net.py) on invented people: `data` makes a shard, `fit` trains on the shards.

The filter that runs at home is the one that reads each diary here, so the network never sees
anything in training that it would not see in the app.
"""

import argparse
import glob
import gzip
import json
import math
import os
from concurrent.futures import ProcessPoolExecutor
from datetime import timedelta

import numpy as np
import people
from atalaya_server.nutrition import body, net

DAY = timedelta(days=1)
LENGTH, FUTURE = 270, 60
GAP = 28  # what net.gaps says of a day


def life(job):
    seed, noise = job
    energy = seed % 3 != 0
    profile, daily, truth = people.person(seed, LENGTH + FUTURE, energy=energy)
    days = sorted(daily)
    seen = {d: daily[d] for d in days[:LENGTH]}
    paths = []

    def watch(state, step):
        path = body.outlook(state, FUTURE, noise=noise)
        paths.append([(path[h - 1]["mid"], path[h - 1]["sd"]) for h in net.AHEAD])

    _, steps = body.run(seen, days[LENGTH - 1], lambda _: profile, noise=noise, watch=watch)
    x = [net.features(s, i) for i, s in enumerate(steps)]
    y, w = [], []
    closed = 0
    for i, step in enumerate(steps):
        closed += step["gap"]["known"] > 0.5
        after = daily[days[i + 1]].get("weight")
        row = [0.0 if after is None else (after - step["next"]) / step["error"]]
        use = [float(after is not None)]  # from the first day: that is when a diary knows least
        for h, (mid, sd) in zip(net.AHEAD, paths[i], strict=True):
            row.append((truth[i + h]["level"] - mid) / sd)
            use.append(0.4 * (i > 2))
        row.append((truth[i]["noted"] / 1000 - step["maintenance"]) / step["unsure"])
        use.append(0.5 * (energy and closed > 2))
        y.append(row)
        w.append(use)
    return np.array(x, np.float32), np.array(y, np.float32), np.array(w, np.float32), *gaps(seen, truth, steps, energy)


def gaps(seen, truth, steps, energy):
    """What `net.fill` reads of this life, and what the unwritten days really held."""
    days = net.gaps(seen, steps, body.smooth(steps)) if energy else []
    g = np.zeros((LENGTH, GAP), np.float16)
    t = np.zeros((LENGTH, 4), np.float32)  # the truth, what the filter deduces, its sd, and whether it counts
    last = max(i for i, s in enumerate(steps) if "weight" in seen[s["day"]])
    for i, (usual, x, food, sd) in enumerate(days):
        gap = steps[i]["gap"]
        g[i] = x
        t[i] = truth[i]["noted_eaten"] / 1000 / usual - 1, food / usual - 1, sd / usual, 0
        t[i, 3] = i < last and gap["known"] <= 0.5 <= gap["blind"]
    return g, t


def numbers(path):
    if not path:
        return body.NOISE
    with open(path) as f:
        return json.load(f)


def data(args):
    noise = numbers(args.filter)
    with ProcessPoolExecutor(os.cpu_count()) as pool:
        lives = list(pool.map(life, [(args.first + n, noise) for n in range(args.people)], chunksize=8))
    x, y, w, g, t = (np.stack(part) for part in zip(*lives, strict=True))
    np.savez_compressed(args.out, x=x, y=np.clip(y, -8, 8), w=w, g=g, t=t)
    print(args.out, x.shape, "z-scores", np.round((y * (w > 0)).std((0, 1)), 2))


def cell(state, side=""):
    """PyTorch's GRU in the names of net.Cell."""
    parts = {k: np.split(state[f"gru.{k}_l0{side}"], 3) for k in ("weight_ih", "weight_hh", "bias_ih", "bias_hh")}
    weights = {}
    for i, gate in enumerate("rz"):
        weights[gate.upper()] = np.hstack([parts["weight_ih"][i], parts["weight_hh"][i]])
        weights[gate] = parts["bias_ih"][i] + parts["bias_hh"][i]
    weights["N"], weights["n"] = parts["weight_ih"][2], parts["bias_ih"][2]
    weights["P"], weights["p"] = parts["weight_hh"][2], parts["bias_hh"][2]
    return weights


def fill(args):
    """Teach `net.fill` what the unwritten days held, reading each diary both ways."""
    import torch

    torch.manual_seed(5)
    torch.set_num_threads(os.cpu_count())
    shards = [np.load(p) for p in sorted(glob.glob(args.shards))]
    g, t = (torch.from_numpy(np.concatenate([s[k] for s in shards])) for k in "gt")
    some = t[..., 3].sum(1) > 0
    g, t = g[some], t[some]
    hold, size, hidden = max(64, len(g) // 12), 128, args.hidden // 2

    class Model(torch.nn.Module):
        def __init__(self):
            super().__init__()
            self.gru = torch.nn.GRU(GAP, hidden, batch_first=True, bidirectional=True)
            self.out = torch.nn.Linear(2 * hidden + GAP, 2)
            torch.nn.init.zeros_(self.out.weight)
            torch.nn.init.zeros_(self.out.bias)

        def forward(self, x):
            o = self.out(torch.cat([self.gru(x)[0], x], -1))
            return torch.tanh(o[..., 0]), torch.exp(1.5 * torch.tanh(o[..., 1] / 1.5))

    def loss(model, i):
        """CRPS, and the plain error next to the filter's."""
        shift, widen = model(g[i].float())
        fact, food, sd, use = t[i].unbind(-1)
        z = (fact - food - shift) / (sd * widen)
        each = z * torch.erf(z / math.sqrt(2)) + 2 * torch.exp(-z * z / 2) / math.sqrt(math.tau)
        each = sd * widen * (each - 1 / math.sqrt(math.pi))
        # Nobody counts for more than a month of missing days.
        use = use * (30 / use.sum(1, keepdim=True)).clamp(max=1)
        rows = torch.stack([each, (fact - food - shift).abs(), (fact - food).abs()])
        return (rows * use).sum((1, 2)) / use.sum()

    model = Model()
    optimiser = torch.optim.AdamW(model.parameters(), lr=args.rate, weight_decay=3e-3)
    rounds = args.epochs * ((len(g) - hold) // size)
    schedule = torch.optim.lr_scheduler.OneCycleLR(optimiser, args.rate, total_steps=rounds + 1, pct_start=0.1)
    last, best = torch.arange(len(g) - hold, len(g)), (math.inf, None)
    for epoch in range(args.epochs):
        model.train()
        order = torch.randperm(len(g) - hold)
        for k in range(0, len(order) - size + 1, size):
            optimiser.zero_grad()
            loss(model, order[k : k + size])[0].backward()
            torch.nn.utils.clip_grad_norm_(model.parameters(), 1.0)
            optimiser.step()
            schedule.step()
        model.eval()
        with torch.no_grad():
            each = sum(loss(model, part) * len(part) for part in last.split(256)) / hold
        if each[0] < best[0]:
            best = (each[0].item(), {k: v.clone() for k, v in model.state_dict().items()})
        print("fill", epoch, [round(v, 4) for v in each.tolist()], flush=True)
    model.load_state_dict(best[1])
    state = {k: v.double().numpy() for k, v in model.state_dict().items()}
    tidy = lambda d: {k: np.round(v, 4).tolist() for k, v in d.items()}  # noqa: E731
    weights = {"ahead": tidy(cell(state)), "back": tidy(cell(state, "_reverse"))}
    weights |= tidy({"O": state["out.weight"], "o": state["out.bias"]})
    # The app's plain Python must say the same as the trained network.
    x = g[-1].float()
    with torch.no_grad():
        theirs = torch.stack(model(x[None]), -1)[0].numpy()
    rows = [[float(v) for v in day] for day in x]
    there, back = net.Cell(weights["ahead"]), net.Cell(weights["back"])
    one, two = [there.read(r) for r in rows], [back.read(r) for r in reversed(rows)][::-1]
    for i, (a, b, r) in enumerate(zip(one, two, rows, strict=True)):
        shift, widen = net.lines(weights["O"], [*a, *b, *r], weights["o"])
        ours = math.tanh(shift), math.exp(1.5 * math.tanh(widen / 1.5))
        if not np.allclose(ours, theirs[i], atol=0.01):
            raise SystemExit(f"day {i}: the app would say {ours}, the network {theirs[i]}")
    return weights


def fit(args):
    import torch

    torch.manual_seed(3)
    torch.set_num_threads(os.cpu_count())
    shards = [np.load(p) for p in sorted(glob.glob(args.shards))]
    x, y, w = (torch.from_numpy(np.concatenate([s[k] for s in shards])) for k in "xyw")
    hold = max(64, len(x) // 12)
    n = len(net.TARGETS)

    class Model(torch.nn.Module):
        def __init__(self):
            super().__init__()
            self.gru = torch.nn.GRU(x.shape[-1], args.hidden, batch_first=True)
            self.out = torch.nn.Linear(args.hidden + x.shape[-1], 2 * n)
            torch.nn.init.zeros_(self.out.weight)
            torch.nn.init.zeros_(self.out.bias)

        def forward(self, x):
            h, _ = self.gru(x)
            o = self.out(torch.cat([h, x], -1))
            return 2 * torch.tanh(o[..., :n] / 2), torch.exp(1.5 * torch.tanh(o[..., n:] / 1.5))

    def crps(y, mean, sd):
        z = (y - mean) / sd
        return sd * (
            z * torch.erf(z / math.sqrt(2)) + 2 * torch.exp(-z * z / 2) / math.sqrt(math.tau) - 1 / math.sqrt(math.pi)
        )

    def loss(model, i):
        mean, sd = model(x[i])
        each = (crps(y[i], mean, sd) * w[i]).sum((0, 1)) / w[i].sum((0, 1)).clamp(min=1)
        return each

    model = Model()
    optimiser = torch.optim.AdamW(model.parameters(), lr=args.rate, weight_decay=1e-3)
    size = 128
    rounds = args.epochs * ((len(x) - hold) // size)
    schedule = torch.optim.lr_scheduler.OneCycleLR(optimiser, args.rate, total_steps=rounds + 1, pct_start=0.1)
    zero = torch.zeros(1), torch.ones(1)
    last = torch.arange(len(x) - hold, len(x))
    plain = (crps(y[last], *zero) * w[last]).sum((0, 1)) / w[last].sum((0, 1))
    print("filter ", [round(v, 4) for v in plain.tolist()], flush=True)
    best = (math.inf, None)
    for epoch in range(args.epochs):
        model.train()
        order = torch.randperm(len(x) - hold)
        for k in range(0, len(order) - size + 1, size):
            optimiser.zero_grad()
            loss(model, order[k : k + size]).sum().backward()
            torch.nn.utils.clip_grad_norm_(model.parameters(), 1.0)
            optimiser.step()
            schedule.step()
        model.eval()
        with torch.no_grad():
            each = sum(loss(model, part) * len(part) for part in last.split(256)) / hold
        total = each.sum().item()
        if total < best[0]:
            best = (total, {k: v.clone() for k, v in model.state_dict().items()})
        print(epoch, [round(v, 4) for v in each.tolist()], round(total, 4), flush=True)
    model.load_state_dict(best[1])
    state = {k: v.double().numpy() for k, v in model.state_dict().items()}
    hidden = args.hidden
    weights = {**cell(state), "O": state["out.weight"], "o": state["out.bias"]}
    weights = {k: np.round(v, 4).tolist() for k, v in weights.items()}
    # The app's plain Python must say the same as the trained network.
    mine = net.Net(weights)
    given = x[-1]
    with torch.no_grad():
        theirs = [torch.cat(model(given[None]), -1)[0].numpy()][0]
    for t in range(len(given)):
        answer = mine.step([float(v) for v in given[t]])
        ours = [answer[k][0] for k in net.TARGETS] + [answer[k][1] for k in net.TARGETS]
        if not np.allclose(ours, theirs[t], atol=0.01):
            raise SystemExit(f"day {t}: the app would say {ours}, the network {theirs[t]}")
    noise = numbers(args.filter)
    result = {"filter": noise, "net": weights, "fill": fill(args), "people": len(x) - hold, "hidden": hidden}
    # No timestamp inside, so that the same training gives the same file.
    with open(args.out, "wb") as f, gzip.GzipFile("", "wb", fileobj=f, mtime=0) as z:
        z.write(json.dumps(result, separators=(",", ":")).encode())
    print(
        f"{args.out}: {os.path.getsize(args.out)} bytes. Score {best[0]:.4f}, the filter alone {plain.sum().item():.4f}"
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("what", choices=["data", "fit"])
    parser.add_argument("--people", type=int, default=2000)
    parser.add_argument("--first", type=int, default=1_000_000)
    parser.add_argument("--filter")
    parser.add_argument("--shards", default="shard-*.npz")
    parser.add_argument("--hidden", type=int, default=48)
    parser.add_argument("--epochs", type=int, default=14)
    parser.add_argument("--rate", type=float, default=4e-3)
    parser.add_argument("--out", required=True)
    args = parser.parse_args()
    (data if args.what == "data" else fit)(args)


if __name__ == "__main__":
    main()
