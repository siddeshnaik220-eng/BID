import json
import os
import queue
import sqlite3
import threading
import time
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from functools import wraps

import mysql.connector
from dotenv import load_dotenv
from flask import (
    Flask,
    Response,
    flash,
    jsonify,
    redirect,
    render_template,
    request,
    session,
    stream_with_context,
    url_for,
)
from mysql.connector import Error
from werkzeug.security import check_password_hash, generate_password_hash

from auction_engine import LiveDemoRunner, LiveStageManager, compute_player_iq
from sqlite_db import get_sqlite_connection

load_dotenv()
app = Flask(__name__)
app.secret_key = os.getenv("FLASK_SECRET_KEY", "dev-only-change-me")

DB_BACKEND = os.getenv("DB_BACKEND", "mysql").strip().lower()
_raw_sqlite_path = os.getenv("SQLITE_PATH", "auctioniq.db")
SQLITE_PATH = (
    _raw_sqlite_path
    if os.path.isabs(_raw_sqlite_path)
    else os.path.join(os.path.dirname(os.path.abspath(__file__)), _raw_sqlite_path)
)
DBError = (Error, sqlite3.Error)

DB_CONFIG = {
    "host": os.getenv("DB_HOST", "localhost"),
    "port": int(os.getenv("DB_PORT", "3306")),
    "user": os.getenv("DB_USER", "root"),
    "password": os.getenv("DB_PASSWORD", ""),
    "database": os.getenv("DB_NAME", "AuctionIQ"),
}

MIN_BID_INCREMENT = Decimal("50000")
VALID_ROLES = ("admin", "team", "player", "viewer")


class LiveEventBus:
    """In-memory pub/sub broker for pushing real-time SSE updates to connected clients."""

    def __init__(self):
        self._lock = threading.Lock()
        self._subscribers = set()

    def subscribe(self):
        q = queue.Queue(maxsize=64)
        with self._lock:
            self._subscribers.add(q)
        return q

    def unsubscribe(self, q):
        with self._lock:
            self._subscribers.discard(q)

    def publish(self, event_name, payload):
        message = f"event: {event_name}\ndata: {json.dumps(payload)}\n\n"
        with self._lock:
            subscribers = list(self._subscribers)
        for q in subscribers:
            try:
                q.put_nowait(message)
            except queue.Full:
                try:
                    q.get_nowait()
                    q.put_nowait(message)
                except queue.Empty:
                    pass


event_bus = LiveEventBus()


def get_db():
    if DB_BACKEND == "sqlite":
        return get_sqlite_connection(SQLITE_PATH)
    return mysql.connector.connect(**DB_CONFIG)


def query(sql, params=(), one=False):
    conn = get_db()
    cur = conn.cursor(dictionary=True)
    try:
        cur.execute(sql, params)
        return cur.fetchone() if one else cur.fetchall()
    finally:
        cur.close()
        conn.close()


def execute(sql, params=()):
    conn = get_db()
    cur = conn.cursor()
    try:
        cur.execute(sql, params)
        conn.commit()
        return cur.lastrowid
    except Exception:
        conn.rollback()
        raise
    finally:
        cur.close()
        conn.close()


def _serialize_value(value):
    if isinstance(value, Decimal):
        return float(value)
    if isinstance(value, (datetime, date)):
        return value.strftime("%Y-%m-%d %H:%M:%S")
    return value


def _serialize_rows(rows):
    return [{k: _serialize_value(v) for k, v in row.items()} for row in rows]


def _serialize_row(row):
    return {k: _serialize_value(v) for k, v in row.items()} if row else None


def _wants_json():
    return (
        request.path.startswith("/api/")
        or request.is_json
        or request.headers.get("X-Requested-With") == "XMLHttpRequest"
        or "application/json" in request.headers.get("Accept", "")
    )


def _home_for_role(role):
    if role == "admin":
        return url_for("admin_panel")
    if role == "player":
        return url_for("player_portal")
    if role == "team":
        return url_for("team_portal")
    return url_for("dashboard")


def fetch_dashboard_data():
    stats = query(
        """
        SELECT (SELECT COUNT(*) FROM teams) AS teams,
               (SELECT COUNT(*) FROM players) AS players,
               (SELECT COUNT(*) FROM bids) AS bids,
               (SELECT COUNT(*) FROM sold_players) AS sold,
               (SELECT COUNT(*) FROM players WHERE status='available') AS available,
               (SELECT COUNT(*) FROM players WHERE status='unsold') AS unsold,
               (SELECT COALESCE(SUM(sold_price), 0) FROM sold_players) AS total_spent
        """,
        one=True,
    )
    recent = query(
        """
        SELECT b.bid_id, b.bid_amount, b.bid_time,
               p.player_id, p.player_name, p.role,
               t.team_id, t.team_name
        FROM bids b
        JOIN players p ON p.player_id = b.player_id
        JOIN teams t ON t.team_id = b.team_id
        ORDER BY b.bid_time DESC, b.bid_id DESC
        LIMIT 8
        """
    )
    return stats, recent


def _attach_bid_and_iq(rows):
    for row in rows:
        base_price = Decimal(str(row["base_price"]))
        highest = Decimal(str(row["highest_bid"])) if row["highest_bid"] is not None else None
        row["next_min_bid"] = (
            max(base_price, highest + MIN_BID_INCREMENT) if highest is not None else base_price
        )
        row["iq"] = compute_player_iq(row)
    return rows


