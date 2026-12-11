CREATE DATABASE IF NOT EXISTS AuctionIQ;
USE AuctionIQ;

CREATE TABLE IF NOT EXISTS teams (
    team_id INT AUTO_INCREMENT PRIMARY KEY,
    team_name VARCHAR(100) NOT NULL UNIQUE,
    owner_name VARCHAR(100),
    purse DECIMAL(12,2) NOT NULL DEFAULT 10000000.00,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS users (
    user_id INT AUTO_INCREMENT PRIMARY KEY,
    username VARCHAR(50) NOT NULL UNIQUE,
    email VARCHAR(120) NOT NULL UNIQUE,
    password_hash VARCHAR(255) NOT NULL,
    role ENUM('admin','team','player','viewer') NOT NULL DEFAULT 'viewer',
    team_id INT NULL,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (team_id) REFERENCES teams(team_id) ON DELETE SET NULL
);

CREATE TABLE IF NOT EXISTS auction_sets (
    set_id INT AUTO_INCREMENT PRIMARY KEY,
    set_name VARCHAR(100) NOT NULL,
    description TEXT,
    status ENUM('upcoming','active','completed') DEFAULT 'upcoming'
);

CREATE TABLE IF NOT EXISTS players (
    player_id INT AUTO_INCREMENT PRIMARY KEY,
    player_name VARCHAR(100) NOT NULL,
    age INT,
    country VARCHAR(60),
    role VARCHAR(50),
    base_price DECIMAL(12,2) NOT NULL DEFAULT 100000.00,
    set_id INT,
    status ENUM('available','sold','unsold') DEFAULT 'available',
    FOREIGN KEY (set_id) REFERENCES auction_sets(set_id) ON DELETE SET NULL
);

CREATE TABLE IF NOT EXISTS player_statistics (
    stat_id INT AUTO_INCREMENT PRIMARY KEY,
    player_id INT NOT NULL UNIQUE,
    matches_played INT DEFAULT 0,
    runs_scored INT DEFAULT 0,
    wickets_taken INT DEFAULT 0,
    batting_average DECIMAL(6,2) DEFAULT 0,
    FOREIGN KEY (player_id) REFERENCES players(player_id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS bids (
    bid_id INT AUTO_INCREMENT PRIMARY KEY,
    player_id INT NOT NULL,
    team_id INT NOT NULL,
    bid_amount DECIMAL(12,2) NOT NULL,
    bid_time TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (player_id) REFERENCES players(player_id) ON DELETE CASCADE,
    FOREIGN KEY (team_id) REFERENCES teams(team_id) ON DELETE CASCADE,
    INDEX idx_player_bid (player_id, bid_amount)
);

CREATE TABLE IF NOT EXISTS sold_players (
    sale_id INT AUTO_INCREMENT PRIMARY KEY,
    player_id INT NOT NULL UNIQUE,
    team_id INT NOT NULL,
    sold_price DECIMAL(12,2) NOT NULL,
    sold_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (player_id) REFERENCES players(player_id),
    FOREIGN KEY (team_id) REFERENCES teams(team_id)
);

CREATE OR REPLACE VIEW auction_summary AS
SELECT p.player_id, p.player_name, p.role, p.base_price, p.status,
       t.team_name AS sold_to, sp.sold_price
FROM players p
LEFT JOIN sold_players sp ON p.player_id = sp.player_id
LEFT JOIN teams t ON sp.team_id = t.team_id;

DELIMITER //
CREATE TRIGGER after_player_sale
AFTER INSERT ON sold_players
FOR EACH ROW
BEGIN
    UPDATE players SET status = 'sold' WHERE player_id = NEW.player_id;
END//
DELIMITER ;
