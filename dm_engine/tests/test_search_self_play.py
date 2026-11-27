"""
tests/test_search_self_play.py - search self-play data, and training on it from
an earlier model.
"""

import json
import os
import sys
import tempfile
from dataclasses import dataclass, replace
from pathlib import Path

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import torch

from bot.action_encoder import ACTION_VECTOR_SIZE_V3
from bot.mcts_bot import PRIOR_TEMPERATURE, ModelEvaluator
from bot.neural_bot import NeuralBot
from bot.neural_model import ActionCriticNet, ActionScoreNet, load_model, save_model
from bot.state_encoder import OBSERVATION_VECTOR_SIZE_V3
from core.cards import CardDefinition, DeckDefinition
from core.enums import CardSubtype, CardType, Civilization
from training.compact_data import policy_row
from training.search_self_play import (
    SearchSelfPlayConfig, bot_factory, game_file, merge_games, missing_seeds,
    play_search_game, prepare_run, write_game,
)
from training.train_action_score import train_action_score_model
from training.train_actor_critic import train_actor_critic_model

results = []


def check(name, condition, detail=""):
    ok = bool(condition)
    results.append(ok)
    print(f"  {'PASS' if ok else 'FAIL'} {name}" + (f" - {detail}" if detail else ""))


def raises(error, fn):
    try:
        fn()
    except error:
        return True
    return False


def card(cid, civ):
    return CardDefinition(
        id=cid, slug=f"c{cid}", name=f"c{cid}", cost=1 + cid % 3, power=1000 * (1 + cid % 4),
        card_type=CardType.CREATURE, card_subtype=CardSubtype.NONE,
        civilizations=frozenset([civ]), races=frozenset(), keywords=frozenset(),
        effects=tuple(), evolution_source_races=frozenset(),
        evolution_source_types=frozenset(), is_multiface=False,
    )


@dataclass
class Spec:
    main_deck: DeckDefinition
    hyperspatial: tuple = ()
    ultra_gr: tuple = ()
    start_battle_zone: tuple = ()


class Pool:
    def __init__(self):
        self.ids, self.decks = [], {}
        for number, civ in enumerate((Civilization.FIRE, Civilization.WATER)):
            cards = [card(100 * number + i, civ) for i in range(10)]
            self.ids.append(number)
            self.decks[number] = Spec(DeckDefinition(
                name=f"deck{number}", owner="test",
                card_counts={c.id: 4 for c in cards},
                card_definitions={c.id: c for c in cards}))


folder = Path(tempfile.mkdtemp())
torch.manual_seed(0)
base_path = folder / "base_critic.pt"
save_model(ActionCriticNet(hidden_size=32, num_blocks=1, dropout=0.0), base_path)

print("DM ENGINE - SEARCH SELF-PLAY TESTS")

config = SearchSelfPlayConfig(model_path=str(base_path), trees=2, simulations=8,
                              explore_decisions=6, seed_start=50)
factory = bot_factory(config)
pool = Pool()
rows, info = play_search_game(pool, factory, config, 50)
check("A search game is played to the end", info["finished"] and info["winner"] in (0, 1),
      str(info))
check("Only real choices are recorded",
      rows and all(r["legal_action_count"] > 1 for r in rows) and len(rows) < info["steps"])
check("Every row has one visit count per legal move",
      all(len(r["search_visits"]) == r["legal_action_count"] for r in rows))
check("The visits add up to the simulations",
      all(sum(r["search_visits"]) == 8 for r in rows))
check("A recorded move was visited by the search",
      all(r["search_visits"][r["chosen_index"]] > 0 for r in rows))
check("After the exploring moves, the most visited move is played",
      all(r["search_visits"][r["chosen_index"]] == max(r["search_visits"]) for r in rows[6:]))
check("The value target says whether that player won",
      all(r["value_target"] == (1.0 if r["player"] == info["winner"] else -1.0) for r in rows))
check("Both players' choices are recorded", {r["player"] for r in rows} == {0, 1})
again, _ = play_search_game(pool, bot_factory(config), config, 50)
check("The same seed deals the same game",
      again[0]["state_features"] == rows[0]["state_features"]
      and again[0]["deck_ids"] == rows[0]["deck_ids"])

# Saving as it goes, and carrying on after a stop
games_dir = folder / "games"
prepare_run(games_dir, config)
write_game(games_dir, 50, rows)
check("A finished game is skipped next time",
      missing_seeds(games_dir, config, 3) == [51, 52])
(games_dir / "game_00000051.partial").write_text("half a ga", encoding="utf-8")
check("A half-written game is played again", missing_seeds(games_dir, config, 3) == [51, 52])
prepare_run(games_dir, replace(config, seed_start=900, device="cuda"))
check("Other seeds or device can add to the same folder", True)
check("Games from other settings are not mixed in",
      raises(ValueError, lambda: prepare_run(games_dir, replace(config, simulations=16))))
write_game(games_dir, 51, rows[:5])
merged = folder / "train.jsonl"
check("Games are joined into one training file",
      merge_games(games_dir, merged) == (2, len(rows) + 5)
      and len(merged.read_text(encoding="utf-8").splitlines()) == len(rows) + 5)
check("The saved rows are read back unchanged",
      json.loads(game_file(games_dir, 50).read_text(encoding="utf-8").splitlines()[0])
      ["search_visits"] == rows[0]["search_visits"])

# Targets
check("Visit counts become shares",
      policy_row({"search_visits": [6, 2, 0]}, 3, 0, "search_visits") == [0.75, 0.25, 0.0])
check("Data without visit counts is refused",
      raises(ValueError, lambda: policy_row({"policy_target": [1.0, 0.0]}, 2, 0,
                                            "search_visits")))