def fetch_players_with_live_data(only_available=True):
    where_clause = "WHERE p.status = 'available'" if only_available else ""
    rows = query(
        f"""
        SELECT p.*, s.set_name,
               COALESCE(ps.matches_played, 0) AS matches_played,
               COALESCE(ps.runs_scored, 0) AS runs_scored,
               COALESCE(ps.wickets_taken, 0) AS wickets_taken,
               COALESCE(ps.batting_average, 0) AS batting_average,
               COALESCE(stats.bid_count, 0) AS bid_count,
               stats.highest_bid,
               lt.team_id AS leading_team_id,
               lt.team_name AS leading_team_name,
               st.team_name AS sold_to_team,
               sp.sold_price
        FROM players p
        LEFT JOIN auction_sets s ON p.set_id = s.set_id
        LEFT JOIN player_statistics ps ON ps.player_id = p.player_id
        LEFT JOIN (
            SELECT b1.player_id,
                   COUNT(*) AS bid_count,
                   MAX(b1.bid_amount) AS highest_bid
            FROM bids b1
            GROUP BY b1.player_id
        ) stats ON stats.player_id = p.player_id
        LEFT JOIN bids lb ON lb.bid_id = (
            SELECT b2.bid_id FROM bids b2
            WHERE b2.player_id = p.player_id
            ORDER BY b2.bid_amount DESC, b2.bid_time ASC, b2.bid_id ASC
            LIMIT 1
        )
        LEFT JOIN teams lt ON lt.team_id = lb.team_id
        LEFT JOIN sold_players sp ON sp.player_id = p.player_id
        LEFT JOIN teams st ON st.team_id = sp.team_id
        {where_clause}
        ORDER BY COALESCE(stats.highest_bid, 0) DESC, p.player_name ASC
        """
    )
    return _attach_bid_and_iq(rows)


def fetch_available_players():
    return fetch_players_with_live_data(only_available=True)


def fetch_team_summaries():
    return query(
        """
        SELECT t.team_id, t.team_name, t.owner_name, t.purse,
               COUNT(sp.sale_id) AS players_bought,
               COALESCE(SUM(sp.sold_price), 0) AS amount_spent
        FROM teams t
        LEFT JOIN sold_players sp ON t.team_id = sp.team_id
        GROUP BY t.team_id, t.team_name, t.owner_name, t.purse
        ORDER BY amount_spent DESC, t.team_name ASC
        """
    )


def fetch_results_rows():
    return query(
        """
        SELECT p.player_id, p.player_name, p.role, p.base_price, p.status,
               t.team_name, sp.sold_price
        FROM players p
        LEFT JOIN sold_players sp ON p.player_id = sp.player_id
        LEFT JOIN teams t ON t.team_id = sp.team_id
        ORDER BY CASE p.status WHEN 'sold' THEN 0 WHEN 'available' THEN 1 ELSE 2 END,
                 p.player_name ASC
        """
    )


def build_live_snapshot():
    stats, recent = fetch_dashboard_data()
    available_players = fetch_available_players()
    all_players = fetch_players_with_live_data(only_available=False)
    teams_list = fetch_team_summaries()
    results_rows = fetch_results_rows()
    return {
        "stats": _serialize_row(stats),
        "recent": _serialize_rows(recent),
        "players_available": _serialize_rows(available_players),
        "players_all": _serialize_rows(all_players),
        "teams": _serialize_rows(teams_list),
        "results": _serialize_rows(results_rows),
        "stage": stage_manager.to_dict(),
        "demo": {"running": demo_runner.is_running()},
        "timestamp": datetime.now().strftime("%H:%M:%S"),
    }


def _get_sqlite_mtime():
    if DB_BACKEND != "sqlite" or not os.path.exists(SQLITE_PATH):
        return None
    try:
        return os.path.getmtime(SQLITE_PATH)
    except OSError:
        return None


_last_db_mtime = None


def publish_live_update(action, message, category="info", meta=None):
    global _last_db_mtime
    payload = {
        "action": action,
        "message": message,
        "category": category,
        "meta": meta or {},
        "snapshot": build_live_snapshot(),
    }
    _last_db_mtime = _get_sqlite_mtime()
    event_bus.publish("update", payload)
    return payload


stage_manager = LiveStageManager()


def _advance_stage_after_settlement(settled_player_id, auto_start_next=True):
    current = stage_manager.to_dict()
    if current.get("player_id") != int(settled_player_id):
        return
    if auto_start_next:
        nxt = query(
            "SELECT player_id, player_name FROM players WHERE status='available' ORDER BY player_id ASC LIMIT 1",
            one=True,
        )
        if nxt:
            stage_manager.start(nxt["player_id"], nxt["player_name"])
            return
    stage_manager.clear("All available players have been settled.")


