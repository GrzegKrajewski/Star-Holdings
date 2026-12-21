-- audit: every insert, update and delete in crm and app, with who acted and why.
-- Writers set app.actor and app.reason at the start of each transaction (app/db.py, tx()).
-- Run by db/seed.py after every crm and app table exists, so each one gets the triggers.

CREATE TABLE audit.zmiana (
    id        bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    schemat   text        NOT NULL,
    tabela    text        NOT NULL,
    operacja  text        NOT NULL,
    klucz     jsonb,
    stare     jsonb,
    nowe      jsonb,
    aktor     text        NOT NULL,
    powod     text,
    czas      timestamptz NOT NULL DEFAULT now()                -- real time, not the demo clock
);
CREATE INDEX ix_zmiana_tabela ON audit.zmiana (schemat, tabela, czas);

CREATE FUNCTION audit.zapisz_zmiane() RETURNS trigger
LANGUAGE plpgsql AS $$
DECLARE
    przed  jsonb := CASE WHEN TG_OP <> 'INSERT' THEN to_jsonb(OLD) END;
    po     jsonb := CASE WHEN TG_OP <> 'DELETE' THEN to_jsonb(NEW) END;
    klucz  jsonb;
BEGIN
    IF TG_TABLE_SCHEMA = 'app' AND TG_TABLE_NAME = 'plik' THEN   -- the row without the file's bytes
        przed := przed - 'dane';
        po := po - 'dane';
    END IF;
    IF TG_OP = 'UPDATE' AND przed IS NOT DISTINCT FROM po THEN
        RETURN NULL;
    END IF;
    SELECT jsonb_object_agg(a.attname, COALESCE(po, przed) -> a.attname)
      INTO klucz
      FROM pg_index i
      JOIN pg_attribute a ON a.attrelid = i.indrelid AND a.attnum = ANY (i.indkey)
     WHERE i.indrelid = TG_RELID AND i.indisprimary;
    INSERT INTO audit.zmiana (schemat, tabela, operacja, klucz, stare, nowe, aktor, powod)
    VALUES (TG_TABLE_SCHEMA, TG_TABLE_NAME, TG_OP, klucz, przed, po,
            COALESCE(NULLIF(current_setting('app.actor', true), ''), 'db:' || session_user),
            NULLIF(current_setting('app.reason', true), ''));
    RETURN NULL;
END $$;

-- Rows are never deleted (CLAUDE.md): soft-delete instead. Resetuj demo drops the schemas.
CREATE FUNCTION audit.bez_usuwania() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    RAISE EXCEPTION '%.%: usuwanie jest wyłączone, oznacz rekord jako usunięty', TG_TABLE_SCHEMA, TG_TABLE_NAME;
END $$;

-- Events and the audit log only grow.
CREATE FUNCTION audit.tylko_dopisywanie() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    RAISE EXCEPTION '%.%: tylko dopisywanie, % jest niedozwolone', TG_TABLE_SCHEMA, TG_TABLE_NAME, TG_OP;
END $$;

DO $$
DECLARE t record;
BEGIN
    FOR t IN
        SELECT table_schema, table_name
          FROM information_schema.tables
         WHERE table_schema IN ('crm', 'app') AND table_type = 'BASE TABLE'
    LOOP
        EXECUTE format('CREATE TRIGGER bez_usuwania BEFORE DELETE ON %I.%I '
                       'FOR EACH ROW EXECUTE FUNCTION audit.bez_usuwania()', t.table_schema, t.table_name);
        -- The event log is its own record; the AI cache is derived data.
        IF NOT (t.table_schema = 'app' AND t.table_name IN ('zdarzenie', 'ai_cache')) THEN
            EXECUTE format('CREATE TRIGGER zz_audyt AFTER INSERT OR UPDATE OR DELETE ON %I.%I '
                           'FOR EACH ROW EXECUTE FUNCTION audit.zapisz_zmiane()', t.table_schema, t.table_name);
        END IF;
    END LOOP;
END $$;

CREATE TRIGGER tylko_dopisywanie BEFORE UPDATE OR DELETE ON app.zdarzenie
    FOR EACH ROW EXECUTE FUNCTION audit.tylko_dopisywanie();
CREATE TRIGGER tylko_dopisywanie_truncate BEFORE TRUNCATE ON app.zdarzenie
    FOR EACH STATEMENT EXECUTE FUNCTION audit.tylko_dopisywanie();
CREATE TRIGGER tylko_dopisywanie BEFORE UPDATE OR DELETE ON audit.zmiana
    FOR EACH ROW EXECUTE FUNCTION audit.tylko_dopisywanie();
CREATE TRIGGER tylko_dopisywanie_truncate BEFORE TRUNCATE ON audit.zmiana
    FOR EACH STATEMENT EXECUTE FUNCTION audit.tylko_dopisywanie();
