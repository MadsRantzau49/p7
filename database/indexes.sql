\set ON_ERROR_STOP on

SET maintenance_work_mem = '1GB';

CREATE INDEX idx_trajectories_trip ON trajectories USING GIST (trip);
CREATE INDEX idx_trajectories_dataset ON trajectories (dataset_id);

VACUUM ANALYZE trajectories;