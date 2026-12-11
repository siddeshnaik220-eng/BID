USE AuctionIQ;

-- 1. SELECT: list all available players
SELECT * FROM players WHERE status='available';

-- 2. JOIN: player details with auction set
SELECT p.player_name, p.role, a.set_name
FROM players p LEFT JOIN auction_sets a ON p.set_id=a.set_id;

-- 3. GROUP BY: number of players by role
SELECT role, COUNT(*) AS player_count
FROM players GROUP BY role;

-- 4. ORDER BY: players from highest base price to lowest
SELECT player_name, base_price FROM players ORDER BY base_price DESC;

-- 5. Highest bid for each player
SELECT p.player_name, MAX(b.bid_amount) AS highest_bid
FROM players p LEFT JOIN bids b ON p.player_id=b.player_id
GROUP BY p.player_id,p.player_name;

-- 6. VIEW: auction summary
SELECT * FROM auction_summary;

-- 7. UPDATE example (run only when appropriate)
-- UPDATE players SET base_price=550000 WHERE player_name='Arjun Nair';

-- 8. DELETE example (run only when appropriate)
-- DELETE FROM bids WHERE bid_id=123;

-- 9. Transaction example: demonstrate COMMIT
START TRANSACTION;
UPDATE teams SET purse=purse-100000 WHERE team_id=1;
COMMIT;

-- 10. Transaction example: demonstrate ROLLBACK (no lasting change)
START TRANSACTION;
UPDATE teams SET purse=purse-100000 WHERE team_id=1;
ROLLBACK;
