import json

from coach import evals
from coach.explain import ExplainedMoment

MOMENT = {
    "ply": 15, "kind": "mistake", "move_label": "8.", "played": "Be3", "best": "a4",
    "best_line": ["a4", "b6"], "refutation": ["d5", "Bb3"], "win_prob_before": 0.5, "win_prob_after": 0.14,
    "drop": 0.36, "severity": "blunder", "phase": "opening", "tags": [], "clock_left_s": 52.7,
    "fen_before": "rnbq1rk1/1p2bppp/p2ppn2/2p5/2B1P3/2NP1N1P/PPP2PP1/R1BQ1RK1 w - - 1 8", "opponent_gain": 0.0,
}


def test_verifier_errors_are_sorted_into_kinds():
    assert evals.classify("illegal move 'Qx9' in line Qx9 (before_move)") == "illegal_move"
    assert evals.classify("line a4 b5 (before_move) is not an engine line") == "invented_line"
    assert evals.classify("mentions 'Bb3' out of order: in the engine line it only comes after d5.") == "out_of_order"
    assert evals.classify("mentions 'Nf7', which is not in any engine line") == "invented_move"
    assert evals.classify("false claim 'the knight is pinned': not pinned") == "false_claim"
    assert evals.classify("the text mentions e5 but no claim covers it; add a claim") == "unclaimed_square"
    assert evals.classify("question gives away the best move 'a4'") == "leaked_answer"
    assert evals.classify("model refused") == "no_output"
    assert evals.classify("something new") == "other"


def test_the_dataset_keeps_each_moment_once_and_nothing_personal(tmp_path):
    review = {"white": "someone", "black": "someone else", "game_url": "https://chess.com/game/1",
              "player_color": "white", "player_rating": 1421, "time_control": "60+1", "moments": [MOMENT]}
    (tmp_path / "1.json").write_text(json.dumps(review), encoding="utf-8")
    (tmp_path / "1.en.json").write_text(json.dumps(review), encoding="utf-8")  # the same game, another language
    (tmp_path / "latest.err").write_text("not json", encoding="utf-8")
    out = tmp_path / "moments.jsonl"
    assert evals.build_dataset(tmp_path, out) == 1
    [item] = evals.load_dataset(out)
    assert item["id"] == "m001" and item["player_rating"] == 1421
    assert "someone" not in out.read_text(encoding="utf-8") and "chess.com" not in out.read_text(encoding="utf-8")
    assert evals.to_moment(item).played == "Be3"


def test_a_run_counts_first_try_passes_retries_and_kinds_of_error():
    items = [{"id": f"m{i}", "player_color": "white", "player_rating": 1400, "time_control": "60+1",
              "moment": {**MOMENT, "phase": phase}} for i, phase in enumerate(["opening", "opening", "endgame"])]
    outcomes = iter([
        ExplainedMoment(ply=15, explanation={}, verified=True, attempts=1, input_tokens=1000, output_tokens=200),
        ExplainedMoment(ply=15, explanation={}, verified=True, attempts=2, input_tokens=2000, output_tokens=400,
                        first_try_errors=["mentions 'Nf7', which is not in any engine line",
                                          "mentions 'Ng5', which is not in any engine line"]),
        ExplainedMoment(ply=15, explanation={}, verified=False, attempts=2, input_tokens=2000, output_tokens=400,
                        first_try_errors=["false claim 'x': no"], errors=["false claim 'x': no"]),
    ])
    calls = []

    def fake_explain(moment, **kw):
        calls.append(kw)
        return next(outcomes)

    results = evals.run(items, fake_explain, model="claude-haiku-5-5", workers=1)
    assert calls[0]["language"] == "English" and calls[0]["model"] == "claude-haiku-5-5"
    s = evals.summarize(results, "claude-haiku-5-5")
    assert s["n"] == 3 and s["first_try_pass"] == 0.333 and s["hallucination_rate"] == 0.667
    assert s["final_pass"] == 0.667 and s["mean_attempts"] == 1.67
    assert s["first_try_errors"] == {"invented_move": 1, "false_claim": 1}  # one count per explanation
    assert s["by_phase"]["opening"] == {"n": 2, "first_try_pass": 0.5, "final_pass": 1.0}
    assert s["cost_usd"] == round((5000 * 0.10 + 1000 * 0.50) / 1e6, 4)
    md = evals.report_md(s)
    assert "First-try pass" in md and "invented_move" in md


def test_run_without_yes_makes_no_api_call(tmp_path, monkeypatch, capsys):
    data = tmp_path / "moments.jsonl"
    data.write_text(json.dumps({"id": "m001", "player_color": "white", "moment": MOMENT}) + "\n", encoding="utf-8")
    monkeypatch.setattr(evals, "DATASET", data)
    evals.main(["run", "--limit", "5", "--model", "claude-haiku-5-5"])
    assert "would explain 1 moments with claude-haiku-5-5" in capsys.readouterr().out


def test_analysed_games_join_the_saved_reviews_without_repeats(tmp_path):
    review = {"player_color": "white", "player_rating": 1421, "time_control": "60+1", "moments": [MOMENT]}
    (tmp_path / "1.json").write_text(json.dumps(review), encoding="utf-8")
    endgame = {**MOMENT, "played": "Kf1", "phase": "endgame", "severity": "inaccuracy"}
    analysed = [{"player_color": "black", "player_rating": 1400, "time_control": "180", "moments": [MOMENT, endgame]}]
    out = tmp_path / "moments.jsonl"
    assert evals.build_dataset(tmp_path, out, games=analysed) == 2
    rows = evals.load_dataset(out)
    assert [r["moment"]["severity"] for r in rows] == ["blunder", "inaccuracy"]
    assert rows[1]["player_color"] == "black"


def test_a_small_run_takes_every_kind_of_moment_first():
    def item(i, severity, phase):
        return {"id": f"m{i}", "moment": {"severity": severity, "phase": phase}}
    items = [item(1, "blunder", "middlegame"), item(2, "blunder", "middlegame"), item(3, "blunder", "middlegame"),
             item(4, "inaccuracy", "endgame"), item(5, "mistake", "opening")]
    assert [i["id"] for i in evals.select(items, 3)] == ["m1", "m4", "m5"]
    assert [i["id"] for i in evals.select(items, 10)] == ["m1", "m4", "m5", "m2", "m3"]
