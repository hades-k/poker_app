import streamlit as st
from dataclasses import dataclass, asdict
from typing import List, Optional, Dict, Set


# -----------------------------
# Data models
# -----------------------------

@dataclass
class Player:
    name: str
    stack: int
    current_bet: int = 0
    status: str = "active"  # active | folded | all-in


# -----------------------------
# Session state helpers
# -----------------------------

def initialize_session_state() -> None:
    if "setup_done" not in st.session_state:
        st.session_state.setup_done = False

    if "players" not in st.session_state:
        st.session_state.players: List[Dict] = []

    defaults = {
        "num_players": 4,
        "starting_stack": 1000,
        "small_blind": 5,
        "big_blind": 10,
        "dealer_index": 0,
        "small_blind_index": None,
        "big_blind_index": None,
        "pot": 0,
        "highest_bet": 0,
        "min_raise": 10,
        "last_aggressive_index": None,
        "betting_open": False,
        "current_to_act_index": None,
        "awaiting_action_idxs": set(),
        "street_index": 0,
        "streets": ["Preflop", "Flop", "Turn", "River"],
    }

    for key, value in defaults.items():
        if key not in st.session_state:
            st.session_state[key] = value


def reset_table_keep_setup() -> None:
    # Resets dynamic state for starting a fresh hand, but keeps players and blinds
    for p in st.session_state.players:
        p["current_bet"] = 0
        if p["stack"] > 0:
            p["status"] = "active"
        else:
            p["status"] = "all-in"

    st.session_state.pot = 0
    st.session_state.highest_bet = 0
    st.session_state.min_raise = max(1, int(st.session_state.big_blind))
    st.session_state.last_aggressive_index = None
    st.session_state.betting_open = False
    st.session_state.current_to_act_index = None
    st.session_state.awaiting_action_idxs = set()
    st.session_state.small_blind_index = None
    st.session_state.big_blind_index = None
    st.session_state.street_index = 0


def full_reset() -> None:
    # Reset everything including setup
    for key in list(st.session_state.keys()):
        del st.session_state[key]
    initialize_session_state()


# -----------------------------
# Utility functions
# -----------------------------

def get_active_player_indices(include_all_in: bool = False) -> List[int]:
    idxs = []
    for i, p in enumerate(st.session_state.players):
        if p["status"] == "active":
            idxs.append(i)
        elif include_all_in and p["status"] == "all-in":
            idxs.append(i)
    return idxs


def next_index_clockwise(from_index: int, eligible_indices: Set[int]) -> Optional[int]:
    if not eligible_indices:
        return None
    n = len(st.session_state.players)
    for offset in range(1, n + 1):
        j = (from_index + offset) % n
        if j in eligible_indices:
            return j
    return None


def post_blind(player_index: int, amount: int) -> int:
    player = st.session_state.players[player_index]
    to_post = min(player["stack"], amount)
    player["stack"] -= to_post
    player["current_bet"] += to_post
    if player["stack"] == 0 and player["status"] == "active":
        player["status"] = "all-in"
    st.session_state.pot += to_post
    return to_post


def compute_awaiting_after_raise(raiser_idx: int) -> Set[int]:
    awaiting = set()
    for i, p in enumerate(st.session_state.players):
        if i == raiser_idx:
            continue
        if p["status"] != "active":
            continue
        if p["current_bet"] != st.session_state.highest_bet:
            awaiting.add(i)
    return awaiting


def update_current_to_act(after_index: Optional[int] = None) -> None:
    # Remove any players who can no longer act
    cleaned = set()
    for i in st.session_state.awaiting_action_idxs:
        p = st.session_state.players[i]
        if p["status"] == "active":
            cleaned.add(i)
    st.session_state.awaiting_action_idxs = cleaned

    if not st.session_state.awaiting_action_idxs:
        # Betting round complete
        st.session_state.betting_open = False
        st.session_state.current_to_act_index = None
        return

    # Choose next seat from after_index (or dealer if None)
    if after_index is None:
        # Start from left of big blind if available, else left of dealer
        start = st.session_state.big_blind_index
        if start is None:
            start = st.session_state.dealer_index
        st.session_state.current_to_act_index = next_index_clockwise(
            start, st.session_state.awaiting_action_idxs
        )
    else:
        st.session_state.current_to_act_index = next_index_clockwise(
            after_index, st.session_state.awaiting_action_idxs
        )


