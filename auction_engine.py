import random
import threading
from decimal import Decimal


def compute_player_iq(player):
    """Compute real-time fair market value, momentum signal, and heat from player stats and bids."""
    base_price = float(player.get("base_price") or 100000)
    matches = int(player.get("matches_played") or 0)
    runs = int(player.get("runs_scored") or 0)
    wickets = int(player.get("wickets_taken") or 0)
    avg = float(player.get("batting_average") or 0)
    bid_count = int(player.get("bid_count") or 0)
    highest_raw = player.get("highest_bid")
    current_price = float(highest_raw) if highest_raw is not None else base_price

    stats_value = (
        runs * 400
        + wickets * 12000
        + max(0.0, avg - 20.0) * 15000
        + matches * 5000
    )
    if runs >= 500 and wickets >= 15:
        stats_value += 150000  # All-rounder versatility premium

    raw_fair = max(base_price, base_price + stats_value)
    fair_value = max(base_price, round(raw_fair / 50000.0) * 50000.0)

    ratio = current_price / fair_value if fair_value > 0 else 1.0
    if highest_raw is None:
        if fair_value > base_price * 1.35:
            signal, badge, reason = (
                "High Upside",
                "info",
                f"Stats value ({int(matches)}M, {int(runs)}R, {int(wickets)}W) exceeds base price.",
            )
        else:
            signal, badge, reason = (
                "Base Value",
                "secondary",
                "Awaiting opening bid at base reserve.",
            )
    elif ratio <= 0.78:
        signal, badge, reason = (
            "Steal",
            "success",
            "Current bid sits well below stats-backed fair value.",
        )
    elif ratio <= 1.15:
        signal, badge, reason = (
            "Fair Value",
            "primary",
            "Bidding aligns closely with historical match performance.",
        )
    elif ratio <= 1.45 or bid_count >= 5:
        signal, badge, reason = (
            "Hot Bidding",
            "warning",
            "Strong multi-team demand pushing price above baseline.",
        )
    else:
        signal, badge, reason = (
            "Overbid",
            "danger",
            "Price has surged significantly past statistical projection.",
        )

    base_ratio = current_price / base_price if base_price > 0 else 1.0
    heat = min(100, int(bid_count * 14 + max(0.0, base_ratio - 1.0) * 35))
    iq_score = min(99, max(45, int(52 + min(30, stats_value / 60000.0) + min(17, bid_count * 3))))

    return {
        "fair_value": fair_value,
        "signal": signal,
        "badge": badge,
        "reason": reason,
        "heat": heat,
        "iq_score": iq_score,
    }


class LiveStageManager:
    """Server-synchronized Live Auction Stage with countdown clock and Going Once/Twice hammer."""

    def __init__(self, default_duration=20, bid_reset_seconds=15):
        self._lock = threading.Lock()
        self.default_duration = default_duration
        self.bid_reset_seconds = bid_reset_seconds
        self.status = "idle"  # idle | bidding | paused
        self.player_id = None
        self.remaining_seconds = default_duration
        self.last_event_text = "Stage ready. Start the live block or run the demo."

    def get_phase(self):
        if self.status != "bidding":
            return self.status
        if self.remaining_seconds <= 5:
            return "going_twice"
        if self.remaining_seconds <= 10:
            return "going_once"
        return "live"

    def to_dict(self):
        with self._lock:
            return {
                "status": self.status,
                "phase": self.get_phase(),
                "player_id": self.player_id,
                "remaining_seconds": self.remaining_seconds,
                "duration_seconds": self.default_duration,
                "last_event_text": self.last_event_text,
            }

    def start(self, player_id, player_name=None):
        with self._lock:
            self.player_id = int(player_id)
            self.status = "bidding"
            self.remaining_seconds = self.default_duration
            self.last_event_text = (
                f"{player_name} is now ON THE BLOCK!"
                if player_name
                else "Player is now ON THE BLOCK!"
            )
            return self.to_dict_unlocked()

    def pause_toggle(self):
        with self._lock:
            if self.status == "bidding":
                self.status = "paused"
                self.last_event_text = "Auction clock paused."
            elif self.status == "paused" and self.player_id is not None:
                self.status = "bidding"
                self.last_event_text = "Auction clock resumed."
            return self.to_dict_unlocked()

    def clear(self, message="Stage waiting for next player."):
        with self._lock:
            self.status = "idle"
            self.player_id = None
            self.remaining_seconds = self.default_duration
            self.last_event_text = message
            return self.to_dict_unlocked()

    def on_bid(self, player_id):
        with self._lock:
            if self.status == "bidding" and self.player_id == int(player_id):
                self.remaining_seconds = max(self.remaining_seconds, self.bid_reset_seconds)

    def to_dict_unlocked(self):
        return {
            "status": self.status,
            "phase": self.get_phase(),
            "player_id": self.player_id,
            "remaining_seconds": self.remaining_seconds,
            "duration_seconds": self.default_duration,
            "last_event_text": self.last_event_text,
        }

    def step_second(self):
        """Advance clock by 1s. Returns ('none'|'tick'|'settle', player_id)."""
        with self._lock:
            if self.status != "bidding" or self.player_id is None:
                return "none", None
            self.remaining_seconds -= 1
            if self.remaining_seconds <= 0:
                pid = self.player_id
                self.remaining_seconds = 0
                return "settle", pid
            return "tick", self.player_id


