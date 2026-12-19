# Supabase connection check

The dedicated GitHub Actions workflow `.github/workflows/supabase-connection-check.yml`
checks that repository Actions secrets `SUPABASE_URL` and
`SUPABASE_SERVICE_ROLE_KEY` are configured and that the server-role credential
can reach the private `ls_virtual_short_trades` and `ls_virtual_short_marks`
tables through the Supabase Data API.

The check requests zero rows and never prints credentials or response bodies.
It does not insert, update, or delete data. It is not a trading workflow.

Credential diagnostics also report only the key format prefix and a sanitized API error message. Never paste the key into logs or chat.

Latest verification run should use the current workflow revision after diagnostic updates.