def auto_award_if_only_one_remaining() -> None:
    # If everyone but one has folded, award pot to that player
    active_idxs = [i for i, p in enumerate(st.session_state.players) if p["status"] == "active"]
    if len(active_idxs) == 1 and st.session_state.pot > 0:
        winner = st.session_state.players[active_idxs[0]]
        winner["stack"] += st.session_state.pot
        st.session_state.pot = 0
        st.session_state.betting_open = False
        st.session_state.current_to_act_index = None
        st.session_state.awaiting_action_idxs = set()


# -----------------------------
# Hand lifecycle
# -----------------------------

def begin_betting_round(base_index: int, reset_bets: bool = True) -> None:
    """Start a betting round.

    base_index: seat index that action will start to the immediate left of.
    reset_bets: if True, zero out per-player current_bet and reset highest/min raise.
    """
    if reset_bets:
        for p in st.session_state.players:
            # Keep stacks and statuses, carry pot across streets
            p["current_bet"] = 0
        st.session_state.highest_bet = 0
        st.session_state.min_raise = max(1, int(st.session_state.big_blind))
        st.session_state.last_aggressive_index = None

    st.session_state.betting_open = True
    awaiting = set()
    for i, p in enumerate(st.session_state.players):
        if p["status"] == "active":
            awaiting.add(i)
    st.session_state.awaiting_action_idxs = awaiting

    # First to act is left of base_index
    update_current_to_act(after_index=base_index)


def advance_to_next_street() -> None:
    # Do not advance beyond last street
    if st.session_state.street_index >= len(st.session_state.streets) - 1:
        return
    st.session_state.street_index += 1
    # Postflop betting starts left of dealer
    begin_betting_round(base_index=st.session_state.dealer_index, reset_bets=True)


def start_new_hand() -> None:
    if not st.session_state.players:
        return

    # Move dealer to next active player (including all-in)
    n = len(st.session_state.players)
    for offset in range(1, n + 1):
        j = (st.session_state.dealer_index + offset) % n
        if st.session_state.players[j]["stack"] > 0:
            st.session_state.dealer_index = j
            break

    reset_table_keep_setup()
    st.session_state.street_index = 0

    # Determine blinds
    n = len(st.session_state.players)
    # Small blind: first player clockwise from dealer with chips
    sb = None
    for offset in range(1, n + 1):
        j = (st.session_state.dealer_index + offset) % n
        if st.session_state.players[j]["stack"] > 0:
            sb = j
            break
    bb = None
    if sb is not None:
        for offset in range(1, n + 1):
            j = (sb + offset) % n
            if st.session_state.players[j]["stack"] > 0:
                bb = j
                break

    st.session_state.small_blind_index = sb
    st.session_state.big_blind_index = bb

    # Post blinds
    if sb is not None:
        post_blind(sb, st.session_state.small_blind)
    if bb is not None:
        posted_bb = post_blind(bb, st.session_state.big_blind)
        st.session_state.highest_bet = max(st.session_state.highest_bet, posted_bb)
        st.session_state.min_raise = max(1, int(st.session_state.big_blind))
        st.session_state.last_aggressive_index = bb if posted_bb > 0 else None

    # Begin preflop betting: action starts left of big blind (or dealer if no BB)
    base = st.session_state.big_blind_index
    if base is None:
        base = st.session_state.dealer_index
    begin_betting_round(base_index=base, reset_bets=False)


def go_to_next_hand_button() -> None:
    if st.button("Next Hand (move dealer, post blinds)"):
        start_new_hand()


# -----------------------------
# Player actions
# -----------------------------

def act_check_or_call(player_index: int) -> None:
    player = st.session_state.players[player_index]
    call_amount = max(0, st.session_state.highest_bet - player["current_bet"])
    to_put = min(call_amount, player["stack"])  # Handles all-in short calls

    if to_put > 0:
        player["stack"] -= to_put
        player["current_bet"] += to_put
        st.session_state.pot += to_put
        if player["stack"] == 0:
            player["status"] = "all-in"

    # Mark player as having acted
    if player_index in st.session_state.awaiting_action_idxs:
        st.session_state.awaiting_action_idxs.remove(player_index)

    # Advance / close
    auto_award_if_only_one_remaining()
    update_current_to_act(after_index=player_index)


def act_fold(player_index: int) -> None:
    player = st.session_state.players[player_index]
    player["status"] = "folded"

    # Mark player as having acted
    if player_index in st.session_state.awaiting_action_idxs:
        st.session_state.awaiting_action_idxs.remove(player_index)

    auto_award_if_only_one_remaining()
    update_current_to_act(after_index=player_index)