def _settle_stage_player(player_id):
    has_bid = query(
        "SELECT bid_id FROM bids WHERE player_id=%s LIMIT 1", (player_id,), one=True
    )
    try:
        if has_bid:
            player_name, team_name, sold_price, team_id = _sell_player_tx(player_id)
            _advance_stage_after_settlement(player_id, auto_start_next=True)
            publish_live_update(
                "sold",
                f"HAMMER DOWN! {player_name} SOLD to {team_name} for ₹{sold_price:,.0f}.",
                "success",
                meta={"player_id": player_id, "team_id": team_id},
            )
        else:
            player_name = _mark_unsold_tx(player_id)
            _advance_stage_after_settlement(player_id, auto_start_next=True)
            publish_live_update(
                "unsold",
                f"TIME UP! {player_name} goes UNSOLD.",
                "warning",
                meta={"player_id": player_id},
            )
    except Exception:
        _advance_stage_after_settlement(player_id, auto_start_next=True)
        publish_live_update("stage", "Advancing to next player.", "info")


def _demo_place_bid(player_id, team_id, amount):
    player_name, team_name = _process_bid(player_id, team_id, amount)
    stage_manager.on_bid(player_id)
    publish_live_update(
        "bid",
        f"[Demo] {team_name} bid ₹{amount:,.0f} on {player_name}!",
        "success",
        meta={"player_id": player_id, "team_id": team_id, "bid_amount": float(amount)},
    )


def _demo_start_stage(player_id, player_name):
    stage_manager.start(player_id, player_name)
    publish_live_update("stage", f"{player_name} is now ON THE BLOCK!", "info")


demo_runner = LiveDemoRunner(
    get_state_fn=build_live_snapshot,
    place_bid_fn=_demo_place_bid,
    start_stage_fn=_demo_start_stage,
    publish_fn=publish_live_update,
)

_ticker_lock = threading.Lock()
_ticker_started = False


def ensure_ticker_started():
    global _ticker_started, _last_db_mtime
    with _ticker_lock:
        if _ticker_started:
            return
        _ticker_started = True
        _last_db_mtime = _get_sqlite_mtime()

        def _loop():
            global _last_db_mtime
            while True:
                time.sleep(1)
                curr_mtime = _get_sqlite_mtime()
                if (
                    curr_mtime is not None
                    and _last_db_mtime is not None
                    and curr_mtime != _last_db_mtime
                ):
                    _last_db_mtime = curr_mtime
                    try:
                        publish_live_update(
                            "db_sync", "Database updated externally.", "info"
                        )
                    except Exception:
                        pass

                action, pid = stage_manager.step_second()
                if action == "tick":
                    event_bus.publish(
                        "tick",
                        {
                            "stage": stage_manager.to_dict(),
                            "demo": {"running": demo_runner.is_running()},
                        },
                    )
                elif action == "settle" and pid is not None:
                    _settle_stage_player(pid)

        threading.Thread(target=_loop, daemon=True).start()


def login_required(fn):
    @wraps(fn)
    def wrapper(*args, **kwargs):
        if not session.get("user_id"):
            msg = "Please sign in or register to continue."
            if _wants_json():
                return jsonify({"ok": False, "error": msg, "login_url": url_for("login")}), 401
            flash(msg, "warning")
            return redirect(url_for("login"))
        return fn(*args, **kwargs)

    return wrapper


def roles_required(*allowed_roles):
    def decorator(fn):
        @wraps(fn)
        def wrapper(*args, **kwargs):
            if not session.get("user_id"):
                msg = "Please sign in or register to continue."
                if _wants_json():
                    return jsonify({"ok": False, "error": msg, "login_url": url_for("login")}), 401
                flash(msg, "warning")
                return redirect(url_for("login"))
            role = session.get("role")
            if role not in allowed_roles:
                allowed_str = " or ".join(r.title() for r in allowed_roles)
                msg = f"Access restricted to {allowed_str} accounts."
                if _wants_json():
                    return jsonify({"ok": False, "error": msg}), 403
                flash(msg, "warning")
                return redirect(_home_for_role(role))
            return fn(*args, **kwargs)

        return wrapper

    return decorator


def admin_required(fn):
    return roles_required("admin")(fn)


@app.context_processor
def inject_user():
    team_name = None
    team_id = session.get("team_id")
    try:
        live_count = query(
            "SELECT COUNT(*) AS cnt FROM players WHERE status='available'", one=True
        )["cnt"]
        if team_id:
            t = query(
                "SELECT team_name FROM teams WHERE team_id=%s", (team_id,), one=True
            )
            team_name = t["team_name"] if t else None
    except DBError:
        live_count = 0

    role = session.get("role")
    return {
        "current_user": session.get("username"),
        "current_role": role,
        "current_team_id": team_id,
        "current_team_name": team_name,
        "portal_url": _home_for_role(role) if session.get("user_id") else url_for("dashboard"),
        "live_available_count": live_count,
    }


def _create_player_with_stats(form):
    player_name = form["player_name"].strip()
    if not player_name:
        raise ValueError("Player name is required.")
    set_id = form.get("set_id") or None
    age = int(form["age"]) if form.get("age") else None
    base_price = Decimal(form["base_price"])
    if base_price <= 0:
        raise ValueError("Base price must be greater than zero.")
    player_id = execute(
        """INSERT INTO players(player_name,age,country,role,base_price,set_id)
        VALUES(%s,%s,%s,%s,%s,%s)""",
        (
            player_name,
            age,
            form.get("country", "").strip(),
            form.get("role", "").strip(),
            base_price,
            int(set_id) if set_id else None,
        ),
    )
    matches = int(form.get("matches_played") or 0)
    runs = int(form.get("runs_scored") or 0)
    wickets = int(form.get("wickets_taken") or 0)
    batting_avg = Decimal(str(form.get("batting_average") or "0"))
    execute(
        """INSERT INTO player_statistics(player_id,matches_played,runs_scored,wickets_taken,batting_average)
        VALUES(%s,%s,%s,%s,%s)""",
        (player_id, matches, runs, wickets, batting_avg),
    )
    return player_id, player_name


