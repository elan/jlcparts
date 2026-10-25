from jlcparts.kilncatalog import Registry, categoryEntries
from jlcparts.lcscnames import key, namesFor

POGO = "Contacts, Spring Loaded (Pogo Pins), and Pressure"
POGO_PATH = ["Connectors, Interconnects", "Contacts", POGO]


def test_leaves_then_groups_never_the_top_level():
    answers = {"C1": POGO_PATH, "C2": POGO_PATH, "C3": POGO_PATH,
               "C4": ["Connectors, Interconnects", "Rectangular Connectors", "Headers, Male Pins"]}
    assert namesFor(answers, "Pogo Pin Spring Probe Connector") == [POGO, "Contacts"]


def test_names_rank_by_parts_and_drop_the_leafs_own():
    film = ["Passives", "Capacitors", "Film Capacitors"]
    safety = ["Passives", "Capacitors", "Safety Capacitors"]
    answers = {"C1": film, "C2": film, "C3": safety, "C4": safety, "C5": safety}
    assert namesFor(answers, "Film Capacitors") == ["Safety Capacitors", "Capacitors"]
    assert namesFor(answers, "Other") == ["Safety Capacitors", "Film Capacitors", "Capacitors"]


def test_unlisted_parts_count_for_nothing():
    assert namesFor({"C1": POGO_PATH, "C2": []}, "Pogo Pin Spring Probe Connector") == [POGO, "Contacts"]
    assert namesFor({"C1": [], "C2": []}, "Anything") == []
    assert namesFor({}, "Anything") == []


def test_index_entries_carry_names_only_where_known():
    reg = Registry()
    pogo = reg.catId("Connectors", "Pogo Pin Spring Probe Connector")
    mlcc = reg.catId("Capacitors", "MLCC")
    answers = {key("Connectors", "Pogo Pin Spring Probe Connector"): {"C1": POGO_PATH, "C2": POGO_PATH}}
    assert categoryEntries(reg, {pogo: 3, mlcc: 9}, answers) == [
        {"id": pogo, "category": "Connectors", "subcategory": "Pogo Pin Spring Probe Connector", "count": 3,
         "lcsc": [POGO, "Contacts"]},
        {"id": mlcc, "category": "Capacitors", "subcategory": "MLCC", "count": 9},
    ]
