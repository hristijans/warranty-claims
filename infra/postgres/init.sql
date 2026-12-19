-- Run by init.sh with psql variables: db_name, owner_user, owner_password, app_user, app_password, ai_user, ai_password.
-- Schema-owner role: migrations only. Application role: runtime, DML only.
CREATE ROLE :"owner_user" LOGIN PASSWORD :'owner_password';
CREATE ROLE :"app_user" LOGIN PASSWORD :'app_password';
-- AI service role: no default privileges. The migration grants it SELECT on the ai_read views and
-- DML on the ai checkpoint tables, and nothing on any business table.
CREATE ROLE :"ai_user" LOGIN PASSWORD :'ai_password';

REVOKE ALL ON DATABASE :"db_name" FROM PUBLIC;
GRANT CONNECT ON DATABASE :"db_name" TO :"owner_user", :"app_user", :"ai_user";
-- Migrations create the ai and ai_read schemas, which needs CREATE on the database.
GRANT CREATE ON DATABASE :"db_name" TO :"owner_user";

REVOKE ALL ON SCHEMA public FROM PUBLIC;
ALTER SCHEMA public OWNER TO :"owner_user";
GRANT USAGE ON SCHEMA public TO :"app_user";

ALTER DEFAULT PRIVILEGES FOR ROLE :"owner_user" IN SCHEMA public
    GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO :"app_user";
ALTER DEFAULT PRIVILEGES FOR ROLE :"owner_user" IN SCHEMA public
    GRANT USAGE, SELECT ON SEQUENCES TO :"app_user";
