"""
Make training data from the search bot playing itself.

Each finished game is saved at once. If the run stops, run the same command
again: finished games are skipped.

Example (from the project folder):
  python dm_engine/scripts/run_search_self_play.py \
      --model-path dm_engine/models/gen1_v3_action_critic.pt \
      --games 500 --workers 8 --device cuda \
      --games-dir data/self_play/gen1_search --output data/self_play/gen1_search.jsonl

For games kept aside to check training, use another --games-dir and --seed-start.
"""

from __future__ import annotations

import argparse
import os
import sys
import time
from pathlib import Path

DM_ENGINE_ROOT = Path(__file__).resolve().parents[1]
PROJECT_ROOT = DM_ENGINE_ROOT.parent
if str(DM_ENGINE_ROOT) not in sys.path:
    sys.path.insert(0, str(DM_ENGINE_ROOT))

import thread_limits  # noqa: F401  # must come before torch is imported
from training.device import play_device
from training.search_self_play import (
    SearchSelfPlayConfig, merge_games, missing_seeds, run_search_self_play,
)


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Search bot self-play for training data")
    parser.add_argument("--model-path", required=True, help="An actor-critic model file")
    parser.add_argument("--games-dir", type=Path, required=True,
                        help="One file per finished game goes here")
    parser.add_argument("--output", type=Path, default=None,
                        help="Join all finished games into this training file")
    parser.add_argument("--dsn", default=os.getenv("DATABASE_URL"))
    parser.add_argument("--games", type=int, default=500)
    parser.add_argument("--seed-start", type=int, default=1_000_000)
    parser.add_argument("--workers", type=int, default=1)
    parser.add_argument("--device", choices=["cpu", "cuda", "auto"], default="cpu")
    parser.add_argument("--trees", type=int, default=8)
    parser.add_argument("--simulations", type=int, default=512,
                        help="Per decision, shared by the trees")
    parser.add_argument("--c-puct", type=float, default=0.75)
    parser.add_argument("--prior-temp", type=float, default=None,
                        help="Default: what the model file says, or 0.05")
    parser.add_argument("--explore-decisions", type=int, default=20,
                        help="Early real choices drawn in proportion to visits")
    parser.add_argument("--max-steps", type=int, default=1000)
    return parser


def main() -> None:
    parser = _build_parser()
    args = parser.parse_args()
    if not args.dsn:
        # The same settings file the other self-play script reads
        from run_self_play import _load_env_file

        _load_env_file(PROJECT_ROOT / "crawler" / ".env")
        args.dsn = os.getenv("DATABASE_URL")
    if not args.dsn:
        parser.error("--dsn is required unless DATABASE_URL is set in crawler/.env")
    config = SearchSelfPlayConfig(
        model_path=str(args.model_path), seed_start=args.seed_start,
        device=play_device(parser, args.device), trees=args.trees,
        simulations=args.simulations, c_puct=args.c_puct,
        prior_temperature=args.prior_temp, explore_decisions=args.explore_decisions,
        max_steps=args.max_steps)

    waiting = len(missing_seeds(args.games_dir, config, args.games))
    print(f"{args.games - waiting} of {args.games} games already done, {waiting} to play")
    started = time.perf_counter()

    def on_game(info: dict, done: list, total: int) -> None:
        left = (time.perf_counter() - started) / len(done) * (total - len(done)) / 60
        if "error" in info:
            line = f"seed {info['seed']}: ERROR {info['error']}"
        else:
            end = "no winner" if info["winner"] is None else f"player {info['winner']} won"
            line = (f"seed {info['seed']}: {end}, {info['decisions']} decisions "
                    f"in {info['seconds']:.0f}s")
        print(f"[{len(done):4d}/{total}] {line} | about {left:.0f} min left", flush=True)

    results = run_search_self_play(
        args.dsn, config, games=args.games, out_dir=args.games_dir,
        workers=args.workers, on_game=on_game)

    errors = [r for r in results if "error" in r]
    played = [r for r in results if "error" not in r]
    print(f"\nPlayed {len(played)} games, {sum(r['decisions'] for r in played)} decisions, "
          f"{len(errors)} errors, in {(time.perf_counter() - started) / 60:.1f} min")
    if args.output is not None:
        games, decisions = merge_games(args.games_dir, args.output)
        print(f"Training file: {args.output} ({games} games, {decisions} decisions)")
    if errors:
        print("Run the same command again to retry the games that failed")
        raise SystemExit(1)


if __name__ == "__main__":
    main()