@app.route("/")
def dashboard():
    stats, recent = fetch_dashboard_data()
    teams_list = fetch_team_summaries()
    available_players = fetch_available_players()
    spotlight = available_players[0] if available_players else None
    return render_template(
        "dashboard.html",
        stats=stats,
        recent=recent,
        teams=teams_list,
        spotlight=spotlight,
    )


@app.route("/register", methods=["GET", "POST"])
def register():
    if request.method == "POST":
        username = request.form["username"].strip()
        email = request.form["email"].strip().lower()
        password = request.form["password"]
        role = request.form.get("role", "team").strip().lower()
        if role not in ("team", "player", "viewer"):
            role = "viewer"

        if len(password) < 8:
            flash("Use a password with at least 8 characters.", "danger")
        else:
            try:
                team_id = None
                if role == "team":
                    selected_team = (request.form.get("team_id") or "").strip()
                    new_team_name = (request.form.get("new_team_name") or "").strip()
                    if new_team_name:
                        owner_name = (request.form.get("owner_name") or username).strip()
                        team_id = execute(
                            "INSERT INTO teams(team_name,owner_name,purse) VALUES(%s,%s,%s)",
                            (new_team_name, owner_name, Decimal("10000000")),
                        )
                        publish_live_update(
                            "team_added",
                            f"Team {new_team_name} joined the auction.",
                            "success",
                        )
                    elif selected_team:
                        found = query(
                            "SELECT team_id FROM teams WHERE team_id=%s",
                            (int(selected_team),),
                            one=True,
                        )
                        if not found:
                            raise ValueError("Selected team does not exist.")
                        team_id = found["team_id"]
                    else:
                        raise ValueError("Select an existing team or enter a new team name.")

                execute(
                    "INSERT INTO users(username,email,password_hash,role,team_id) VALUES(%s,%s,%s,%s,%s)",
                    (username, email, generate_password_hash(password), role, team_id),
                )
                flash(
                    f"{role.title()} account created! Sign in to open your interface.",
                    "success",
                )
                return redirect(url_for("login"))
            except (DBError, ValueError, InvalidOperation) as exc:
                flash(
                    str(exc) if isinstance(exc, ValueError) else "Username, email, or team name may already exist.",
                    "danger",
                )
    return render_template("register.html", teams=fetch_team_summaries())


@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        user = query(
            "SELECT * FROM users WHERE username=%s",
            (request.form["username"].strip(),),
            one=True,
        )
        if user and check_password_hash(user["password_hash"], request.form["password"]):
            session.update(
                user_id=user["user_id"],
                username=user["username"],
                role=user["role"],
                team_id=user.get("team_id"),
            )
            flash(f"Signed in as {user['username']} ({user['role']}).", "success")
            return redirect(_home_for_role(user["role"]))
        flash("Invalid username or password.", "danger")
    return render_template("login.html")


@app.route("/logout")
def logout():
    session.clear()
    return redirect(url_for("dashboard"))


# ---------------------------------------------------------------------------
# Interface 1: Admin Command Center (Full Access)
# ---------------------------------------------------------------------------

@app.route("/admin")
@admin_required
def admin_panel():
    stats, recent = fetch_dashboard_data()
    users_list = query(
        """SELECT u.user_id, u.username, u.email, u.role, u.team_id, u.created_at,
                  t.team_name
           FROM users u
           LEFT JOIN teams t ON u.team_id = t.team_id
           ORDER BY u.user_id ASC"""
    )
    teams_list = fetch_team_summaries()
    all_players = fetch_players_with_live_data(only_available=False)
    sets = query("SELECT * FROM auction_sets ORDER BY set_name")
    return render_template(
        "admin.html",
        stats=stats,
        recent=recent,
        users=users_list,
        teams=teams_list,
        players=all_players,
        sets=sets,
    )


@app.route("/admin/users/<int:user_id>/role", methods=["POST"])
@admin_required
def admin_update_user_role(user_id):
    new_role = request.form.get("role", "viewer").strip().lower()
    raw_team_id = (request.form.get("team_id") or "").strip()
    team_id = int(raw_team_id) if (new_role == "team" and raw_team_id) else None
    if new_role not in VALID_ROLES:
        flash("Invalid role selected.", "danger")
        return redirect(url_for("admin_panel"))
    execute(
        "UPDATE users SET role=%s, team_id=%s WHERE user_id=%s",
        (new_role, team_id, user_id),
    )
    if session.get("user_id") == user_id:
        session["role"] = new_role
        session["team_id"] = team_id
    flash("User role updated.", "success")
    return redirect(url_for("admin_panel"))


