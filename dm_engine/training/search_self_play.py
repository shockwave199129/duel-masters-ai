"""
training/search_self_play.py - games of the search bot against itself, recorded
as training data.

Only real choices are recorded. Each row is an ordinary self-play row plus:
  search_visits  how often the search visited each legal move
  search_value   the search's estimate for the player choosing

Every finished game is written to its own file, so a stopped run keeps what it
has done and a new run with the same settings carries on from there.
"""

from __future__ import annotations

import json
import logging
import multiprocessing as mp
import os
import random
import time
from dataclasses import asdict, dataclass
from pathlib import Path

from engine.action_executor import execute_action
from engine.action_generator import get_legal_actions
from engine.game_runner import validate_invariants
from training.match_runner import BotFactory, MatchConfig, load_match_resources
from training.self_play import _finalize_records, _load_self_play_state, _record_decision

CONFIG_FILE = "run_config.json"


@dataclass(frozen=True)
class SearchSelfPlayConfig:
    model_path: str
    seed_start: int = 1_000_000     # away from the deals used to compare bots
    device: str = "cpu"
    trees: int = 8
    simulations: int = 512          # per decision, shared by the trees
    c_puct: float = 0.75
    prior_temperature: float | None = None
    # For this many real choices at the start of a game, a move is drawn in
    # proportion to its visits, so games differ; after that the most visited is played
    explore_decisions: int = 20
    max_steps: int = 1000


def bot_factory(config: SearchSelfPlayConfig, rule_service=None) -> BotFactory:
    spec = f"mcts:{config.model_path}"
    return BotFactory(
        MatchConfig(spec, spec, device=config.device, trees=config.trees,
                    simulations=config.simulations, c_puct=config.c_puct,
                    prior_temperature=config.prior_temperature),
        rule_service)


def game_file(out_dir: str | Path, seed: int) -> Path:
    return Path(out_dir) / f"game_{seed:08d}.jsonl"


def play_search_game(
    pool, factory: BotFactory, config: SearchSelfPlayConfig, seed: int, *, db=None,
) -> tuple[list[dict], dict]:
    """One game, the search bot on both sides. Returns its rows and a summary."""
    rng = random.Random(seed)
    game_id = f"search-{seed:08d}"
    state, deck_slots, deck_ids, deck_names, first_player = _load_self_play_state(
        deck_json=None, db=db, first_player=None, seed=seed, game_id=game_id,
        seat_flip=False, rng=rng, use_database_decks=True, deck_source=None,
        allow_mirror_matches=False, deck_pool=pool)
    spec = factory.config.contender
    bots = [factory.build(spec, seed * 2), factory.build(spec, seed * 2 + 1)]
    chooser = random.Random(seed ^ 0x5EED)
    rows: list[dict] = []
    started = time.perf_counter()
    steps = 0
    while steps < config.max_steps and not state.is_terminal():
        actions = get_legal_actions(state, db)
        if not actions:
            raise RuntimeError("No legal actions available")
        if len(actions) == 1:
            action = actions[0]
        else:
            bot = bots[actions[0].player]
            action = bot.choose_from_actions(state, actions, db=db)
            search = bot.last_search
            index = search.best_index
            if len(rows) < config.explore_decisions:
                index = chooser.choices(range(len(actions)), weights=search.visits)[0]
                action = actions[index]
            row = _record_decision(
                game_id=game_id, seed=seed, step=steps, state=state, action=action,
                legal_actions=actions, chosen_index=index, deck_slots=deck_slots,
                deck_ids=deck_ids, deck_names=deck_names, first_player=first_player,
                db=db, encoder_version=3, rule_service=factory.rule_service)
            row["search_visits"] = list(search.visits)
            row["search_value"] = round(search.root_value, 5)
            row["policy_model_path"] = config.model_path
            # Large text fields that no trainer reads
            for unused in ("chosen_features", "legal_actions"):
                row.pop(unused, None)
            rows.append(row)
        state = execute_action(state, action, db=db, validate=False)
        validate_invariants(state)
        steps += 1
    _finalize_records(rows, state)
    return rows, {
        "seed": seed, "steps": steps, "decisions": len(rows),
        "winner": state.winner(), "finished": state.is_terminal(),
        "seconds": time.perf_counter() - started,
    }


