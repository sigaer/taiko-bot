-- The PG calculation slot spans a cold recommendation build. Only this service in this DB.
ALTER ROLE taiko_bot IN DATABASE taiko_da2 SET idle_in_transaction_session_timeout='120s';
