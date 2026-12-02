import pytest
from fastapi.testclient import TestClient

from coach import i18n, server
from coach.flash import FlashBook
from coach.labels import LabelBook, agreement, page

from test_flash import analysis

KERNEL = ["c4", "d6", "g1", "g8"]  # the squares of analysis()'s kernel "r5k1/8/3pp3/8/2B5/8/8/6K1"


def test_items_show_the_algorithms_kernel_and_name_unlabelled_first(tmp_path):
    FlashBook(tmp_path, "roey").save_analysis("100000-15", analysis())
    FlashBook(tmp_path, "roey").save_analysis("100001-15", {"status": "weak"})
    book = LabelBook(tmp_path, "roey")
    [it] = book.items(i18n.EN)
    assert it["id"] == "100000-15" and set(KERNEL) <= set(it["kernel"]) and it["name"] == "A threat on the bishop"
    assert it["label"] is None and it["orientation"] == "black"  # white to move: black made the mistake


def test_agreement_compares_kernels_by_square_and_patterns_by_part():
    a = {"x": {"kernel": "r5k1/8/3pp3/8/2B5/8/8/6K1 b - - 0 8", "motif": "threat", "won": "bishop"}}
    same = {"x": {"usable": True, "kernel": ["a8", "c4", "d6", "e6", "g1", "g8"], "motif": "threat", "won": "bishop"}}
    s = agreement(a, same)
    assert s["kernel_exact"] == 1.0 and s["kernel_jaccard"] == 1.0 and s["pattern"] == 1.0 and s["usable"] == 1.0
    fewer = {"x": {"usable": True, "kernel": ["c4", "d6", "g1"], "motif": "pin", "won": "bishop"}}
    s = agreement(a, fewer)
    assert s["kernel_exact"] == 0.0 and s["kernel_jaccard"] == 0.5 and s["motif"] == 0.0 and s["won"] == 1.0 and s["pattern"] == 0.0
    s = agreement(a, {"x": {"usable": False}})
    assert s["labelled"] == 1 and s["usable"] == 0.0 and s["n"] == 0 and s["kernel_exact"] is None


def test_labels_are_checked_saved_and_served(tmp_path, monkeypatch):
    FlashBook(tmp_path, "roey").save_analysis("100000-15", analysis())
    book = LabelBook(tmp_path, "roey")
    with pytest.raises(ValueError):
        book.save("100000-15", {"usable": True, "kernel": [], "motif": "threat", "won": "bishop"})
    with pytest.raises(KeyError):
        book.save("999999-1", {"usable": False})
    monkeypatch.setattr(server, "REVIEWS_DIR", tmp_path)
    c = TestClient(server.app)
    r = c.post("/api/labels/roey/100000-15", json={"kernel": KERNEL, "motif": "threat", "won": "bishop"})
    assert r.status_code == 200 and r.json()["labelled"] == 1
    assert c.post("/api/labels/roey/100000-15", json={"kernel": KERNEL, "motif": "nonsense", "won": "bishop"}).status_code == 400
    d = c.get("/api/labels/roey").json()
    assert d["items"][0]["label"]["kernel"] == sorted(KERNEL) and d["stats"]["n"] == 1
    assert "Kernel labelling" in c.get("/label/roey?lang=en").text and "תיוג ליבות" in page("roey", i18n.HE)
