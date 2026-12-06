-- Every create replays its first answer for a repeated idempotency key (API-015). Creates whose
-- result is not one stored row (an attachment, a message, a saved view) keep the response here;
-- item and project creates leave it NULL and re-read the row by target_id.
ALTER TABLE idempotency_keys ADD COLUMN response TEXT;
