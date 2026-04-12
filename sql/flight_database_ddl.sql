-- Region Table
CREATE TABLE region (
    region_code VARCHAR(10) PRIMARY KEY,
    region_name VARCHAR(100) NOT NULL UNIQUE
);

-- Airline Table
CREATE TABLE airline (
    id INT PRIMARY KEY,
    code VARCHAR(10) UNIQUE,
    name VARCHAR(100) NOT NULL,
    region_code VARCHAR(10),
    CONSTRAINT cons_airline_region FOREIGN KEY (region_code) REFERENCES region(region_code)
);

-- Airport Table
CREATE TABLE airport (
    id INT PRIMARY KEY,
    iata_code VARCHAR(10) UNIQUE NOT NULL,
    name VARCHAR(255) NOT NULL,
    city VARCHAR(100),
    region_code VARCHAR(10),
    latitude DECIMAL(10, 6),
    longitude DECIMAL(10, 6),
    altitude INT,
    timezone_offset DECIMAL(4, 2),
    timezone_dst CHAR(1),
    timezone_region VARCHAR(100),
    CONSTRAINT cons_airport_region FOREIGN KEY (region_code) REFERENCES region(region_code)
);

-- 4. Passenger Table
CREATE TABLE passenger (
    id INT PRIMARY KEY,
    name VARCHAR(100) NOT NULL,
    age INT,
    gender VARCHAR(20),
    mobile_number VARCHAR(20) UNIQUE
);

-- Flight Route Table (Extracted from Tickets)
CREATE TABLE flight_route (
    route_id INT PRIMARY KEY AUTO_INCREMENT,
    flight_number VARCHAR(20) NOT NULL,
    airline_id INT,
    source_airport_code VARCHAR(10),
    destination_airport_code VARCHAR(10),
    CONSTRAINT uk_flight_route UNIQUE (flight_number, source_airport_code, destination_airport_code),
    CONSTRAINT fk_route_airline FOREIGN KEY (airline_id) REFERENCES airline(id),
    CONSTRAINT fk_route_source FOREIGN KEY (source_airport_code) REFERENCES airport(iata_code),
    CONSTRAINT fk_route_dest FOREIGN KEY (destination_airport_code) REFERENCES airport(iata_code)
);

-- Flight Ticket Table (Instance of a Flight Route)
CREATE TABLE flight_ticket (
    ticket_id INT PRIMARY KEY AUTO_INCREMENT,
    route_id INT NOT NULL,
    departure_date DATE NOT NULL,
    departure_time TIME NOT NULL,
    arrival_date DATE NOT NULL,
    arrival_time TIME NOT NULL,
    business_price DECIMAL(10, 2),
    business_remain INT,
    economy_price DECIMAL(10, 2),
    economy_remain INT,
    CONSTRAINT fk_ticket_route FOREIGN KEY (route_id) REFERENCES flight_route(route_id)
);

-- Ticket Order Table (New Table)
CREATE TABLE ticket_order (
    order_id INT PRIMARY KEY AUTO_INCREMENT,
    passenger_id INT NOT NULL,
    ticket_id INT NOT NULL,
    cabin_class VARCHAR(20) NOT NULL,
    booking_time TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    status VARCHAR(20) DEFAULT 'BOOKED',
    CONSTRAINT fk_order_passenger FOREIGN KEY (passenger_id) REFERENCES passenger(id),
    CONSTRAINT fk_order_ticket FOREIGN KEY (ticket_id) REFERENCES flight_ticket(ticket_id)
);