@app.route("/admin/teams/<int:team_id>/purse", methods=["POST"])
@admin_required
def admin_update_team_purse(team_id):
    try:
        purse = Decimal(request.form["purse"])
        if purse < 0:
            raise ValueError("Purse cannot be negative.")
        execute("UPDATE teams SET purse=%s WHERE team_id=%s", (purse, team_id))
        publish_live_update("team_updated", "Team purse adjusted by Admin.", "info")
        flash("Team purse updated.", "success")
    except (ValueError, InvalidOperation, DBError) as exc:
        flash(f"Could not update purse: {exc}", "danger")
    return redirect(url_for("admin_panel"))


@app.route("/admin/teams/<int:team_id>/delete", methods=["POST"])
@admin_required
def admin_delete_team(team_id):
    try:
        has_sale = query(
            "SELECT sale_id FROM sold_players WHERE team_id=%s LIMIT 1", (team_id,), one=True
        )
        if has_sale:
            raise ValueError("Cannot delete a team with finalized player sales.")
        execute("UPDATE users SET team_id=NULL WHERE team_id=%s", (team_id,))
        execute("DELETE FROM teams WHERE team_id=%s", (team_id,))
        publish_live_update("team_deleted", "Team removed by Admin.", "warning")
        flash("Team deleted.", "success")
    except (ValueError, DBError) as exc:
        flash(str(exc), "danger")
    return redirect(url_for("admin_panel"))


@app.route("/admin/players/<int:player_id>/stats", methods=["POST"])
@admin_required
def admin_update_player_stats(player_id):
    try:
        base_price = Decimal(request.form["base_price"])
        matches = int(request.form.get("matches_played") or 0)
        runs = int(request.form.get("runs_scored") or 0)
        wickets = int(request.form.get("wickets_taken") or 0)
        avg = Decimal(str(request.form.get("batting_average") or "0"))
        execute("UPDATE players SET base_price=%s WHERE player_id=%s", (base_price, player_id))
        execute(
            """UPDATE player_statistics
               SET matches_played=%s, runs_scored=%s, wickets_taken=%s, batting_average=%s
               WHERE player_id=%s""",
            (matches, runs, wickets, avg, player_id),
        )
        publish_live_update("player_updated", "Player stats updated by Admin.", "info")
        flash("Player stats updated.", "success")
    except (ValueError, InvalidOperation, DBError) as exc:
        flash(f"Could not update player: {exc}", "danger")
    return redirect(url_for("admin_panel"))


@app.route("/admin/players/<int:player_id>/relist", methods=["POST"])
@admin_required
def admin_relist_player(player_id):
    execute(
        "UPDATE players SET status='available' WHERE player_id=%s AND status='unsold'",
        (player_id,),
    )
    publish_live_update("player_relisted", "Unsold player returned to the auction pool.", "info")
    flash("Player returned to available pool.", "success")
    return redirect(url_for("admin_panel"))


@app.route("/admin/players/<int:player_id>/delete", methods=["POST"])
@admin_required
def admin_delete_player(player_id):
    try:
        has_sale = query(
            "SELECT sale_id FROM sold_players WHERE player_id=%s LIMIT 1", (player_id,), one=True
        )
        if has_sale:
            raise ValueError("Cannot delete a player who has already been sold.")
        execute("DELETE FROM players WHERE player_id=%s", (player_id,))
        publish_live_update("player_deleted", "Player removed by Admin.", "warning")
        flash("Player deleted.", "success")
    except (ValueError, DBError) as exc:
        flash(str(exc), "danger")
    return redirect(url_for("admin_panel"))


@app.route("/admin/sets", methods=["POST"])
@admin_required
def admin_add_set():
    name = request.form.get("set_name", "").strip()
    desc = request.form.get("description", "").strip()
    if name:
        execute(
            "INSERT INTO auction_sets(set_name,description,status) VALUES(%s,%s,'active')",
            (name, desc),
        )
        flash("Auction set added.", "success")
    return redirect(url_for("admin_panel"))


# ---------------------------------------------------------------------------
# Interface 2: Player Portal (Add Self + Career Stats + Live Status)
# ---------------------------------------------------------------------------

@app.route("/player-portal", methods=["GET", "POST"])
@roles_required("player", "admin")
def player_portal():
    if request.method == "POST":
        try:
            _, player_name = _create_player_with_stats(request.form)
            publish_live_update(
                "player_added",
                f"{player_name} entered the auction pool!",
                "success",
            )
            flash(f"{player_name} added to the auction pool.", "success")
            return redirect(url_for("player_portal"))
        except (ValueError, InvalidOperation, DBError) as exc:
            flash(f"Could not add player: {exc}", "danger")

    all_players = fetch_players_with_live_data(only_available=False)
    sets = query("SELECT * FROM auction_sets ORDER BY set_name")
    return render_template("player_portal.html", players=all_players, sets=sets)


# ---------------------------------------------------------------------------
# Interface 3: Team Bidding Desk (Franchise Purse + Live Bidding)
# ---------------------------------------------------------------------------

