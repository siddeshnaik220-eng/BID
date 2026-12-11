# AuctionIQ – DBMS Mini Project

AuctionIQ is a classroom-scale player auction web application built with Python Flask, MySQL, HTML, CSS and Bootstrap.

## Features
- Team and player registration
- Player statistics and auction sets
- Bid placement with minimum-increment and purse validation
- Admin-only sale finalization to the highest bidder
- Sold/unsold status and auction result reports
- Password hashing, parameterized SQL, and transaction rollback on failed bids/sales
- SQL view, trigger, joins, grouping, sorting and transaction examples

## Requirements
- Python 3.10+
- MySQL Server 8.0+
- VS Code or another editor

## Setup

1. Create a MySQL database and tables:
   - Open MySQL Workbench.
   - Run `schema.sql`.
   - Then run `seed.sql` to add demonstration teams, players, sets and statistics.

2. Configure the app:
   - Copy `.env.example` to `.env`.
   - Enter your local MySQL username and password in `.env`.
   - Change `FLASK_SECRET_KEY` to a long random value.
   - Do not upload `.env` to public repositories.

3. Install dependencies from the project folder:
   ```bash
   python -m venv venv
   # Windows:
   venv\\Scripts\\activate
   # macOS/Linux:
   source venv/bin/activate
   pip install -r requirements.txt
   ```

4. Run:
   ```bash
   python app.py
   ```
   Open `http://127.0.0.1:5000`.

5. Create an account using Register. To finalize sales, promote your own account to admin in MySQL Workbench:
   ```sql
   USE AuctionIQ;
   UPDATE users SET role='admin' WHERE username='YOUR_USERNAME';
   ```
   Sign out and sign back in so the admin role refreshes in the session.

## Suggested demo sequence
1. Show dashboard counts.
2. Add a team and a player.
3. Place two bids on one player, increasing the second bid by at least ₹50,000.
4. Sign in as admin and choose “Sell to highest bidder”.
5. Open Results to show the winning team, sale price and updated remaining purse.
6. Open Statistics and show player/team reports.
7. Run `queries.sql` in Workbench to demonstrate SQL statements, joins, GROUP BY, ORDER BY, view and COMMIT/ROLLBACK.

## Important notes
- Sample names and statistics are fictional demonstration data.
- Bids are recorded as auction history; sale finalization deducts the winning bid from the team's purse.
- This is an educational prototype, not a production auction service. Before real deployment, add CSRF protection, stronger role/permission management, audit logging, rate limiting, secure production configuration, and thorough concurrency/security testing.
- MySQL's `CREATE OR REPLACE VIEW` syntax is used in `schema.sql`; the trigger is created once. If re-running the schema after the trigger already exists, drop the trigger first:
  `DROP TRIGGER IF EXISTS after_player_sale;`
