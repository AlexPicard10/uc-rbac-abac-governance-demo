-- Unity Catalog "create" privileges for a NON-ADMIN builder group.
-- Run as a METASTORE ADMIN (privileges ON METASTORE can only be granted by one).
-- Prerequisite: the ACCOUNT group exists (01_create_group_and_entitlements.sh) — a group
-- made with SQL `CREATE GROUP` is workspace-local and NOT usable in Unity Catalog.
-- Rename `platform_builders` if you used another GROUP_NAME.
--
-- Rule of thumb: whoever CREATES an object OWNS it, so CREATE CATALOG alone lets the
-- group build and govern its own catalogs/schemas/tables without any further grant.

-- 1) Metastore level: create top-level securables -----------------------------------------
GRANT CREATE CATALOG             ON METASTORE TO `platform_builders`;  -- catalogs (needs metastore storage, or a MANAGED LOCATION it can use)
GRANT CREATE CONNECTION          ON METASTORE TO `platform_builders`;  -- Lakehouse Federation connections
GRANT CREATE STORAGE CREDENTIAL  ON METASTORE TO `platform_builders`;  -- cloud storage credentials
GRANT CREATE EXTERNAL LOCATION   ON METASTORE TO `platform_builders`;  -- external locations (+ needs CREATE EXTERNAL LOCATION on the credential)
GRANT CREATE SERVICE CREDENTIAL  ON METASTORE TO `platform_builders`;  -- credentials for external cloud services
GRANT CREATE SHARE               ON METASTORE TO `platform_builders`;  -- Delta Sharing: shares
GRANT CREATE RECIPIENT           ON METASTORE TO `platform_builders`;  -- Delta Sharing: recipients
GRANT CREATE PROVIDER            ON METASTORE TO `platform_builders`;  -- Delta Sharing: providers
GRANT CREATE CLEAN ROOM          ON METASTORE TO `platform_builders`;  -- clean rooms
GRANT CREATE EXTERNAL METADATA   ON METASTORE TO `platform_builders`;  -- external metadata (custom lineage)
GRANT USE MARKETPLACE ASSETS     ON METASTORE TO `platform_builders`;  -- get Marketplace data products

-- Deliberately NOT granted (security-sensitive — keep with platform admins):
-- GRANT MANAGE ALLOWLIST     ON METASTORE TO `platform_builders`;  -- allowed init scripts / JARs on standard clusters
-- GRANT SET SHARE PERMISSION ON METASTORE TO `platform_builders`;  -- grant recipients access to ANY share

-- 2) (Optional) build inside an EXISTING shared catalog they don't own ----------------------
-- Privileges granted on a catalog inherit to all its current and future schemas.
-- GRANT USE CATALOG, CREATE SCHEMA, USE SCHEMA,
--       CREATE TABLE, CREATE VOLUME, CREATE FUNCTION, CREATE MODEL, CREATE MATERIALIZED VIEW
--   ON CATALOG shared_catalog TO `platform_builders`;

-- 3) (Optional) let them use an existing credential / location they don't own --------------
-- GRANT CREATE EXTERNAL LOCATION                    ON STORAGE CREDENTIAL my_cred   TO `platform_builders`;
-- GRANT CREATE EXTERNAL TABLE, CREATE EXTERNAL VOLUME,
--       CREATE MANAGED STORAGE                      ON EXTERNAL LOCATION my_location TO `platform_builders`;
-- GRANT CREATE FOREIGN CATALOG                      ON CONNECTION my_connection     TO `platform_builders`;

-- 4) Verify ------------------------------------------------------------------------------
SHOW GRANTS `platform_builders` ON METASTORE;