@app.route("/team-portal")
@roles_required("team", "admin")
def team_portal():
    teams_list = fetch_team_summaries()
    players_list = fetch_available_players()
    sets = query("SELECT * FROM auction_sets ORDER BY set_name")
    _, recent = fetch_dashboard_data()

    my_team_id = session.get("team_id")
    my_team = next((t for t in teams_list if t["team_id"] == my_team_id), None)
    my_squad = (
        query(
            """SELECT p.player_name, p.role, p.country, sp.sold_price, sp.sold_at
               FROM sold_players sp
               JOIN players p ON p.player_id = sp.player_id
               WHERE sp.team_id = %s
               ORDER BY sp.sold_at DESC""",
            (my_team_id,),
        )
        if my_team_id
        else []
    )
    return render_template(
        "team_portal.html",
        teams=teams_list,
        players=players_list,
        sets=sets,
        recent=recent,
        my_team=my_team,
        my_squad=my_squad,
    )


@app.route("/team-portal/link", methods=["POST"])
@roles_required("team", "admin")
def team_portal_link():
    try:
        new_team_name = (request.form.get("new_team_name") or "").strip()
        selected_team = (request.form.get("team_id") or "").strip()
        if new_team_name:
            owner_name = (request.form.get("owner_name") or session.get("username") or "").strip()
            team_id = execute(
                "INSERT INTO teams(team_name,owner_name,purse) VALUES(%s,%s,%s)",
                (new_team_name, owner_name, Decimal("10000000")),
            )
            publish_live_update(
                "team_added", f"Team {new_team_name} joined the auction.", "success"
            )
        elif selected_team:
            row = query(
                "SELECT team_id FROM teams WHERE team_id=%s",
                (int(selected_team),),
                one=True,
            )
            if not row:
                raise ValueError("Selected team was not found.")
            team_id = row["team_id"]
        else:
            raise ValueError("Choose an existing team or enter a new team name.")

        execute(
            "UPDATE users SET team_id=%s WHERE user_id=%s",
            (team_id, session["user_id"]),
        )
        session["team_id"] = team_id
        flash("Franchise linked to your Team Desk.", "success")
    except (ValueError, DBError, InvalidOperation) as exc:
        flash(str(exc), "danger")
    return redirect(url_for("team_portal"))


# ---------------------------------------------------------------------------
# Standard Shared & Live Auction Routes
# ---------------------------------------------------------------------------

@app.route("/teams", methods=["GET", "POST"])
def teams():
    if request.method == "POST":
        if not session.get("user_id") or session.get("role") != "admin":
            flash("Only Admin accounts can add teams directly.", "warning")
            return redirect(url_for("login") if not session.get("user_id") else _home_for_role(session.get("role")))
        try:
            team_name = request.form["team_name"].strip()
            execute(
                "INSERT INTO teams(team_name,owner_name,purse) VALUES(%s,%s,%s)",
                (
                    team_name,
                    request.form.get("owner_name", "").strip(),
                    Decimal(request.form.get("purse", "10000000")),
                ),
            )
            publish_live_update("team_added", f"Team {team_name} joined the auction.", "success")
            flash("Team added.", "success")
        except (DBError, InvalidOperation):
            flash(
                "Could not add team. Check the details and ensure the name is unique.",
                "danger",
            )
    return render_template("teams.html", teams=fetch_team_summaries())


@app.route("/players", methods=["GET", "POST"])
def players():
    if request.method == "POST":
        if not session.get("user_id") or session.get("role") not in ("player", "admin"):
            flash("Sign in with a Player or Admin account to add players.", "warning")
            return redirect(url_for("login") if not session.get("user_id") else _home_for_role(session.get("role")))
        try:
            _, player_name = _create_player_with_stats(request.form)
            publish_live_update(
                "player_added", f"{player_name} added to the auction pool.", "success"
            )
            flash("Player added.", "success")
        except (ValueError, DBError, InvalidOperation) as exc:
            flash(f"Could not add player: {exc}", "danger")
    players_list = query(
        """SELECT p.*, a.set_name FROM players p
        LEFT JOIN auction_sets a ON p.set_id=a.set_id ORDER BY p.player_name"""
    )
    sets = query("SELECT * FROM auction_sets ORDER BY set_name")
    return render_template("players.html", players=players_list, sets=sets)


@app.route("/auction")
def auction():
    players_list = fetch_available_players()
    teams_list = fetch_team_summaries()
    sets = query("SELECT * FROM auction_sets ORDER BY set_name")
    _, recent = fetch_dashboard_data()
    return render_template(
        "auction.html",
        players=players_list,
        teams=teams_list,
        sets=sets,
        recent=recent,
    )


def _process_bid(player_id, team_id, amount):
    conn = get_db()
    cur = conn.cursor(dictionary=True)
    try:
        conn.start_transaction()
        cur.execute("SELECT * FROM players WHERE player_id=%s FOR UPDATE", (player_id,))
        player = cur.fetchone()
        if not player or player["status"] != "available":
            raise ValueError("This player is no longer available.")
        cur.execute(
            "SELECT team_id, team_name, purse FROM teams WHERE team_id=%s FOR UPDATE",
            (team_id,),
        )
        team = cur.fetchone()
        if not team:
            raise ValueError("Select a valid team.")
        cur.execute(
            "SELECT MAX(bid_amount) AS highest FROM bids WHERE player_id=%s",
            (player_id,),
        )
        highest_raw = cur.fetchone()["highest"]
        base_price = Decimal(str(player["base_price"]))
        minimum = (
            max(base_price, Decimal(str(highest_raw)) + MIN_BID_INCREMENT)
            if highest_raw is not None
            else base_price
        )
        if amount < minimum:
            raise ValueError(f"Bid must be at least ₹{minimum:,.0f}.")
        if amount > Decimal(str(team["purse"])):
            raise ValueError("Bid exceeds the team's remaining purse.")
        cur.execute(
            "INSERT INTO bids(player_id,team_id,bid_amount) VALUES(%s,%s,%s)",
            (player_id, team_id, amount),
        )
        conn.commit()
        return player["player_name"], team["team_name"]
    except Exception:
        conn.rollback()
        raise
    finally:
        cur.close()
        conn.close()