def write_game(out_dir: str | Path, seed: int, rows: list[dict]) -> None:
    """Written under another name first, so a game file is always complete."""
    target = game_file(out_dir, seed)
    partial = target.with_suffix(".partial")
    with partial.open("w", encoding="utf-8") as handle:
        for row in rows:
            handle.write(json.dumps(row, separators=(",", ":")) + "\n")
    os.replace(partial, target)


def prepare_run(out_dir: str | Path, config: SearchSelfPlayConfig) -> None:
    """Refuse to mix games made with different settings in one folder."""
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    path = out_dir / CONFIG_FILE
    settings = asdict(config)
    settings.pop("device")  # the same games either way
    settings.pop("seed_start")  # more games may be added with other seeds
    if path.exists():
        before = json.loads(path.read_text(encoding="utf-8"))
        different = sorted(k for k in set(before) | set(settings)
                           if before.get(k) != settings.get(k))
        if different:
            raise ValueError(
                f"{out_dir} holds games made with other settings ({', '.join(different)}). "
                "Use a new folder.")
    else:
        path.write_text(json.dumps(settings, indent=2), encoding="utf-8")


def missing_seeds(out_dir: str | Path, config: SearchSelfPlayConfig, games: int) -> list[int]:
    return [seed for seed in range(config.seed_start, config.seed_start + games)
            if not game_file(out_dir, seed).exists()]


def merge_games(out_dir: str | Path, output: str | Path) -> tuple[int, int]:
    """Join the game files into one training file. Returns (games, decisions)."""
    files = sorted(Path(out_dir).glob("game_*.jsonl"))
    if not files:
        raise ValueError(f"No finished games in {out_dir}")
    output = Path(output)
    output.parent.mkdir(parents=True, exist_ok=True)
    decisions = 0
    with output.open("w", encoding="utf-8") as merged:
        for path in files:
            with path.open("r", encoding="utf-8") as handle:
                for line in handle:
                    merged.write(line)
                    decisions += 1
    return len(files), decisions


_worker: dict = {}


def _init_worker(dsn: str, config: SearchSelfPlayConfig, out_dir: str) -> None:
    # Kept and raised by the first game: a pool restarts a worker whose setup raises
    try:
        import torch

        torch.set_num_threads(1)
        logging.disable(logging.WARNING)
        db, rules, pool = load_match_resources(dsn)
        _worker.update(db=db, pool=pool, config=config, out_dir=out_dir,
                       factory=bot_factory(config, rules))
    except Exception as exc:  # noqa: BLE001
        _worker.update(failure=f"{type(exc).__name__}: {exc}")


def _worker_game(seed: int) -> dict:
    if "failure" in _worker:
        raise RuntimeError(f"A worker could not start: {_worker['failure']}")
    try:
        rows, info = play_search_game(
            _worker["pool"], _worker["factory"], _worker["config"], seed, db=_worker["db"])
        write_game(_worker["out_dir"], seed, rows)
        return info
    except Exception as exc:  # noqa: BLE001 - one bad game must not lose the run
        return {"seed": seed, "error": f"{type(exc).__name__}: {exc}"}


def run_search_self_play(
    dsn: str, config: SearchSelfPlayConfig, *, games: int, out_dir: str | Path,
    workers: int = 1, on_game=None,
) -> list[dict]:
    """
    Make sure ``out_dir`` holds the games for ``games`` seeds from
    ``config.seed_start``. Returns the summaries of the games played now.
    """
    if games < 1 or workers < 1:
        raise ValueError("games and workers must be at least 1")
    if not Path(config.model_path).is_file():
        raise FileNotFoundError(f"No model file at {config.model_path}")
    prepare_run(out_dir, config)
    seeds = missing_seeds(out_dir, config, games)
    results: list[dict] = []
    if not seeds:
        return results
    context = mp.get_context("spawn")
    with context.Pool(min(workers, len(seeds)), initializer=_init_worker,
                      initargs=(dsn, config, str(out_dir))) as processes:
        for info in processes.imap_unordered(_worker_game, seeds, chunksize=1):
            results.append(info)
            if on_game is not None:
                on_game(info, results, len(seeds))
    return results