class LiveDemoRunner:
    """Background simulator that drives competing bids among real DB teams."""

    def __init__(self, get_state_fn, place_bid_fn, start_stage_fn, publish_fn):
        self._lock = threading.Lock()
        self._stop_event = threading.Event()
        self._running = False
        self._thread = None
        self._get_state = get_state_fn
        self._place_bid = place_bid_fn
        self._start_stage = start_stage_fn
        self._publish = publish_fn

    def is_running(self):
        with self._lock:
            return self._running

    def start(self):
        with self._lock:
            if self._running:
                return False
            self._stop_event.clear()
            self._running = True
            self._thread = threading.Thread(target=self._loop, daemon=True)
            self._thread.start()
            return True

    def stop(self):
        thread_to_join = None
        with self._lock:
            was_running = self._running
            self._running = False
            self._stop_event.set()
            if self._thread and self._thread is not threading.current_thread():
                thread_to_join = self._thread
        if thread_to_join:
            thread_to_join.join(timeout=2.0)
        return was_running

    def _loop(self):
        try:
            while self.is_running() and not self._stop_event.is_set():
                state = self._get_state()
                players = state.get("players_available") or []
                teams = state.get("teams") or []
                stage = state.get("stage") or {}

                if not players or len(teams) < 1:
                    with self._lock:
                        self._running = False
                    self._publish(
                        "demo_stopped",
                        "Live demo finished: no remaining available players or teams.",
                        "info",
                    )
                    break

                # Ensure a player is on the active stage
                staged = next(
                    (p for p in players if p["player_id"] == stage.get("player_id")),
                    None,
                )
                if not staged or stage.get("status") != "bidding":
                    staged = players[0]
                    self._start_stage(staged["player_id"], staged["player_name"])
                    self._stop_event.wait(1.0)
                    continue

                next_min = Decimal(str(staged["next_min_bid"]))
                fair_val = Decimal(str(staged["iq"]["fair_value"]))
                leading_team_id = staged.get("leading_team_id")

                # Soft ceiling around fair value (up to 1.20x fair_value) so hammer settles naturally
                ceiling = max(next_min, fair_val * Decimal("1.20"))
                if staged.get("highest_bid") is not None and next_min > ceiling:
                    self._stop_event.wait(1.2)
                    continue

                eligible_teams = [
                    t
                    for t in teams
                    if Decimal(str(t["purse"])) >= next_min
                    and t["team_id"] != leading_team_id
                ]
                if not eligible_teams:
                    self._stop_event.wait(1.2)
                    continue

                chosen_team = random.choice(eligible_teams)
                step_choices = [Decimal("0"), Decimal("50000"), Decimal("100000")]
                extra = random.choice(step_choices)
                bid_amount = next_min + extra
                if bid_amount > Decimal(str(chosen_team["purse"])):
                    bid_amount = next_min

                try:
                    self._place_bid(staged["player_id"], chosen_team["team_id"], bid_amount)
                except Exception:
                    pass

                self._stop_event.wait(random.uniform(1.5, 2.4))
        finally:
            with self._lock:
                self._running = False
