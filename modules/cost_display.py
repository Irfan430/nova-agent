"""
NOVA Cost Dashboard
Live cost display — terminal + UI sidebar
"""
from tracking.cost import CostTracker
from loguru import logger


class CostDashboard:
    """Session cost display — terminal and overlay"""

    def __init__(self, tracker: CostTracker):
        self.tracker = tracker

    def get_summary(self) -> dict:
        """Current session cost summary"""
        report = self.tracker.report()
        return {
            "total_cost_usd": report["total_cost_usd"],
            "total_tokens": report["total_tokens"],
            "total_calls": report["total_calls"],
            "avg_cost_per_call": report["avg_cost_per_call"],
            "limit_usd": self.tracker.limit_usd,
            "remaining_usd": round(self.tracker.limit_usd - report["total_cost_usd"], 6),
            "at_limit": report["total_cost_usd"] >= self.tracker.limit_usd,
            "cost_by_model": report["cost_by_model"],
            "input_tokens": sum(c.input_tokens for c in self.tracker.calls),
            "output_tokens": sum(c.output_tokens for c in self.tracker.calls),
        }

    def format_terminal(self) -> str:
        """Terminal-friendly cost display"""
        s = self.get_summary()
        lines = [
            "┌─── NOVA Cost Dashboard ───┐",
            f"│ 💰 Total:    ${s['total_cost_usd']:.4f}       │",
            f"│ 🎯 Limit:    ${s['limit_usd']:.2f}         │",
            f"│ 📊 Remaining: ${s['remaining_usd']:.4f}     │",
            f"│ 🔢 Tokens:   {s['total_tokens']:>8,}      │",
            f"│   ↳ Input:   {s['input_tokens']:>8,}      │",
            f"│   ↳ Output:  {s['output_tokens']:>8,}      │",
            f"│ ⚡ API Calls: {s['total_calls']:>6}        │",
        ]
        if s["at_limit"]:
            lines.append("│ ⚠️  COST LIMIT REACHED!     │")
        lines.append("└────────────────────────────┘")

        # Per-model breakdown
        if s["cost_by_model"]:
            lines.append("  Model Breakdown:")
            for model, data in s["cost_by_model"].items():
                short_name = model.split("/")[-1][:20]
                lines.append(f"    {short_name}: ${data['cost']:.4f} ({data['calls']} calls)")

        return "\n".join(lines)

    def print_dashboard(self):
        """Print cost dashboard to terminal"""
        print(self.format_terminal())

    def check_and_warn(self) -> bool:
        """Check if approaching limit. Returns True if at/over limit."""
        s = self.get_summary()
        if s["at_limit"]:
            print(f"\n⚠️  সতর্কতা: Cost limit (${s['limit_usd']:.2f}) পৌঁছে গেছে! "
                  f"Current: ${s['total_cost_usd']:.4f}")
            return True
        if s["remaining_usd"] < s["limit_usd"] * 0.2:  # < 20% remaining
            print(f"\n⚡ Cost alert: ${s['remaining_usd']:.4f} remaining "
                  f"(limit ${s['limit_usd']:.2f})")
        return False
