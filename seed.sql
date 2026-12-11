USE AuctionIQ;

INSERT IGNORE INTO teams (team_name, owner_name, purse) VALUES
('Bengaluru Blasters','Aarav Rao',10000000),
('Mumbai Mavericks','Ishaan Shah',10000000),
('Chennai Chargers','Kavin Kumar',10000000),
('Delhi Dynamos','Reyansh Mehta',10000000);

INSERT INTO auction_sets (set_name, description, status)
SELECT 'Marquee Players','Top-rated players in the opening set','active'
WHERE NOT EXISTS (SELECT 1 FROM auction_sets WHERE set_name='Marquee Players');

INSERT INTO auction_sets (set_name, description, status)
SELECT 'All-Rounders','Batting and bowling all-rounders','upcoming'
WHERE NOT EXISTS (SELECT 1 FROM auction_sets WHERE set_name='All-Rounders');

INSERT INTO players (player_name,age,country,role,base_price,set_id)
SELECT 'Arjun Nair',25,'India','Batter',500000,set_id FROM auction_sets WHERE set_name='Marquee Players'
AND NOT EXISTS (SELECT 1 FROM players WHERE player_name='Arjun Nair');
INSERT INTO players (player_name,age,country,role,base_price,set_id)
SELECT 'Dev Malhotra',28,'India','Fast Bowler',400000,set_id FROM auction_sets WHERE set_name='Marquee Players'
AND NOT EXISTS (SELECT 1 FROM players WHERE player_name='Dev Malhotra');
INSERT INTO players (player_name,age,country,role,base_price,set_id)
SELECT 'Noah Williams',26,'Australia','All-Rounder',600000,set_id FROM auction_sets WHERE set_name='All-Rounders'
AND NOT EXISTS (SELECT 1 FROM players WHERE player_name='Noah Williams');

INSERT IGNORE INTO player_statistics (player_id,matches_played,runs_scored,wickets_taken,batting_average)
SELECT player_id,42,1250,3,34.72 FROM players WHERE player_name='Arjun Nair';
INSERT IGNORE INTO player_statistics (player_id,matches_played,runs_scored,wickets_taken,batting_average)
SELECT player_id,31,180,48,12.00 FROM players WHERE player_name='Dev Malhotra';
INSERT IGNORE INTO player_statistics (player_id,matches_played,runs_scored,wickets_taken,batting_average)
SELECT player_id,55,980,27,29.40 FROM players WHERE player_name='Noah Williams';