@app.route("/bid", methods=["POST"])
@app.route("/api/bid", methods=["POST"])
@roles_required("team", "admin")
def place_bid():
    data = request.get_json(silent=True) if request.is_json else request.form
    try:
        player_id = int(data["player_id"])
        role = session.get("role")
        if role == "team" and session.get("team_id"):
            team_id = int(session["team_id"])
        elif role == "team":
            raise ValueError("Link a franchise on your Team Desk before bidding.")
        else:
            team_id = int(data["team_id"])

        amount = Decimal(str(data["bid_amount"]))
        player_name, team_name = _process_bid(player_id, team_id, amount)
        stage_manager.on_bid(player_id)
        msg = f"{team_name} bid ₹{amount:,.0f} on {player_name}!"
        payload = publish_live_update(
            "bid",
            msg,
            "success",
            meta={
                "player_id": player_id,
                "team_id": team_id,
                "bid_amount": float(amount),
            },
        )
        if _wants_json():
            return jsonify({"ok": True, "message": msg, "snapshot": payload["snapshot"]})
        flash("Bid placed successfully.", "success")
    except (ValueError, InvalidOperation, KeyError, TypeError, DBError) as exc:
        if _wants_json():
            return jsonify({"ok": False, "error": str(exc)}), 400
        flash(str(exc), "danger")
    return redirect(url_for("team_portal") if session.get("role") == "team" else url_for("auction"))


def _sell_player_tx(player_id):
    conn = get_db()
    cur = conn.cursor(dictionary=True)
    try:
        conn.start_transaction()
        cur.execute("SELECT * FROM players WHERE player_id=%s FOR UPDATE", (player_id,))
        player = cur.fetchone()
        if not player or player["status"] != "available":
            raise ValueError("Player is not available.")
        cur.execute(
            """SELECT b.team_id, b.bid_amount, t.purse, t.team_name FROM bids b
            JOIN teams t ON t.team_id=b.team_id WHERE b.player_id=%s
            ORDER BY b.bid_amount DESC, b.bid_time ASC, b.bid_id ASC LIMIT 1 FOR UPDATE""",
            (player_id,),
        )
        winner = cur.fetchone()
        if not winner:
            raise ValueError("There are no bids for this player.")
        if Decimal(str(winner["bid_amount"])) > Decimal(str(winner["purse"])):
            raise ValueError("Winning team no longer has enough purse.")
        cur.execute(
            "INSERT INTO sold_players(player_id,team_id,sold_price) VALUES(%s,%s,%s)",
            (player_id, winner["team_id"], winner["bid_amount"]),
        )
        cur.execute(
            "UPDATE teams SET purse=purse-%s WHERE team_id=%s",
            (winner["bid_amount"], winner["team_id"]),
        )
        conn.commit()
        return (
            player["player_name"],
            winner["team_name"],
            Decimal(str(winner["bid_amount"])),
            winner["team_id"],
        )
    except Exception:
        conn.rollback()
        raise
    finally:
        cur.close()
        conn.close()


def _mark_unsold_tx(player_id):
    player = query(
        "SELECT player_name FROM players WHERE player_id=%s AND status='available'",
        (player_id,),
        one=True,
    )
    if not player:
        raise ValueError("Player is not available.")
    execute(
        "UPDATE players SET status='unsold' WHERE player_id=%s AND status='available'",
        (player_id,),
    )
    return player["player_name"]


@app.route("/sell/<int:player_id>", methods=["POST"])
@app.route("/api/sell/<int:player_id>", methods=["POST"])
@admin_required
def sell_player(player_id):
    try:
        player_name, team_name, sold_price, team_id = _sell_player_tx(player_id)
        _advance_stage_after_settlement(player_id, auto_start_next=False)
        msg = f"SOLD! {player_name} goes to {team_name} for ₹{sold_price:,.0f}."
        payload = publish_live_update(
            "sold",
            msg,
            "success",
            meta={"player_id": player_id, "team_id": team_id},
        )
        if _wants_json():
            return jsonify({"ok": True, "message": msg, "snapshot": payload["snapshot"]})
        flash("Player sold to the highest bidder.", "success")
    except Exception as exc:
        if _wants_json():
            return jsonify({"ok": False, "error": str(exc)}), 400
        flash(str(exc), "danger")
    return redirect(url_for("auction"))


