#!/bin/sh
# Runs once when the Postgres volume is first created (docker-entrypoint-initdb.d).
set -e
psql -v ON_ERROR_STOP=1 -U "$POSTGRES_USER" -c "ALTER SYSTEM SET max_connections = 400;"
for svc in identity patient staff appointment emr lab pharmacy billing bed notification agent broker; do
  psql -v ON_ERROR_STOP=1 -U "$POSTGRES_USER" <<SQL
CREATE ROLE ${svc}_svc LOGIN PASSWORD '${SERVICE_DB_PASSWORD}';
CREATE DATABASE ${svc}_db OWNER ${svc}_svc;
REVOKE ALL ON DATABASE ${svc}_db FROM PUBLIC;
SQL
done
# Every service writes events to the shared local broker database (stand-in for Service Bus).
for svc in identity patient staff appointment emr lab pharmacy billing bed notification agent; do
  psql -v ON_ERROR_STOP=1 -U "$POSTGRES_USER" -c "GRANT CONNECT ON DATABASE broker_db TO ${svc}_svc;"
  psql -v ON_ERROR_STOP=1 -U "$POSTGRES_USER" -d broker_db -c "GRANT USAGE, CREATE ON SCHEMA public TO ${svc}_svc;"
done
psql -v ON_ERROR_STOP=1 -U "$POSTGRES_USER" -d broker_db -c "ALTER DEFAULT PRIVILEGES FOR ROLE broker_svc, identity_svc, patient_svc, staff_svc, appointment_svc, emr_svc, lab_svc, pharmacy_svc, billing_svc, bed_svc, notification_svc, agent_svc IN SCHEMA public GRANT ALL ON TABLES TO PUBLIC; ALTER DEFAULT PRIVILEGES FOR ROLE broker_svc, identity_svc, patient_svc, staff_svc, appointment_svc, emr_svc, lab_svc, pharmacy_svc, billing_svc, bed_svc, notification_svc, agent_svc IN SCHEMA public GRANT ALL ON SEQUENCES TO PUBLIC;"
