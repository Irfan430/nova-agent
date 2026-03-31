"""
NOVA Cost Tracker
Token + USD tracking per session
"""
from dataclasses import dataclass, field
from datetime import datetime
from typing import List, Dict
import json
from loguru import logger


RATES = {  # per 1M tokens, USD
    "deepseek/deepseek-r1":               {"in": 0.55,   "out": 2.19},
    # Legacy vision/coder models
    "qwen/qwen2.5-vl-7b-instruct":        {"in": 0.10,   "out": 0.10},
    "qwen/qwen2.5-coder-32b-instruct":    {"in": 0.07,   "out": 0.16},
    "google/gemini-flash-1.5":            {"in": 0.075,  "out": 0.30},
    "google/gemini-flash-2.0":            {"in": 0.10,   "out": 0.40},
    # Current models (config.yaml)
    "qwen/qwen3-vl-8b-instruct":          {"in": 0.10,   "out": 0.10},
    "qwen/qwen3-coder":                   {"in": 0.07,   "out": 0.16},
    "google/gemini-2.5-flash":            {"in": 0.15,   "out": 0.60},
    # Cheap OpenRouter models (active config)
    "google/gemini-2.0-flash-lite":       {"in": 0.075,  "out": 0.30},
    "google/gemini-2.0-flash":            {"in": 0.10,   "out": 0.40},
    "qwen/qwen2.5-coder-7b-instruct":     {"in": 0.06,   "out": 0.06},
}


@dataclass
class APICall:
    model: str
    input_tokens: int
    output_tokens: int
    cost_usd: float
    action_type: str
    timestamp: str = field(default_factory=lambda: datetime.now().isoformat())


class CostTracker:

    def __init__(self, limit_usd: float = 0.50):
        self.limit_usd = limit_usd
        self.calls: List[APICall] = []
        self.session_start = datetime.now().isoformat()

    def log(self, model: str, input_tokens: int, output_tokens: int, action_type: str = "general"):
        rate = RATES.get(model, {"in": 0.003, "out": 0.015})
        cost = (input_tokens * rate["in"] + output_tokens * rate["out"]) / 1_000_000

        call = APICall(
            model=model,
            input_tokens=input_tokens,
            output_tokens=output_tokens,
            cost_usd=cost,
            action_type=action_type
        )
        self.calls.append(call)
        logger.debug(f"API call: {model.split('/')[-1]} in={input_tokens} out={output_tokens} cost=${cost:.5f}")

        if self.total_cost > self.limit_usd:
            logger.warning(f"Cost limit reached: ${self.total_cost:.4f} > ${self.limit_usd}")
            print(f"⚠️  Cost limit reached: ${self.total_cost:.4f} > ${self.limit_usd}")

        return call

    @property
    def total_cost(self) -> float:
        return sum(c.cost_usd for c in self.calls)

    @property
    def total_tokens(self) -> int:
        return sum(c.input_tokens + c.output_tokens for c in self.calls)

    @property
    def total_calls(self) -> int:
        return len(self.calls)

    def live_status(self) -> str:
        return (f"💰 ${self.total_cost:.4f}  "
                f"🔢 {self.total_tokens:,} tokens  "
                f"⚡ {self.total_calls} calls")

    def report(self) -> dict:
        by_model = {}
        for call in self.calls:
            if call.model not in by_model:
                by_model[call.model] = {"calls": 0, "cost": 0.0, "tokens": 0}
            by_model[call.model]["calls"] += 1
            by_model[call.model]["cost"] += call.cost_usd
            by_model[call.model]["tokens"] += call.input_tokens + call.output_tokens

        most_expensive = max(self.calls, key=lambda x: x.cost_usd) if self.calls else None

        return {
            "session_start": self.session_start,
            "total_cost_usd": round(self.total_cost, 6),
            "total_tokens": self.total_tokens,
            "total_calls": self.total_calls,
            "avg_cost_per_call": round(self.total_cost / max(self.total_calls, 1), 6),
            "cost_by_model": by_model,
            "most_expensive_action": most_expensive.action_type if most_expensive else None,
        }

    def print_report(self):
        try:
            from rich.console import Console
            from rich.table import Table

            console = Console()
            report = self.report()

            console.print("\n[bold green]━━━ NOVA Cost Report ━━━[/bold green]")
            console.print(f"Total Cost : [yellow]${report['total_cost_usd']:.4f}[/yellow]")
            console.print(f"Tokens     : [cyan]{report['total_tokens']:,}[/cyan]")
            console.print(f"API Calls  : [blue]{report['total_calls']}[/blue]")

            table = Table(title="By Model")
            table.add_column("Model")
            table.add_column("Calls")
            table.add_column("Cost (USD)")
            table.add_column("Tokens")

            for model, data in report["cost_by_model"].items():
                table.add_row(
                    model.split("/")[-1],
                    str(data["calls"]),
                    f"${data['cost']:.4f}",
                    f"{data['tokens']:,}"
                )
            console.print(table)
        except ImportError:
            # Fallback without rich
            r = self.report()
            print(f"\n=== NOVA Cost Report ===")
            print(f"Total Cost: ${r['total_cost_usd']:.4f}")
            print(f"Tokens:     {r['total_tokens']:,}")
            print(f"API Calls:  {r['total_calls']}")
