CREATE EXTENSION IF NOT EXISTS mobilitydb CASCADE;

CREATE TABLE trajectories (
    trajectory_id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    dataset_id INT NOT NULL,
    vehicle_id VARCHAR(100) NOT NULL,
    vehicle_type VARCHAR(32) NOT NULL,
    trip tgeompoint(Sequence, Point, 4326) NOT NULL,

    FOREIGN KEY (dataset_id) REFERENCES datasets (dataset_id) ON DELETE CASCADE
);