"""Actor-critic trainer for recorded self-play JSONL rows."""

from __future__ import annotations

import logging
import time
from dataclasses import dataclass
from pathlib import Path

import torch
import torch.nn as nn

from bot.neural_model import (
    ActionCriticNet,
    DEFAULT_DROPOUT,
    DEFAULT_HIDDEN_SIZE,
    DEFAULT_NUM_BLOCKS,
    load_actor_critic_init,
    save_model,
)
from training.device import autocast, get_device, optimizer_step, warmup
from training.train_action_score import (
    check_search_targets, decision_loader, log_check, score_legal_actions, start_for_visits,
)

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class ActorCriticSummary:
    rows: int
    epochs: int
    final_loss: float
    output_path: Path
    policy_loss: float
    value_loss: float
    entropy: float
    # Held-out results before training and after each epoch, if asked for
    checks: tuple = ()


def train_actor_critic_model(
    *,
    input_path: str | Path,
    output_path: str | Path,
    epochs: int = 10,
    batch_size: int = 64,
    lr: float = 1e-3,
    hidden_size: int = DEFAULT_HIDDEN_SIZE,
    num_blocks: int = DEFAULT_NUM_BLOCKS,
    dropout: float = DEFAULT_DROPOUT,
    seed: int = 1,
    policy_loss_mode: str = "pairwise",
    value_target_field: str = "blended_target",
    value_coef: float = 1.0,
    entropy_coef: float = 0.0,
    balance_players: bool = True,
    device: str = "auto",
    data_on_gpu: bool = False,
    warmup_steps: int = 0,
    init_checkpoint: str | Path | None = None,
    val_input: str | Path | None = None,
) -> ActorCriticSummary:
    if policy_loss_mode not in {"pairwise", "mse", "visits"}:
        raise ValueError("policy_loss_mode must be 'pairwise', 'mse' or 'visits'")
    if val_input is not None and policy_loss_mode != "visits":
        raise ValueError("val_input is used with the 'visits' policy loss mode")
    # "visits": learn the share of search visits each move got
    policy_source = "search_visits" if policy_loss_mode == "visits" else "policy_target"
    if value_target_field not in {"value_target", "heuristic_target", "blended_target"}:
        raise ValueError("Unsupported value_target_field")

    torch.manual_seed(seed)
    train_device = get_device(device)
    dataset, loader = decision_loader(
        input_path, batch_size=batch_size, device=train_device, data_on_gpu=data_on_gpu,
        balance_players=balance_players, seed=seed, policy_source=policy_source)
    if policy_loss_mode != "visits":
        any_won = (bool((dataset.value > 0).any()) if data_on_gpu
                   else any(float(item[5]) > 0 for item in dataset.items))
        if not any_won:
            logger.warning(
                "No decisions from a won game in %s; the policy has nothing to reinforce",
                input_path)
    input_size = dataset.state_size + dataset.action_size
    if init_checkpoint is None:
        model = ActionCriticNet(
            input_size=input_size,
            hidden_size=hidden_size,
            num_blocks=num_blocks,
            dropout=dropout,
        )
    else:
        model = load_actor_critic_init(init_checkpoint)
        if model.input_size != input_size:
            raise ValueError(
                f"{init_checkpoint} expects input size {model.input_size}, "
                f"but the data has {input_size}")
        logger.info("Starting from %s (hidden=%s, blocks=%s)",
                    init_checkpoint, model.hidden_size, model.num_blocks)
    # A model already trained on visit shares has its scores on that scale
    rescale = (policy_loss_mode == "visits" and init_checkpoint is not None
               and getattr(model, "prior_temperature", None) is None)
    # A model trained on visit shares gives scores that search can use as they are
    model.prior_temperature = 1.0 if policy_loss_mode == "visits" else None
    model.to(train_device)
    if rescale:
        start_for_visits(model, loader, train_device)
    if policy_loss_mode in {"pairwise", "visits"}:
        # A trainable temperature can satisfy ranking margins by rescaling scores
        model.temperature.requires_grad_(False)
    optimizer = torch.optim.AdamW(model.parameters(), lr=lr, weight_decay=1e-4)
    mse_loss_fn = nn.MSELoss()

    final_loss = policy_loss = value_loss = entropy = 0.0
    checks: list[dict[str, float]] = []
    check_loader = None
    if val_input is not None:
        _, check_loader = decision_loader(
            val_input, batch_size=batch_size, device=train_device, data_on_gpu=data_on_gpu,
            balance_players=False, seed=seed, policy_source=policy_source, shuffle=False)
        checks.append(check_search_targets(model, check_loader, train_device))
        log_check("before training", checks[-1])

    model.train()
    step = 0
    for epoch in range(epochs):
        started = time.perf_counter()
        running_loss = running_policy = running_value = running_entropy = 0.0
        batches = 0
        for batch in loader:
            batch = [tensor.to(train_device, non_blocking=True) for tensor in batch]
            batch_state, batch_actions, batch_policy, batch_blended, batch_heuristic, batch_value, action_mask = batch
            batch_targets = {
                "blended_target": batch_blended,
                "heuristic_target": batch_heuristic,
                "value_target": batch_value,
            }[value_target_field]
            scores = score_legal_actions(model.forward_policy, batch_state, batch_actions, action_mask, train_device)
            with autocast(train_device):
                values = model.forward_value(batch_state)
            log_probs = torch.log_softmax(scores, dim=-1)
            values = values.float().squeeze(-1)
            if policy_loss_mode == "pairwise":
                chosen = batch_policy.argmax(dim=-1, keepdim=True)
                chosen_scores = scores.gather(1, chosen)
                margin_loss = torch.relu(1.0 - (chosen_scores - scores))
                margin_loss = margin_loss.masked_fill(batch_policy.bool() | ~action_mask, 0.0)
                decision_loss = margin_loss.sum(dim=-1)
            else:
                decision_loss = -(batch_policy * log_probs.masked_fill(~action_mask, 0.0)).sum(dim=-1)
            if policy_loss_mode == "visits":
                # The search's choices are worth learning whoever went on to win
                policy_loss_value = decision_loss.mean()
            else:
                # Reinforce a move by how much the game went better than predicted.
                # Clipped at zero: a negative weight would make these losses unbounded.
                advantage_weight = (batch_value - values.detach()).clamp(min=0.0)
                policy_loss_value = (advantage_weight * decision_loss).mean()
            value_loss_value = mse_loss_fn(values, batch_targets)
            entropy_value = -(torch.softmax(scores, dim=-1) * log_probs).sum(dim=-1).mean()
            loss = policy_loss_value + value_coef * value_loss_value - entropy_coef * entropy_value

            warmup(optimizer, lr, step, warmup_steps)
            optimizer_step(model, optimizer, loss)
            step += 1

            running_loss += float(loss.item())
            running_policy += float(policy_loss_value.item())
            running_value += float(value_loss_value.item())
            running_entropy += float(entropy_value.item())
            batches += 1

        final_loss = running_loss / max(batches, 1)
        policy_loss = running_policy / max(batches, 1)
        value_loss = running_value / max(batches, 1)
        entropy = running_entropy / max(batches, 1)
        logger.info(
            "epoch=%s/%s loss=%.6f policy=%.6f value=%.6f entropy=%.6f device=%s batch_size=%s seconds=%.1f",
            epoch + 1,
            epochs,
            final_loss,
            policy_loss,
            value_loss,
            entropy,
            train_device.type,
            batch_size,
            time.perf_counter() - started,
        )
        if check_loader is not None:
            checks.append(check_search_targets(model, check_loader, train_device))
            log_check(f"after epoch {epoch + 1}", checks[-1])

    output = Path(output_path)
    output.parent.mkdir(parents=True, exist_ok=True)
    save_model(model, output)
    return ActorCriticSummary(
        rows=len(dataset),
        epochs=epochs,
        final_loss=final_loss,
        output_path=output,
        policy_loss=policy_loss,
        value_loss=value_loss,
        entropy=entropy,
        checks=tuple(checks),
    )