def act_raise_to(player_index: int, raise_to_total: int) -> None:
    player = st.session_state.players[player_index]
    max_total = player["current_bet"] + player["stack"]
    raise_to_total = max(0, min(raise_to_total, max_total))

    previous_highest = st.session_state.highest_bet

    if raise_to_total <= previous_highest:
        # Treat as call/check
        act_check_or_call(player_index)
        return

    # Enforce minimum raise unless it's an all-in for less than min raise
    raise_amount = raise_to_total - previous_highest
    is_all_in = raise_to_total == max_total
    if raise_amount < st.session_state.min_raise and not is_all_in:
        # Not enough for a legal raise, treat as call
        act_check_or_call(player_index)
        return

    # Put chips to reach raise_to_total
    to_put = raise_to_total - player["current_bet"]
    player["stack"] -= to_put
    player["current_bet"] += to_put
    st.session_state.pot += to_put
    if player["stack"] == 0:
        player["status"] = "all-in"

    # Update highest bet
    st.session_state.highest_bet = max(st.session_state.highest_bet, player["current_bet"])

    # Update last aggressor and min raise only if the raise_amount meets or exceeds min_raise
    if raise_amount >= st.session_state.min_raise:
        st.session_state.last_aggressive_index = player_index
        st.session_state.min_raise = raise_amount

    # Update awaiting actors: everyone else who is active and not matched
    st.session_state.awaiting_action_idxs = compute_awaiting_after_raise(player_index)

    update_current_to_act(after_index=player_index)


def act_all_in(player_index: int) -> None:
    player = st.session_state.players[player_index]
    target_total = player["current_bet"] + player["stack"]
    act_raise_to(player_index, target_total)


# -----------------------------
# Pot handling helpers
# -----------------------------

def award_pot_to_winners(winner_indices: List[int]) -> None:
    if not winner_indices or st.session_state.pot <= 0:
        return
    share = st.session_state.pot // len(winner_indices)
    remainder = st.session_state.pot % len(winner_indices)
    for idx in winner_indices:
        st.session_state.players[idx]["stack"] += share
    # Give any remainder to the first listed winner for simplicity
    st.session_state.players[winner_indices[0]]["stack"] += remainder
    st.session_state.pot = 0
    st.session_state.betting_open = False
    st.session_state.current_to_act_index = None
    st.session_state.awaiting_action_idxs = set()
    # Optionally, keep street index as is to allow starting next hand manually


# -----------------------------
# UI components
# -----------------------------

def render_setup() -> None:
    st.title("Poker Chips - Simple Table Manager")
    st.caption("Manage stacks, blinds, and betting. No cards or side pots.")

    with st.form("setup_form", clear_on_submit=False):
        num_players = st.number_input("Number of players", min_value=2, max_value=10, value=st.session_state.num_players)
        starting_stack = st.number_input("Starting stack per player", min_value=1, max_value=1_000_000, value=st.session_state.starting_stack)
        col1, col2 = st.columns(2)
        with col1:
            small_blind = st.number_input("Small Blind", min_value=1, max_value=100_000, value=st.session_state.small_blind)
        with col2:
            big_blind = st.number_input("Big Blind", min_value=1, max_value=100_000, value=st.session_state.big_blind)

        names = []
        st.subheader("Player Names")
        for i in range(num_players):
            default_name = f"Player {i+1}"
            name = st.text_input(f"Name for seat {i+1}", value=default_name, key=f"name_input_{i}")
            names.append(name.strip() or default_name)

        submitted = st.form_submit_button("Initialize Table")

        if submitted:
            st.session_state.num_players = int(num_players)
            st.session_state.starting_stack = int(starting_stack)
            st.session_state.small_blind = int(small_blind)
            st.session_state.big_blind = int(big_blind)

            st.session_state.players = [
                asdict(Player(name=names[i], stack=int(starting_stack))) for i in range(int(num_players))
            ]
            st.session_state.dealer_index = 0
            reset_table_keep_setup()
            st.session_state.setup_done = True


def player_badges(index: int) -> str:
    badges = []
    if index == st.session_state.dealer_index:
        badges.append("(D)")
    if st.session_state.small_blind_index is not None and index == st.session_state.small_blind_index:
        badges.append("(SB)")
    if st.session_state.big_blind_index is not None and index == st.session_state.big_blind_index:
        badges.append("(BB)")
    return " ".join(badges)


