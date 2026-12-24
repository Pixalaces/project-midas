"""Agent comparison: the consensus strategy re-run with one agent removed, each on its own paper account. Same rules, same limits, same Skeptic.

If removing an agent makes no difference to results, that agent is not earning its place."""
from ..strategies import Consensus


class Without(Consensus):
    drop = ()

    def signal(s, m, ctx):
        v = {k: x for k, x in ctx["votes"](m).items() if k not in s.drop}; live = {k: x[0] for k, x in v.items() if x[0] is not None}
        if len(live) < 3 - len(s.drop): return
        pad = {f"_{i}": (sum(live.values()) / len(live), "") for i in range(max(0, 3 - len(live)))}      # keeps the original rule's average and its three-vote minimum satisfied
        r = super().signal(m, dict(ctx, votes=lambda _: v | pad))
        if r: r[-1]["votes"] = live
        return r


def without_agents():
    out = []
    for pid, name, drop in (("XN", "Consensus without News", ("news",)), ("XS", "Consensus without Sentiment", ("sentiment",)), ("XB", "Consensus without both", ("news", "sentiment"))):
        s = Without(); s.pid, s.name, s.drop = pid, name, drop; out.append(s)
    return out
