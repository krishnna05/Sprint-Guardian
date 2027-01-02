-- Keep the credential lock through a review without giving the API UPDATE rights.
-- SQL-standard bodies resolve the table at creation, before the restricted search path.
CREATE FUNCTION active_credential(request_digest bytea)
RETURNS TABLE(actor text, project_scope text, role text)
LANGUAGE SQL SECURITY DEFINER
SET search_path = pg_catalog, pg_temp
BEGIN ATOMIC
    SELECT c.actor, c.project_scope, c.role FROM review_credentials c
    WHERE c.token_digest = request_digest AND c.expires_at > clock_timestamp()
    FOR SHARE;
END;
REVOKE ALL ON FUNCTION active_credential(bytea) FROM PUBLIC;