check("Ordinary training still uses the stored target",
      policy_row({"search_visits": [1, 3], "policy_target": [1.0, 0.0]}, 2, 0) == [1.0, 0.0])


def same_weights(first, second):
    a, b = first.state_dict(), second.state_dict()
    return all(torch.equal(a[key], b[key]) for key in a)


def rescaled_only(first, second):
    """
    Same weights, except that the last move-score layer is multiplied by one
    positive number. Returns that number, or None.
    """
    a, b = first.state_dict(), second.state_dict()
    final = [k for k in a if k.startswith(f"head.{len(first.head) - 1}.")]
    if any(not torch.equal(a[k], b[k]) for k in a if k not in final):
        return None
    ratios = torch.cat([(a[k] / b[k]).view(-1)[(b[k] != 0).view(-1)] for k in final])
    scale = float(ratios.median())
    return scale if scale > 0 and torch.allclose(ratios, ratios.median(), rtol=1e-4) else None


# Actor-critic: from the earlier model, on visit shares, with held-out games
common = dict(input_path=merged, batch_size=16, device="cpu", balance_players=False)
for on_gpu_path in (False, True):
    name = "compact data" if on_gpu_path else "ordinary data"
    unchanged = train_actor_critic_model(
        output_path=folder / "same.pt", epochs=1, lr=0.0, policy_loss_mode="visits",
        init_checkpoint=base_path, data_on_gpu=on_gpu_path, **common)
    start = load_model(folder / "same.pt")
    check(f"Training starts from the given model, scores rescaled once ({name})",
          rescaled_only(start, load_model(base_path)) is not None)
    train_actor_critic_model(
        output_path=folder / "again.pt", epochs=1, lr=0.0, policy_loss_mode="visits",
        init_checkpoint=folder / "same.pt", data_on_gpu=on_gpu_path, **common)
    check(f"A visit-trained model is not rescaled again ({name})",
          same_weights(load_model(folder / "again.pt"), start))

probe = torch.rand(7, load_model(base_path).input_size)
with torch.no_grad():
    check("Rescaling keeps the order of the moves",
          torch.equal(load_model(base_path)(probe).view(-1).argsort(),
                      load_model(folder / "same.pt")(probe).view(-1).argsort()))

trained = train_actor_critic_model(
    output_path=folder / "gen2_critic.pt", epochs=8, lr=3e-3, policy_loss_mode="visits",
    value_target_field="value_target", init_checkpoint=base_path, val_input=merged, **common)
check("Held-out games are scored before training and after each epoch",
      len(trained.checks) == 9 and "value_sign" in trained.checks[0])
check("Training on visit shares brings the moves closer to the search's",
      trained.checks[-1]["policy_loss"] < trained.checks[0]["policy_loss"],
      f"{trained.checks[0]['policy_loss']:.3f} -> {trained.checks[-1]['policy_loss']:.3f}")
check("The critic learns too",
      trained.checks[-1]["value_mse"] < trained.checks[0]["value_mse"])
gen2 = load_model(folder / "gen2_critic.pt")
check("A model trained on visits records prior temperature 1",
      gen2.prior_temperature == 1.0)
check("Search uses the model's own prior temperature",
      ModelEvaluator(NeuralBot(model=gen2)).prior_temperature == 1.0)
check("A model without one gets the default",
      ModelEvaluator(NeuralBot(model=load_model(base_path))).prior_temperature
      == PRIOR_TEMPERATURE)
check("A given temperature still wins",
      ModelEvaluator(NeuralBot(model=gen2), 0.5).prior_temperature == 0.5)
train_actor_critic_model(
    output_path=folder / "ranked.pt", epochs=1, policy_loss_mode="pairwise",
    init_checkpoint=folder / "gen2_critic.pt", **common)
check("Training another way clears that temperature",
      getattr(load_model(folder / "ranked.pt"), "prior_temperature", None) is None)

# Action-score line
score_base = folder / "base_score.pt"
save_model(ActionScoreNet(hidden_size=32, num_blocks=1, dropout=0.0), score_base)
score_common = dict(input_path=merged, batch_size=16, device="cpu", balance_players=False,
                    loss_mode="visits")
for on_gpu_path in (False, True):
    train_action_score_model(output_path=folder / "same_score.pt", epochs=1, lr=0.0,
                             init_checkpoint=score_base, data_on_gpu=on_gpu_path,
                             **score_common)
    check(f"Action-score starts from the given model ({'compact' if on_gpu_path else 'ordinary'})",
          rescaled_only(load_model(folder / "same_score.pt"), load_model(score_base))
          is not None)
score = train_action_score_model(
    output_path=folder / "gen2_score.pt", epochs=8, lr=3e-3, init_checkpoint=score_base,
    val_input=merged, **score_common)
check("Action-score learns the search's choices",
      score.checks[-1]["policy_loss"] < score.checks[0]["policy_loss"]
      and "value_mse" not in score.checks[0])
check("Its temperature is saved too",
      load_model(folder / "gen2_score.pt").prior_temperature == 1.0)
check("An actor-critic file cannot start an action-score model",
      raises(ValueError, lambda: train_action_score_model(
          output_path=folder / "no.pt", epochs=1, init_checkpoint=base_path, **score_common)))
check("Held-out scoring needs the visits mode",
      raises(ValueError, lambda: train_actor_critic_model(
          output_path=folder / "no.pt", epochs=1, val_input=merged, **common)))
assert OBSERVATION_VECTOR_SIZE_V3 + ACTION_VECTOR_SIZE_V3 == gen2.input_size

passed = sum(results)
print(f"RESULTS: {passed}/{len(results)} passed, {len(results) - passed} failed")
sys.exit(0 if passed == len(results) else 1)