def render_table() -> None:
    st.subheader("Table")
    info_cols = st.columns([2, 1, 1, 1, 1, 1])
    info_cols[0].markdown("**Pot**")
    info_cols[1].markdown("**Highest Bet**")
    info_cols[2].markdown("**Min Raise**")
    info_cols[3].markdown("**Dealer**")
    info_cols[4].markdown("**To Act**")
    info_cols[5].markdown("**Street**")

    info_cols[0].write(st.session_state.pot)
    info_cols[1].write(st.session_state.highest_bet)
    info_cols[2].write(st.session_state.min_raise)
    info_cols[3].write(st.session_state.dealer_index + 1 if st.session_state.players else "-")
    to_act_disp = (
        (st.session_state.current_to_act_index + 1) if st.session_state.current_to_act_index is not None else "-"
    )
    info_cols[4].write(to_act_disp)
    street_name = st.session_state.streets[st.session_state.street_index] if st.session_state.streets else "-"
    info_cols[5].write(street_name)

    st.divider()

    grid = st.columns([3, 2, 2, 2, 2])
    grid[0].markdown("**Player**")
    grid[1].markdown("**Stack**")
    grid[2].markdown("**Current Bet**")
    grid[3].markdown("**Status**")
    grid[4].markdown("**Action Pending**")

    for i, p in enumerate(st.session_state.players):
        name_line = f"{p['name']} {player_badges(i)}"
        grid[0].write(name_line)
        grid[1].write(p["stack"])
        grid[2].write(p["current_bet"])
        status = p["status"]
        if status == "active" and st.session_state.current_to_act_index == i:
            status += " (to act)"
        grid[3].write(status)
        grid[4].write("Yes" if i in st.session_state.awaiting_action_idxs else "-")


def render_controls() -> None:
    st.subheader("Controls")
    col_a, col_b, col_c, col_d = st.columns(4)
    with col_a:
        if st.button("Start Hand / Post Blinds"):
            start_new_hand()
    with col_b:
        if st.button("Reset Hand (keep stacks)"):
            reset_table_keep_setup()
    with col_c:
        if st.button("Full Reset (setup again)"):
            full_reset()
    with col_d:
        # Next Street button appears when betting is closed and not on River yet
        on_last_street = st.session_state.street_index >= len(st.session_state.streets) - 1
        if st.session_state.setup_done and not st.session_state.betting_open and not on_last_street:
            if st.button("Next Street"):
                advance_to_next_street()


def render_award_pot() -> None:
    st.subheader("Award Pot")
    st.caption("Simple split; side pots are not modeled.")
    options = {f"Seat {i+1}: {p['name']}": i for i, p in enumerate(st.session_state.players)}
    winners = st.multiselect("Select winner(s)", options=list(options.keys()), default=[])
    if st.button("Award Pot") and winners:
        idxs = [options[w] for w in winners]
        award_pot_to_winners(idxs)


def render_action_panel() -> None:
    if not st.session_state.betting_open:
        st.info("Betting closed. Advance street, start next hand, or award pot.")
        return

    idx = st.session_state.current_to_act_index
    if idx is None:
        st.info("Waiting for action to advance...")
        return

    player = st.session_state.players[idx]
    st.subheader(f"Action: {player['name']} {player_badges(idx)}")

    call_amount = max(0, st.session_state.highest_bet - player["current_bet"])
    can_check = call_amount == 0

    col1, col2, col3, col4 = st.columns(4)

    with col1:
        label = "Check" if can_check else f"Call {call_amount}"
        if st.button(label, key=f"btn_call_{idx}"):
            act_check_or_call(idx)

    with col2:
        max_total = player["current_bet"] + player["stack"]
        min_total_for_raise = max(
            st.session_state.highest_bet + st.session_state.min_raise,
            st.session_state.highest_bet + (0 if player["stack"] == 0 else 0),
        )
        min_total_for_raise = min(min_total_for_raise, max_total)
        raise_to = st.number_input(
            "Raise to (total)",
            min_value=0,
            max_value=max_total,
            value=min_total_for_raise,
            step=1,
            key=f"raise_to_{idx}",
        )
        if st.button("Raise", key=f"btn_raise_{idx}"):
            act_raise_to(idx, int(raise_to))

    with col3:
        if st.button("All-in", key=f"btn_allin_{idx}"):
            act_all_in(idx)

    with col4:
        if st.button("Fold", key=f"btn_fold_{idx}"):
            act_fold(idx)


def main() -> None:
    initialize_session_state()

    if not st.session_state.setup_done:
        render_setup()
        return

    st.title("Poker Chips - Simple Table Manager")
    render_controls()
    render_table()
    render_action_panel()
    render_award_pot()


if __name__ == "__main__":
    main()

