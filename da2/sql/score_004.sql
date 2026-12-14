ALTER TABLE score.shard ADD UNIQUE(run_id,scope_key);
ALTER TABLE score.evidence_receipt ADD UNIQUE(run_id,scope_key,sequence);
ALTER TABLE score.evidence_chart ADD FOREIGN KEY(run_id,partition_key,scope_key,publication)
 REFERENCES score.evidence_receipt(run_id,partition_key,scope_key,publication);