@app.route("/mark-unsold/<int:player_id>", methods=["POST"])
@app.route("/api/mark-unsold/<int:player_id>", methods=["POST"])
@admin_required
def mark_unsold(player_id):
    try:
        player_name = _mark_unsold_tx(player_id)
    except ValueError as exc:
        msg = str(exc)
        if _wants_json():
            return jsonify({"ok": False, "error": msg}), 400
        flash(msg, "danger")
        return redirect(url_for("auction"))

    _advance_stage_after_settlement(player_id, auto_start_next=False)
    msg = f"{player_name} marked unsold."
    payload = publish_live_update(
        "unsold", msg, "warning", meta={"player_id": player_id}
    )
    if _wants_json():
        return jsonify({"ok": True, "message": msg, "snapshot": payload["snapshot"]})
    flash("Player marked unsold.", "success")
    return redirect(url_for("auction"))


@app.route("/results")
def results():
    rows = fetch_results_rows()
    team_totals = fetch_team_summaries()
    return render_template("results.html", rows=rows, team_totals=team_totals)


@app.route("/statistics")
def statistics():
    rows = query(
        """SELECT p.player_name, p.role, p.country, p.status,
                  ps.matches_played, ps.runs_scored,
                  ps.wickets_taken, ps.batting_average
        FROM players p
        LEFT JOIN player_statistics ps ON p.player_id=ps.player_id
        ORDER BY ps.runs_scored DESC"""
    )
    return render_template("statistics.html", rows=rows)


@app.route("/api/live")
def api_live():
    return jsonify(build_live_snapshot())


@app.route("/api/stage/start", methods=["POST"])
@admin_required
def api_stage_start():
    ensure_ticker_started()
    data = request.get_json(silent=True) or {}
    req_id = data.get("player_id")
    if req_id is not None:
        player = query(
            "SELECT player_id, player_name FROM players WHERE player_id=%s AND status='available'",
            (int(req_id),),
            one=True,
        )
    else:
        player = query(
            "SELECT player_id, player_name FROM players WHERE status='available' ORDER BY player_id ASC LIMIT 1",
            one=True,
        )
    if not player:
        return jsonify({"ok": False, "error": "No available players to put on the block."}), 400
    stage_manager.start(player["player_id"], player["player_name"])
    msg = f"{player['player_name']} is now ON THE BLOCK!"
    payload = publish_live_update("stage", msg, "info", meta={"player_id": player["player_id"]})
    return jsonify({"ok": True, "message": msg, "snapshot": payload["snapshot"]})


@app.route("/api/stage/pause", methods=["POST"])
@admin_required
def api_stage_pause():
    ensure_ticker_started()
    st = stage_manager.pause_toggle()
    payload = publish_live_update("stage", st["last_event_text"], "info")
    return jsonify({"ok": True, "message": st["last_event_text"], "snapshot": payload["snapshot"]})


@app.route("/api/stage/next", methods=["POST"])
@admin_required
def api_stage_next():
    ensure_ticker_started()
    available = query(
        "SELECT player_id, player_name FROM players WHERE status='available' ORDER BY player_id ASC"
    )
    if not available:
        stage_manager.clear("No available players remaining.")
        payload = publish_live_update("stage", "No available players remaining.", "info")
        return jsonify({"ok": False, "error": "No available players remaining.", "snapshot": payload["snapshot"]}), 400

    curr_id = stage_manager.to_dict().get("player_id")
    ids = [p["player_id"] for p in available]
    if curr_id in ids and len(ids) > 1:
        nxt = available[(ids.index(curr_id) + 1) % len(available)]
    else:
        nxt = available[0]
    stage_manager.start(nxt["player_id"], nxt["player_name"])
    msg = f"Next up: {nxt['player_name']} is ON THE BLOCK!"
    payload = publish_live_update("stage", msg, "info", meta={"player_id": nxt["player_id"]})
    return jsonify({"ok": True, "message": msg, "snapshot": payload["snapshot"]})


@app.route("/api/demo/start", methods=["POST"])
@admin_required
def api_demo_start():
    ensure_ticker_started()
    started = demo_runner.start()
    msg = "Live Demo Simulator started using existing teams & players." if started else "Live Demo Simulator is already running."
    payload = publish_live_update("demo_started", msg, "info")
    return jsonify({"ok": True, "message": msg, "snapshot": payload["snapshot"]})


@app.route("/api/demo/stop", methods=["POST"])
@admin_required
def api_demo_stop():
    stopped = demo_runner.stop()
    msg = "Live Demo Simulator stopped." if stopped else "Live Demo Simulator is not running."
    payload = publish_live_update("demo_stopped", msg, "warning")
    return jsonify({"ok": True, "message": msg, "snapshot": payload["snapshot"]})


@app.route("/api/stream")
def api_stream():
    ensure_ticker_started()

    def generate():
        subscriber_queue = event_bus.subscribe()
        try:
            initial = json.dumps({"snapshot": build_live_snapshot()})
            yield f"event: init\ndata: {initial}\n\n"
            while True:
                try:
                    msg = subscriber_queue.get(timeout=15)
                    yield msg
                except queue.Empty:
                    yield ": keepalive\n\n"
        finally:
            event_bus.unsubscribe(subscriber_queue)

    return Response(
        stream_with_context(generate()),
        mimetype="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "X-Accel-Buffering": "no",
            "Connection": "keep-alive",
        },
    )


@app.route("/health")
def health():
    try:
        query("SELECT 1", one=True)
        return {"status": "ok", "database": "connected"}
    except DBError as exc:
        return {"status": "error", "message": str(exc)}, 500


if __name__ == "__main__":
    app.run(debug=True, threaded=True)
