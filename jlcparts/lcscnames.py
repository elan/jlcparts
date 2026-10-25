"""
What LCSC calls each of JLC's categories, so Kiln can find a category by either name.

JLC and LCSC sell the same parts under two taxonomies: JLC's "Pogo Pin Spring Probe Connector" is
LCSC's "Contacts, Spring Loaded (Pogo Pins), and Pressure". There is no published mapping, so we
look up a category's best-stocked parts on LCSC and record which LCSC category each one is in.

The answers are kept per part in a checked-in JSON file, keyed "Family / Leaf", each one the part's
LCSC category path (empty when LCSC doesn't list the part):

    {"Connectors / Pogo Pin Spring Probe Connector":
        {"C2988082": ["Connectors, Interconnects", "Contacts", "Contacts, Spring Loaded ..."], ...}}

LCSC throttles hard (403s after a few thousand requests), so this runs by hand and only probes
categories the file doesn't have yet; the nightly build just reads the file. Which names a category
gets is decided at build time by `namesFor`, so the rule can change without probing again.
"""

import gzip
import json
import os
import time
from concurrent.futures import ThreadPoolExecutor

import click
import requests

DETAIL = "https://wmsc.lcsc.com/ftps/wm/product/detail"
UA = ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/124.0 Safari/537.36")
DEFAULT_PATH = os.path.join(os.path.dirname(__file__), "data", "lcsc_names.json")


def key(category, subcategory):
    return f"{category} / {subcategory}"


def load(path):
    """The recorded answers, or none yet."""
    if not path or not os.path.exists(path):
        return {}
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def namesFor(answers, leaf):
    """The LCSC names worth searching by for one category: LCSC's leaves, then the groups above them.

    LCSC's top level ("Passives", "Integrated Circuits (ICs)") is too broad to search by and is left
    out; the levels between are what people look for ("Contacts", "FETs, MOSFETs"). A name needs two
    of the sampled parts behind it: a single part is usually one LCSC misfiled, and searching by its
    category would surface this one for no visible reason. A category with only one listed part
    keeps that part's names. Names equal to the leaf's own add nothing and are dropped.
    """
    paths = [path for path in answers.values() if path]
    floor = 2 if len(paths) > 1 else 1

    def ranked(names):
        counts = {}
        for name in names:
            counts[name] = counts.get(name, 0) + 1
        return [n for n in sorted(counts, key=lambda n: (-counts[n], n)) if counts[n] >= floor]

    leaves = ranked(path[-1] for path in paths)
    groups = ranked(name for path in paths for name in dict.fromkeys(path[1:-1]))
    names = leaves + [g for g in groups if g not in leaves]
    return [n for n in names if n.casefold() != leaf.casefold()]


def topParts(snapshot, perCategory):
    """The best-stocked parts of each category in a Kiln snapshot: {(family, leaf): [lcsc, ...]}."""
    cats, parts = {}, {}
    with gzip.open(snapshot, "rt", encoding="utf-8") as f:
        fields = json.loads(f.readline())["fields"]
        lcscF, catF, stockF = fields.index("lcsc"), fields.index("category"), fields.index("stock")
        for line in f:
            op = json.loads(line)
            if op[0] == "c":
                cats[op[1]] = (op[2], op[3])
            elif op[0] == "u":
                row = op[1]
                parts.setdefault(row[catF], []).append((row[stockF] or 0, row[lcscF]))
    return {cats[c]: [lcsc for _, lcsc in sorted(rows, reverse=True)[:perCategory]]
            for c, rows in parts.items() if c in cats}


def lookup(session, lcsc, attempts=4):
    """LCSC's category path for one part: [] when LCSC doesn't list it, None when LCSC won't answer."""
    for attempt in range(attempts):
        try:
            resp = session.get(DETAIL, params={"productCode": lcsc}, timeout=30)
            if resp.status_code == 200:
                result = (resp.json() or {}).get("result") or {}
                path = [p.get("catalogNameEn") for p in result.get("parentCatalogList") or []]
                return [n for n in path + [result.get("catalogName")] if n] if result else []
        except (requests.RequestException, ValueError):
            pass
        time.sleep(30 * (attempt + 1))      # a 403 here is throttling; it clears in a minute or so
    return None


@click.command("lcscnames")
@click.argument("snapshot", type=click.Path(dir_okay=False, exists=True))
@click.option("--out", type=click.Path(dir_okay=False), default=DEFAULT_PATH, show_default=True)
@click.option("--samples", type=int, default=5, show_default=True, help="Parts looked up per category")
@click.option("--all", "probeAll", is_flag=True, help="Probe every category again, not just new ones")
@click.option("--throttle", type=float, default=0.5, show_default=True, help="Seconds between requests")
def lcscNames(snapshot, out, samples, probeAll, throttle):
    """
    Record what LCSC calls each category in a Kiln SNAPSHOT, probing only categories not yet in OUT.
    """
    # 1. Find the categories still to probe, and the parts to ask about for each.
    recorded = load(out)
    todo = {pair: parts for pair, parts in topParts(snapshot, samples).items()
            if probeAll or key(*pair) not in recorded}
    print(f"{len(todo)} categories to probe", flush=True)

    # 2. Ask LCSC, two at a time. A category is recorded only once LCSC answered for every part,
    #    even if only to say it doesn't list them, so a throttled one is retried on the next run.
    session = requests.Session()
    session.headers["User-Agent"] = UA

    def probe(lcsc):
        name = lookup(session, lcsc)
        time.sleep(throttle)
        return lcsc, name

    with ThreadPoolExecutor(2) as pool:
        for i, (pair, parts) in enumerate(sorted(todo.items())):
            answers = dict(pool.map(probe, parts))
            if all(path is not None for path in answers.values()):
                recorded[key(*pair)] = answers
            print(f"  {i + 1}/{len(todo)} {key(*pair)}: {namesFor(answers, pair[1]) or '-'}", flush=True)

            # 3. Save as we go, so an interrupted run keeps what it learned.
            if (i + 1) % 20 == 0 or i + 1 == len(todo):
                os.makedirs(os.path.dirname(os.path.abspath(out)), exist_ok=True)
                with open(out, "w", encoding="utf-8") as f:
                    json.dump(recorded, f, indent=1, sort_keys=True, ensure_ascii=False)
