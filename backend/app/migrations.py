from __future__ import annotations

from collections.abc import Callable

from sqlalchemy import inspect, text

MigrationFn = Callable[[object], None]


def _table_names(sync_conn) -> set[str]:
    return set(inspect(sync_conn).get_table_names())


def _column_names(sync_conn, table: str) -> set[str]:
    return {c["name"] for c in inspect(sync_conn).get_columns(table)}


def _ensure_schema_migrations(sync_conn) -> None:
    sync_conn.execute(
        text(
            """
            CREATE TABLE IF NOT EXISTS schema_migrations (
              version TEXT PRIMARY KEY,
              applied_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
            """
        )
    )
    # Ранние версии приложения создавали version как VARCHAR(32). Идентификаторы
    # новых миграций длиннее, поэтому старую служебную таблицу нужно расширить
    # до попытки отметить миграцию как применённую.
    if sync_conn.dialect.name == "postgresql":
        sync_conn.execute(
            text("ALTER TABLE schema_migrations ALTER COLUMN version TYPE TEXT")
        )


def _is_applied(sync_conn, version: str) -> bool:
    r = sync_conn.execute(
        text("SELECT 1 FROM schema_migrations WHERE version = :v LIMIT 1"),
        {"v": version},
    )
    return r.first() is not None


def _mark_applied(sync_conn, version: str) -> None:
    sync_conn.execute(text("INSERT INTO schema_migrations(version) VALUES (:v)"), {"v": version})


def _pg_try_execute(sync_conn, sql: str) -> bool:
    """Optional DDL that must not abort the outer PostgreSQL transaction on failure.

    Bare ``try/except`` around ``execute`` is not enough: Postgres leaves the
    transaction in an aborted state until ROLLBACK / ROLLBACK TO SAVEPOINT.
    """
    if sync_conn.dialect.name == "postgresql":
        sync_conn.execute(text("SAVEPOINT corax_optional_ddl"))
        try:
            sync_conn.execute(text(sql))
        except Exception:
            sync_conn.execute(text("ROLLBACK TO SAVEPOINT corax_optional_ddl"))
            return False
        sync_conn.execute(text("RELEASE SAVEPOINT corax_optional_ddl"))
        return True
    try:
        sync_conn.execute(text(sql))
        return True
    except Exception:
        return False


def _migrate_tags_color_column(sync_conn) -> None:
    cols = _column_names(sync_conn, "tags")
    if "color" in cols:
        return
    sync_conn.execute(text("ALTER TABLE tags ADD COLUMN color VARCHAR(16)"))


def _migrate_computers_columns(sync_conn) -> None:
    cols = _column_names(sync_conn, "computers")
    patch_sql = {
        "location": "ALTER TABLE computers ADD COLUMN location VARCHAR(255)",
        "gpu_name": "ALTER TABLE computers ADD COLUMN gpu_name VARCHAR(512)",
        "memory_used_percent": "ALTER TABLE computers ADD COLUMN memory_used_percent INTEGER",
        "motherboard_manufacturer": "ALTER TABLE computers ADD COLUMN motherboard_manufacturer VARCHAR(255)",
        "motherboard_product": "ALTER TABLE computers ADD COLUMN motherboard_product VARCHAR(255)",
        "disks_json": "ALTER TABLE computers ADD COLUMN disks_json TEXT",
    }
    for key, sql in patch_sql.items():
        if key not in cols:
            sync_conn.execute(text(sql))


def _migrate_service_requests_columns(sync_conn) -> None:
    cols = _column_names(sync_conn, "service_requests")
    patch_sql = {
        "glpi_id": "ALTER TABLE service_requests ADD COLUMN glpi_id INTEGER",
        "glpi_status": "ALTER TABLE service_requests ADD COLUMN glpi_status VARCHAR(64)",
        "glpi_priority": "ALTER TABLE service_requests ADD COLUMN glpi_priority VARCHAR(64)",
        "glpi_updated_at": "ALTER TABLE service_requests ADD COLUMN glpi_updated_at TIMESTAMP",
        "external_source": "ALTER TABLE service_requests ADD COLUMN external_source VARCHAR(32)",
        "external_id": "ALTER TABLE service_requests ADD COLUMN external_id VARCHAR(128)",
        "external_url": "ALTER TABLE service_requests ADD COLUMN external_url VARCHAR(512)",
        "external_payload_json": "ALTER TABLE service_requests ADD COLUMN external_payload_json TEXT",
        "requester_name": "ALTER TABLE service_requests ADD COLUMN requester_name VARCHAR(255)",
        "category": "ALTER TABLE service_requests ADD COLUMN category VARCHAR(255)",
        "location": "ALTER TABLE service_requests ADD COLUMN location VARCHAR(255)",
    }
    for key, sql in patch_sql.items():
        if key not in cols:
            sync_conn.execute(text(sql))
    sync_conn.execute(text("CREATE INDEX IF NOT EXISTS ix_service_requests_glpi_id ON service_requests (glpi_id)"))
    sync_conn.execute(
        text("CREATE INDEX IF NOT EXISTS ix_service_requests_external_source ON service_requests (external_source)")
    )
    sync_conn.execute(text("CREATE INDEX IF NOT EXISTS ix_service_requests_external_id ON service_requests (external_id)"))


def _migrate_service_request_ticket_no(sync_conn) -> None:
    cols = _column_names(sync_conn, "service_requests")
    if "ticket_no" not in cols:
        sync_conn.execute(text("ALTER TABLE service_requests ADD COLUMN ticket_no INTEGER"))
    sync_conn.execute(
        text(
            "CREATE UNIQUE INDEX IF NOT EXISTS ix_service_requests_ticket_no "
            "ON service_requests (ticket_no) WHERE ticket_no IS NOT NULL"
        )
    )
    pending = sync_conn.execute(
        text(
            """
            SELECT id FROM service_requests
            WHERE ticket_no IS NULL
              AND (
                closed_at IS NOT NULL
                OR status IN ('done', 'cancelled')
              )
            ORDER BY COALESCE(closed_at, updated_at, created_at) ASC, id ASC
            """
        )
    ).fetchall()
    if not pending:
        return
    max_row = sync_conn.execute(text("SELECT MAX(ticket_no) FROM service_requests")).first()
    n = int(max_row[0] or 0)
    for (rid,) in pending:
        n += 1
        sync_conn.execute(
            text("UPDATE service_requests SET ticket_no = :no WHERE id = :id"),
            {"no": n, "id": rid},
        )


def _migrate_service_request_templates_columns(sync_conn) -> None:
    cols = _column_names(sync_conn, "service_request_templates")
    patch_sql = {
        "requester_name": "ALTER TABLE service_request_templates ADD COLUMN requester_name VARCHAR(255)",
        "category": "ALTER TABLE service_request_templates ADD COLUMN category VARCHAR(255)",
    }
    for key, sql in patch_sql.items():
        if key not in cols:
            sync_conn.execute(text(sql))


def _migrate_ldap_config_columns(sync_conn) -> None:
    cols = _column_names(sync_conn, "ldap_config")
    if "allow_anonymous" not in cols:
        sync_conn.execute(text("ALTER TABLE ldap_config ADD COLUMN allow_anonymous BOOLEAN DEFAULT FALSE"))


def _migrate_users_columns(sync_conn) -> None:
    cols = _column_names(sync_conn, "users")
    patch_sql = {
        "is_ldap": "ALTER TABLE users ADD COLUMN is_ldap BOOLEAN DEFAULT FALSE",
        "role": "ALTER TABLE users ADD COLUMN role VARCHAR(16) DEFAULT 'observer'",
    }
    for key, sql in patch_sql.items():
        if key not in cols:
            sync_conn.execute(text(sql))
    sync_conn.execute(
        text(
            "UPDATE users SET role = CASE "
            "WHEN role IS NULL OR TRIM(role) = '' THEN 'observer' "
            "WHEN lower(role) NOT IN ('observer','editor','directory') THEN 'observer' "
            "ELSE lower(role) END"
        )
    )


def _migrate_users_avatar_columns(sync_conn) -> None:
    cols = _column_names(sync_conn, "users")
    patch_sql = {
        "avatar_emoji": "ALTER TABLE users ADD COLUMN avatar_emoji VARCHAR(32)",
        "avatar_bg": "ALTER TABLE users ADD COLUMN avatar_bg VARCHAR(16)",
        "avatar_data": "ALTER TABLE users ADD COLUMN avatar_data TEXT",
    }
    for key, sql in patch_sql.items():
        if key not in cols:
            sync_conn.execute(text(sql))


def _migrate_users_avatar_data(sync_conn) -> None:
    cols = _column_names(sync_conn, "users")
    if "avatar_data" not in cols:
        sync_conn.execute(text("ALTER TABLE users ADD COLUMN avatar_data TEXT"))


def _migrate_users_token_version(sync_conn) -> None:
    cols = _column_names(sync_conn, "users")
    if "token_version" in cols:
        return
    sync_conn.execute(text("ALTER TABLE users ADD COLUMN token_version INTEGER NOT NULL DEFAULT 0"))


def _migrate_users_must_change_password(sync_conn) -> None:
    cols = _column_names(sync_conn, "users")
    if "must_change_password" in cols:
        return
    sync_conn.execute(
        text("ALTER TABLE users ADD COLUMN must_change_password BOOLEAN NOT NULL DEFAULT FALSE")
    )


def _migrate_calendar_day_marks(sync_conn) -> None:
    if "calendar_day_marks" in _table_names(sync_conn):
        return
    if sync_conn.dialect.name == "sqlite":
        ddl = """
            CREATE TABLE calendar_day_marks (
              id INTEGER PRIMARY KEY AUTOINCREMENT,
              kind VARCHAR(16) NOT NULL,
              title VARCHAR(255) NOT NULL DEFAULT '',
              start_date DATE NOT NULL,
              end_date DATE NOT NULL,
              visibility VARCHAR(16) NOT NULL DEFAULT 'private',
              weekdays VARCHAR(32) NOT NULL DEFAULT '',
              month_days VARCHAR(96) NOT NULL DEFAULT '',
              exceptions_json TEXT NOT NULL DEFAULT '[]',
              owner_user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
              created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
              updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
            """
    else:
        ddl = """
            CREATE TABLE calendar_day_marks (
              id SERIAL PRIMARY KEY,
              kind VARCHAR(16) NOT NULL,
              title VARCHAR(255) NOT NULL DEFAULT '',
              start_date DATE NOT NULL,
              end_date DATE NOT NULL,
              visibility VARCHAR(16) NOT NULL DEFAULT 'private',
              weekdays VARCHAR(32) NOT NULL DEFAULT '',
              month_days VARCHAR(96) NOT NULL DEFAULT '',
              exceptions_json TEXT NOT NULL DEFAULT '[]',
              owner_user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
              created_at TIMESTAMPTZ DEFAULT NOW(),
              updated_at TIMESTAMPTZ DEFAULT NOW()
            )
            """
    sync_conn.execute(text(ddl))
    sync_conn.execute(text("CREATE INDEX IF NOT EXISTS ix_calendar_day_marks_kind ON calendar_day_marks (kind)"))
    sync_conn.execute(
        text("CREATE INDEX IF NOT EXISTS ix_calendar_day_marks_start ON calendar_day_marks (start_date)")
    )
    sync_conn.execute(text("CREATE INDEX IF NOT EXISTS ix_calendar_day_marks_end ON calendar_day_marks (end_date)"))
    sync_conn.execute(
        text("CREATE INDEX IF NOT EXISTS ix_calendar_day_marks_visibility ON calendar_day_marks (visibility)")
    )
    sync_conn.execute(
        text("CREATE INDEX IF NOT EXISTS ix_calendar_day_marks_owner ON calendar_day_marks (owner_user_id)")
    )


def _migrate_calendar_day_marks_rules(sync_conn) -> None:
    if "calendar_day_marks" not in _table_names(sync_conn):
        return
    cols = _column_names(sync_conn, "calendar_day_marks")
    if "weekdays" not in cols:
        sync_conn.execute(
            text("ALTER TABLE calendar_day_marks ADD COLUMN weekdays VARCHAR(32) NOT NULL DEFAULT ''")
        )
    if "exceptions_json" not in cols:
        sync_conn.execute(
            text("ALTER TABLE calendar_day_marks ADD COLUMN exceptions_json TEXT NOT NULL DEFAULT '[]'")
        )


def _migrate_calendar_day_marks_month_days(sync_conn) -> None:
    if "calendar_day_marks" not in _table_names(sync_conn):
        return
    cols = _column_names(sync_conn, "calendar_day_marks")
    if "month_days" in cols:
        return
    sync_conn.execute(
        text("ALTER TABLE calendar_day_marks ADD COLUMN month_days VARCHAR(96) NOT NULL DEFAULT ''")
    )


def _migrate_calendar_day_marks_color(sync_conn) -> None:
    if "calendar_day_marks" not in _table_names(sync_conn):
        return
    cols = _column_names(sync_conn, "calendar_day_marks")
    if "color" in cols:
        return
    sync_conn.execute(text("ALTER TABLE calendar_day_marks ADD COLUMN color VARCHAR(16)"))


def _migrate_users_remote_assist_policy(sync_conn) -> None:
    cols = _column_names(sync_conn, "users")
    patch_sql = {
        "remote_assist_mode": "ALTER TABLE users ADD COLUMN remote_assist_mode VARCHAR(16) DEFAULT 'all'",
        "remote_assist_tag_ids_json": "ALTER TABLE users ADD COLUMN remote_assist_tag_ids_json TEXT DEFAULT '[]'",
        "remote_assist_computer_ids_json": (
            "ALTER TABLE users ADD COLUMN remote_assist_computer_ids_json TEXT DEFAULT '[]'"
        ),
    }
    for key, sql in patch_sql.items():
        if key not in cols:
            sync_conn.execute(text(sql))
    sync_conn.execute(
        text(
            "UPDATE users SET remote_assist_mode = 'all' "
            "WHERE remote_assist_mode IS NULL OR TRIM(remote_assist_mode) = ''"
        )
    )
    sync_conn.execute(
        text(
            "UPDATE users SET remote_assist_tag_ids_json = '[]' "
            "WHERE remote_assist_tag_ids_json IS NULL"
        )
    )
    sync_conn.execute(
        text(
            "UPDATE users SET remote_assist_computer_ids_json = '[]' "
            "WHERE remote_assist_computer_ids_json IS NULL"
        )
    )


def _migrate_users_linked_directory(sync_conn) -> None:
    cols = _column_names(sync_conn, "users")
    if "linked_directory_user_id" not in cols:
        sync_conn.execute(
            text("ALTER TABLE users ADD COLUMN linked_directory_user_id INTEGER")
        )
    # FK + index — best-effort (SQLite/Postgres).
    try:
        sync_conn.execute(
            text(
                "CREATE INDEX IF NOT EXISTS ix_users_linked_directory_user_id "
                "ON users (linked_directory_user_id)"
            )
        )
    except Exception:
        pass
    if sync_conn.dialect.name == "postgresql":
        try:
            sync_conn.execute(
                text(
                    "ALTER TABLE users DROP CONSTRAINT IF EXISTS "
                    "fk_users_linked_directory_user_id"
                )
            )
            sync_conn.execute(
                text(
                    "ALTER TABLE users ADD CONSTRAINT fk_users_linked_directory_user_id "
                    "FOREIGN KEY (linked_directory_user_id) REFERENCES users(id) "
                    "ON DELETE SET NULL"
                )
            )
        except Exception:
            pass


def _migrate_monitors_table(sync_conn) -> None:
    if "monitors" in _table_names(sync_conn):
        return
    sync_conn.execute(
        text(
            """
            CREATE TABLE monitors (
              id SERIAL PRIMARY KEY,
              name VARCHAR(255) NOT NULL,
              manufacturer VARCHAR(255),
              model VARCHAR(255),
              serial_number VARCHAR(128),
              inventory_number VARCHAR(128),
              organization VARCHAR(255),
              glpi_contact_raw VARCHAR(255),
              glpi_updated_at TIMESTAMP,
              assigned_user_id INTEGER REFERENCES users(id)
            )
            """
        )
    )
    sync_conn.execute(text("CREATE INDEX IF NOT EXISTS ix_monitors_assigned_user_id ON monitors (assigned_user_id)"))
    sync_conn.execute(text("CREATE INDEX IF NOT EXISTS ix_monitors_serial_number ON monitors (serial_number)"))
    sync_conn.execute(text("CREATE INDEX IF NOT EXISTS ix_monitors_inventory_number ON monitors (inventory_number)"))


def _migrate_printers_table(sync_conn) -> None:
    if "printers" in _table_names(sync_conn):
        return
    sync_conn.execute(
        text(
            """
            CREATE TABLE printers (
              id SERIAL PRIMARY KEY,
              dedupe_key VARCHAR(255) NOT NULL UNIQUE,
              name VARCHAR(512) NOT NULL,
              driver_name VARCHAR(512),
              port_name VARCHAR(512),
              ip_address VARCHAR(64),
              is_network BOOLEAN DEFAULT FALSE,
              is_shared BOOLEAN DEFAULT FALSE,
              is_default BOOLEAN DEFAULT FALSE,
              agent_status VARCHAR(64),
              work_offline BOOLEAN,
              poll_status VARCHAR(32),
              computer_id INTEGER REFERENCES computers(id) ON DELETE SET NULL,
              location VARCHAR(255),
              notes TEXT,
              source VARCHAR(16) DEFAULT 'agent',
              last_seen_at TIMESTAMP,
              last_poll_at TIMESTAMP,
              created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
              updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
            """
        )
    )
    sync_conn.execute(text("CREATE INDEX IF NOT EXISTS ix_printers_name ON printers (name)"))
    sync_conn.execute(text("CREATE INDEX IF NOT EXISTS ix_printers_ip_address ON printers (ip_address)"))
    sync_conn.execute(text("CREATE INDEX IF NOT EXISTS ix_printers_computer_id ON printers (computer_id)"))
    sync_conn.execute(text("CREATE INDEX IF NOT EXISTS ix_printers_dedupe_key ON printers (dedupe_key)"))


def _migrate_printer_snmp_columns(sync_conn) -> None:
    cols = _column_names(sync_conn, "printers")
    patch_sql = {
        "snmp_model": "ALTER TABLE printers ADD COLUMN snmp_model VARCHAR(512)",
        "page_count": "ALTER TABLE printers ADD COLUMN page_count INTEGER",
        "supplies_json": "ALTER TABLE printers ADD COLUMN supplies_json TEXT",
        "last_snmp_at": "ALTER TABLE printers ADD COLUMN last_snmp_at TIMESTAMP",
        "snmp_status": "ALTER TABLE printers ADD COLUMN snmp_status VARCHAR(32)",
        "snmp_error": "ALTER TABLE printers ADD COLUMN snmp_error TEXT",
    }
    for key, sql in patch_sql.items():
        if key not in cols:
            sync_conn.execute(text(sql))


def _migrate_printer_poll_config(sync_conn) -> None:
    if "printer_poll_config" in _table_names(sync_conn):
        return
    sync_conn.execute(
        text(
            """
            CREATE TABLE printer_poll_config (
              id SERIAL PRIMARY KEY,
              poll_enabled BOOLEAN DEFAULT TRUE,
              poll_interval_minutes INTEGER DEFAULT 30,
              snmp_enabled BOOLEAN DEFAULT TRUE,
              snmp_community VARCHAR(128) DEFAULT 'public',
              snmp_timeout_seconds DOUBLE PRECISION DEFAULT 5.0,
              ping_timeout_ms INTEGER DEFAULT 1200,
              poll_concurrency INTEGER DEFAULT 6,
              last_run_at TIMESTAMP,
              last_run_summary_json TEXT,
              updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
            """
        )
    )


def _migrate_wake_on_lan_config(sync_conn) -> None:
    if "wake_on_lan_config" in _table_names(sync_conn):
        return
    if sync_conn.dialect.name == "sqlite":
        ddl = """
            CREATE TABLE wake_on_lan_config (
              id INTEGER PRIMARY KEY AUTOINCREMENT,
              enabled BOOLEAN NOT NULL DEFAULT 0,
              allowlist_computer_ids_json TEXT NOT NULL DEFAULT '[]',
              wake_user_ids_json TEXT NOT NULL DEFAULT '[]',
              cooldown_seconds INTEGER NOT NULL DEFAULT 120,
              updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
            """
    else:
        ddl = """
            CREATE TABLE wake_on_lan_config (
              id SERIAL PRIMARY KEY,
              enabled BOOLEAN NOT NULL DEFAULT FALSE,
              allowlist_computer_ids_json TEXT NOT NULL DEFAULT '[]',
              wake_user_ids_json TEXT NOT NULL DEFAULT '[]',
              cooldown_seconds INTEGER NOT NULL DEFAULT 120,
              updated_at TIMESTAMPTZ DEFAULT NOW()
            )
            """
    sync_conn.execute(text(ddl))


def _migrate_wol_wake_user_ids(sync_conn) -> None:
    if "wake_on_lan_config" not in _table_names(sync_conn):
        return
    cols = _column_names(sync_conn, "wake_on_lan_config")
    if "wake_user_ids_json" not in cols:
        sync_conn.execute(
            text("ALTER TABLE wake_on_lan_config ADD COLUMN wake_user_ids_json TEXT DEFAULT '[]'")
        )
        sync_conn.execute(
            text("UPDATE wake_on_lan_config SET wake_user_ids_json = '[]' WHERE wake_user_ids_json IS NULL")
        )


def _migrate_wol_cooldown_zero(sync_conn) -> None:
    """Drop forced wake pause — admins need to re-wake / re-check without waiting."""
    if "wake_on_lan_config" not in _table_names(sync_conn):
        return
    sync_conn.execute(text("UPDATE wake_on_lan_config SET cooldown_seconds = 0"))


def _migrate_computers_ip_address(sync_conn) -> None:
    if "computers" not in _table_names(sync_conn):
        return
    cols = _column_names(sync_conn, "computers")
    if "ip_address" not in cols:
        sync_conn.execute(text("ALTER TABLE computers ADD COLUMN ip_address VARCHAR(64)"))
        try:
            sync_conn.execute(text("CREATE INDEX IF NOT EXISTS ix_computers_ip_address ON computers (ip_address)"))
        except Exception:
            pass


def _migrate_computers_ping_status(sync_conn) -> None:
    if "computers" not in _table_names(sync_conn):
        return
    cols = _column_names(sync_conn, "computers")
    if "ping_status" not in cols:
        sync_conn.execute(text("ALTER TABLE computers ADD COLUMN ping_status VARCHAR(16)"))
    if "last_ping_at" not in cols:
        if sync_conn.dialect.name == "sqlite":
            sync_conn.execute(text("ALTER TABLE computers ADD COLUMN last_ping_at TIMESTAMP"))
        else:
            sync_conn.execute(text("ALTER TABLE computers ADD COLUMN last_ping_at TIMESTAMPTZ"))
    try:
        sync_conn.execute(text("CREATE INDEX IF NOT EXISTS ix_computers_ping_status ON computers (ping_status)"))
    except Exception:
        pass


def _migrate_notes_tables(sync_conn) -> None:
    tables = _table_names(sync_conn)
    if "notes" not in tables:
        if sync_conn.dialect.name == "sqlite":
            sync_conn.execute(
                text(
                    """
                    CREATE TABLE notes (
                      id INTEGER PRIMARY KEY AUTOINCREMENT,
                      title VARCHAR(255) NOT NULL DEFAULT '',
                      body_html TEXT NOT NULL DEFAULT '',
                      owner_user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                      plan_start DATE,
                      plan_end DATE,
                      created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                      updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                    )
                    """
                )
            )
        else:
            sync_conn.execute(
                text(
                    """
                    CREATE TABLE notes (
                      id SERIAL PRIMARY KEY,
                      title VARCHAR(255) NOT NULL DEFAULT '',
                      body_html TEXT NOT NULL DEFAULT '',
                      owner_user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                      plan_start DATE,
                      plan_end DATE,
                      created_at TIMESTAMPTZ DEFAULT NOW(),
                      updated_at TIMESTAMPTZ DEFAULT NOW()
                    )
                    """
                )
            )
        sync_conn.execute(text("CREATE INDEX IF NOT EXISTS ix_notes_owner_user_id ON notes (owner_user_id)"))
        sync_conn.execute(text("CREATE INDEX IF NOT EXISTS ix_notes_plan_start ON notes (plan_start)"))
        sync_conn.execute(text("CREATE INDEX IF NOT EXISTS ix_notes_plan_end ON notes (plan_end)"))
    if "note_shares" not in _table_names(sync_conn):
        if sync_conn.dialect.name == "sqlite":
            sync_conn.execute(
                text(
                    """
                    CREATE TABLE note_shares (
                      id INTEGER PRIMARY KEY AUTOINCREMENT,
                      note_id INTEGER NOT NULL REFERENCES notes(id) ON DELETE CASCADE,
                      user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                      can_edit INTEGER NOT NULL DEFAULT 0,
                      created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                      UNIQUE (note_id, user_id)
                    )
                    """
                )
            )
        else:
            sync_conn.execute(
                text(
                    """
                    CREATE TABLE note_shares (
                      id SERIAL PRIMARY KEY,
                      note_id INTEGER NOT NULL REFERENCES notes(id) ON DELETE CASCADE,
                      user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                      can_edit BOOLEAN NOT NULL DEFAULT FALSE,
                      created_at TIMESTAMPTZ DEFAULT NOW(),
                      CONSTRAINT uq_note_shares_note_user UNIQUE (note_id, user_id)
                    )
                    """
                )
            )
        sync_conn.execute(text("CREATE INDEX IF NOT EXISTS ix_note_shares_note_id ON note_shares (note_id)"))
        sync_conn.execute(text("CREATE INDEX IF NOT EXISTS ix_note_shares_user_id ON note_shares (user_id)"))


def _migrate_zabbix_config(sync_conn) -> None:
    if "zabbix_config" in _table_names(sync_conn):
        return
    if sync_conn.dialect.name == "sqlite":
        sync_conn.execute(
            text(
                """
                CREATE TABLE zabbix_config (
                  id INTEGER PRIMARY KEY AUTOINCREMENT,
                  enabled INTEGER NOT NULL DEFAULT 0,
                  base_url VARCHAR(512) NOT NULL DEFAULT '',
                  api_token VARCHAR(512) NOT NULL DEFAULT '',
                  verify_tls INTEGER NOT NULL DEFAULT 1,
                  last_test_at TIMESTAMP,
                  last_test_ok INTEGER,
                  last_test_message VARCHAR(512) NOT NULL DEFAULT '',
                  last_version VARCHAR(64) NOT NULL DEFAULT '',
                  last_hosts_total INTEGER,
                  last_problems_total INTEGER,
                  updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                )
                """
            )
        )
    else:
        sync_conn.execute(
            text(
                """
                CREATE TABLE zabbix_config (
                  id SERIAL PRIMARY KEY,
                  enabled BOOLEAN NOT NULL DEFAULT FALSE,
                  base_url VARCHAR(512) NOT NULL DEFAULT '',
                  api_token VARCHAR(512) NOT NULL DEFAULT '',
                  verify_tls BOOLEAN NOT NULL DEFAULT TRUE,
                  last_test_at TIMESTAMPTZ,
                  last_test_ok BOOLEAN,
                  last_test_message VARCHAR(512) NOT NULL DEFAULT '',
                  last_version VARCHAR(64) NOT NULL DEFAULT '',
                  last_hosts_total INTEGER,
                  last_problems_total INTEGER,
                  updated_at TIMESTAMPTZ DEFAULT NOW()
                )
                """
            )
        )


def _migrate_agent_pairings(sync_conn) -> None:
    if "agent_pairings" in _table_names(sync_conn):
        return
    if sync_conn.dialect.name == "sqlite":
        sync_conn.execute(
            text(
                """
                CREATE TABLE agent_pairings (
                  id INTEGER PRIMARY KEY AUTOINCREMENT,
                  public_id VARCHAR(64) NOT NULL UNIQUE,
                  hostname VARCHAR(255) NOT NULL DEFAULT '',
                  status VARCHAR(16) NOT NULL DEFAULT 'pending',
                  token_once TEXT,
                  created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                  updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                )
                """
            )
        )
    else:
        sync_conn.execute(
            text(
                """
                CREATE TABLE agent_pairings (
                  id SERIAL PRIMARY KEY,
                  public_id VARCHAR(64) NOT NULL UNIQUE,
                  hostname VARCHAR(255) NOT NULL DEFAULT '',
                  status VARCHAR(16) NOT NULL DEFAULT 'pending',
                  token_once TEXT,
                  created_at TIMESTAMPTZ DEFAULT NOW(),
                  updated_at TIMESTAMPTZ DEFAULT NOW()
                )
                """
            )
        )
    sync_conn.execute(text("CREATE INDEX IF NOT EXISTS ix_agent_pairings_public_id ON agent_pairings (public_id)"))
    sync_conn.execute(text("CREATE INDEX IF NOT EXISTS ix_agent_pairings_status ON agent_pairings (status)"))


def _migrate_glpi_config(sync_conn) -> None:
    if "glpi_config" in _table_names(sync_conn):
        return
    if sync_conn.dialect.name == "sqlite":
        sync_conn.execute(
            text(
                """
                CREATE TABLE glpi_config (
                  id INTEGER PRIMARY KEY AUTOINCREMENT,
                  enabled INTEGER NOT NULL DEFAULT 0,
                  base_url VARCHAR(512) NOT NULL DEFAULT '',
                  api_mode VARCHAR(16) NOT NULL DEFAULT 'v2',
                  grant_type VARCHAR(32) NOT NULL DEFAULT 'password',
                  client_id VARCHAR(255) NOT NULL DEFAULT '',
                  client_secret VARCHAR(512) NOT NULL DEFAULT '',
                  username VARCHAR(255) NOT NULL DEFAULT '',
                  password VARCHAR(255) NOT NULL DEFAULT '',
                  app_token VARCHAR(255) NOT NULL DEFAULT '',
                  user_token VARCHAR(255) NOT NULL DEFAULT '',
                  verify_tls INTEGER NOT NULL DEFAULT 1,
                  last_test_at TIMESTAMP,
                  last_test_ok INTEGER,
                  last_test_message VARCHAR(512) NOT NULL DEFAULT '',
                  last_version VARCHAR(64) NOT NULL DEFAULT '',
                  updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                )
                """
            )
        )
    else:
        sync_conn.execute(
            text(
                """
                CREATE TABLE glpi_config (
                  id SERIAL PRIMARY KEY,
                  enabled BOOLEAN NOT NULL DEFAULT FALSE,
                  base_url VARCHAR(512) NOT NULL DEFAULT '',
                  api_mode VARCHAR(16) NOT NULL DEFAULT 'v2',
                  grant_type VARCHAR(32) NOT NULL DEFAULT 'password',
                  client_id VARCHAR(255) NOT NULL DEFAULT '',
                  client_secret VARCHAR(512) NOT NULL DEFAULT '',
                  username VARCHAR(255) NOT NULL DEFAULT '',
                  password VARCHAR(255) NOT NULL DEFAULT '',
                  app_token VARCHAR(255) NOT NULL DEFAULT '',
                  user_token VARCHAR(255) NOT NULL DEFAULT '',
                  verify_tls BOOLEAN NOT NULL DEFAULT TRUE,
                  last_test_at TIMESTAMPTZ,
                  last_test_ok BOOLEAN,
                  last_test_message VARCHAR(512) NOT NULL DEFAULT '',
                  last_version VARCHAR(64) NOT NULL DEFAULT '',
                  updated_at TIMESTAMPTZ DEFAULT NOW()
                )
                """
            )
        )


def _migrate_glpi_mirror_bot(sync_conn) -> None:
    if "glpi_config" not in _table_names(sync_conn):
        return
    cols = _column_names(sync_conn, "glpi_config")
    if "mirror_bot_tickets" not in cols:
        sync_conn.execute(
            text("ALTER TABLE glpi_config ADD COLUMN mirror_bot_tickets BOOLEAN NOT NULL DEFAULT FALSE")
        )


def _migrate_glpi_identity(sync_conn) -> None:
    if "glpi_config" not in _table_names(sync_conn):
        return
    cols = _column_names(sync_conn, "glpi_config")
    if "last_identity_json" not in cols:
        sync_conn.execute(text("ALTER TABLE glpi_config ADD COLUMN last_identity_json TEXT DEFAULT '{}'"))


def _migrate_notes_calendar_style(sync_conn) -> None:
    """Per-note calendar color + mark for planner days (no separate day table)."""
    if "notes" not in _table_names(sync_conn):
        return
    cols = _column_names(sync_conn, "notes")
    if "color" not in cols:
        sync_conn.execute(text("ALTER TABLE notes ADD COLUMN color VARCHAR(16)"))
    if "mark" not in cols:
        sync_conn.execute(text("ALTER TABLE notes ADD COLUMN mark VARCHAR(16)"))


def _migrate_network_map_scenes(sync_conn) -> None:
    tables = _table_names(sync_conn)
    if "network_map_scenes" in tables:
        return
    sync_conn.execute(
        text(
            """
            CREATE TABLE network_map_scenes (
              id SERIAL PRIMARY KEY,
              title VARCHAR(255) DEFAULT 'Карта сети',
              scene_json TEXT DEFAULT '{}',
              updated_by INTEGER,
              created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
              updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
              FOREIGN KEY(updated_by) REFERENCES users(id) ON DELETE SET NULL
            )
            """
        )
    )
    sync_conn.execute(text("CREATE INDEX IF NOT EXISTS ix_network_map_scenes_updated_by ON network_map_scenes (updated_by)"))


def _migrate_network_ping_settings(sync_conn) -> None:
    if "network_poll_config" not in _table_names(sync_conn):
        return
    cols = _column_names(sync_conn, "network_poll_config")
    adds = {
        "ping_cidr_json": "ALTER TABLE network_poll_config ADD COLUMN ping_cidr_json TEXT",
        "ping_prefix": "ALTER TABLE network_poll_config ADD COLUMN ping_prefix INTEGER DEFAULT 24",
        "ping_timeout_ms": "ALTER TABLE network_poll_config ADD COLUMN ping_timeout_ms INTEGER DEFAULT 1000",
        "ping_gap_ms": "ALTER TABLE network_poll_config ADD COLUMN ping_gap_ms DOUBLE PRECISION DEFAULT 1",
    }
    for name, ddl in adds.items():
        if name not in cols:
            sync_conn.execute(text(ddl))


def _migrate_network_extras_json(sync_conn) -> None:
    if "network_devices" not in _table_names(sync_conn):
        return
    cols = _column_names(sync_conn, "network_devices")
    if "extras_json" not in cols:
        sync_conn.execute(text("ALTER TABLE network_devices ADD COLUMN extras_json TEXT"))


def _migrate_network_tables(sync_conn) -> None:
    tables = _table_names(sync_conn)
    if "network_devices" not in tables:
        sync_conn.execute(
            text(
                """
                CREATE TABLE network_devices (
                  id SERIAL PRIMARY KEY,
                  dedupe_key VARCHAR(255) NOT NULL UNIQUE,
                  ip_address VARCHAR(64) NOT NULL,
                  hostname VARCHAR(255),
                  sys_name VARCHAR(255),
                  sys_descr TEXT,
                  sys_object_id VARCHAR(255),
                  device_type VARCHAR(32) DEFAULT 'unknown',
                  vendor VARCHAR(128),
                  location VARCHAR(255),
                  snmp_status VARCHAR(32),
                  snmp_error TEXT,
                  last_snmp_at TIMESTAMP,
                  last_seen_at TIMESTAMP,
                  interfaces_json TEXT,
                  neighbors_json TEXT,
                  fdb_json TEXT,
                  extras_json TEXT,
                  source VARCHAR(16) DEFAULT 'snmp',
                  notes TEXT,
                  created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                  updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                )
                """
            )
        )
        sync_conn.execute(text("CREATE INDEX IF NOT EXISTS ix_network_devices_ip_address ON network_devices (ip_address)"))
        sync_conn.execute(text("CREATE INDEX IF NOT EXISTS ix_network_devices_hostname ON network_devices (hostname)"))
        sync_conn.execute(text("CREATE INDEX IF NOT EXISTS ix_network_devices_device_type ON network_devices (device_type)"))
        sync_conn.execute(text("CREATE INDEX IF NOT EXISTS ix_network_devices_dedupe_key ON network_devices (dedupe_key)"))
    if "network_links" not in tables:
        sync_conn.execute(
            text(
                """
                CREATE TABLE network_links (
                  id SERIAL PRIMARY KEY,
                  from_type VARCHAR(32) NOT NULL,
                  from_id INTEGER NOT NULL,
                  to_type VARCHAR(32) NOT NULL,
                  to_id INTEGER NOT NULL,
                  link_type VARCHAR(32) DEFAULT 'lldp',
                  local_port VARCHAR(128),
                  remote_port VARCHAR(128),
                  confidence DOUBLE PRECISION DEFAULT 1.0,
                  created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                  updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                  CONSTRAINT uq_network_links_pair_type UNIQUE (from_type, from_id, to_type, to_id, link_type)
                )
                """
            )
        )
        sync_conn.execute(text("CREATE INDEX IF NOT EXISTS ix_network_links_from_type ON network_links (from_type)"))
        sync_conn.execute(text("CREATE INDEX IF NOT EXISTS ix_network_links_from_id ON network_links (from_id)"))
        sync_conn.execute(text("CREATE INDEX IF NOT EXISTS ix_network_links_to_type ON network_links (to_type)"))
        sync_conn.execute(text("CREATE INDEX IF NOT EXISTS ix_network_links_to_id ON network_links (to_id)"))
        sync_conn.execute(text("CREATE INDEX IF NOT EXISTS ix_network_links_link_type ON network_links (link_type)"))
    if "network_poll_config" not in tables:
        sync_conn.execute(
            text(
                """
                CREATE TABLE network_poll_config (
                  id SERIAL PRIMARY KEY,
                  poll_enabled BOOLEAN DEFAULT FALSE,
                  poll_interval_minutes INTEGER DEFAULT 120,
                  snmp_community VARCHAR(128) DEFAULT 'public',
                  snmp_timeout_seconds DOUBLE PRECISION DEFAULT 3.5,
                  poll_concurrency INTEGER DEFAULT 8,
                  cidr_list_json TEXT,
                  last_run_at TIMESTAMP,
                  last_run_summary_json TEXT,
                  updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                )
                """
            )
        )


def _migrate_service_request_categories_tree(sync_conn) -> None:
    from app.request_categories_defaults import DEFAULT_REQUEST_CATEGORIES

    tables = _table_names(sync_conn)
    paths: list[str] = []
    if "service_request_categories" in tables:
        cols = _column_names(sync_conn, "service_request_categories")
        if "path" in cols:
            rows = sync_conn.execute(
                text("SELECT path FROM service_request_categories ORDER BY sort_order, path")
            ).fetchall()
            paths = [str(r[0]) for r in rows if r[0]]
        elif "name" in cols and "parent_id" in cols:
            return
    if not paths:
        paths = list(DEFAULT_REQUEST_CATEGORIES)

    sync_conn.execute(text("DROP TABLE IF EXISTS service_request_categories CASCADE"))
    sync_conn.execute(
        text(
            """
            CREATE TABLE service_request_categories (
              id SERIAL PRIMARY KEY,
              parent_id INTEGER REFERENCES service_request_categories(id) ON DELETE CASCADE,
              name VARCHAR(128) NOT NULL,
              sort_order INTEGER NOT NULL DEFAULT 0
            )
            """
        )
    )
    sync_conn.execute(
        text(
            "CREATE INDEX IF NOT EXISTS ix_service_request_categories_parent_id "
            "ON service_request_categories (parent_id)"
        )
    )
    sync_conn.execute(
        text(
            "CREATE UNIQUE INDEX IF NOT EXISTS uq_service_request_categories_parent_name "
            "ON service_request_categories (parent_id, name)"
        )
    )

    id_by_full: dict[str, int] = {}
    order = 0
    for raw in sorted(paths, key=lambda s: len(s)):
        parts = [p.strip() for p in raw.split(">") if p.strip()]
        if not parts:
            continue
        parent_full: str | None = None
        for i, part in enumerate(parts):
            full = " > ".join(parts[: i + 1])
            if full in id_by_full:
                parent_full = full
                continue
            parent_id = id_by_full.get(parent_full) if parent_full else None
            result = sync_conn.execute(
                text(
                    "INSERT INTO service_request_categories (parent_id, name, sort_order) "
                    "VALUES (:pid, :name, :ord) RETURNING id"
                ),
                {"pid": parent_id, "name": part[:128], "ord": order},
            )
            new_id = result.scalar()
            id_by_full[full] = int(new_id)
            order += 1
            parent_full = full


def _migrate_service_request_categories(sync_conn) -> None:
    tables = _table_names(sync_conn)
    if "service_request_categories" not in tables:
        sync_conn.execute(
            text(
                """
                CREATE TABLE service_request_categories (
                  id SERIAL PRIMARY KEY,
                  path VARCHAR(512) NOT NULL UNIQUE,
                  sort_order INTEGER NOT NULL DEFAULT 0
                )
                """
            )
        )
        sync_conn.execute(
            text("CREATE INDEX IF NOT EXISTS ix_service_request_categories_path ON service_request_categories (path)")
        )

    cols = _column_names(sync_conn, "service_request_categories")
    if "path" not in cols:
        return

    from app.request_categories_defaults import DEFAULT_REQUEST_CATEGORIES

    cnt = sync_conn.execute(text("SELECT COUNT(*) FROM service_request_categories")).scalar() or 0
    if int(cnt) == 0:
        for i, path in enumerate(DEFAULT_REQUEST_CATEGORIES):
            sync_conn.execute(
                text("INSERT INTO service_request_categories (path, sort_order) VALUES (:p, :o)"),
                {"p": path, "o": i},
            )


def _migrate_printer_location_manual(sync_conn) -> None:
    if "printers" not in _table_names(sync_conn):
        return
    cols = _column_names(sync_conn, "printers")
    if "location_manual" in cols:
        return
    sync_conn.execute(
        text("ALTER TABLE printers ADD COLUMN location_manual BOOLEAN NOT NULL DEFAULT FALSE")
    )


def _migrate_printer_kind_serial(sync_conn) -> None:
    cols = _column_names(sync_conn, "printers")
    patches = {
        "printer_kind": "ALTER TABLE printers ADD COLUMN printer_kind VARCHAR(32)",
        "serial_number": "ALTER TABLE printers ADD COLUMN serial_number VARCHAR(128)",
        "snmp_sys_name": "ALTER TABLE printers ADD COLUMN snmp_sys_name VARCHAR(255)",
    }
    for key, sql in patches.items():
        if key not in cols:
            sync_conn.execute(text(sql))
    if "printer_kind" in _column_names(sync_conn, "printers"):
        sync_conn.execute(
            text("CREATE INDEX IF NOT EXISTS ix_printers_printer_kind ON printers (printer_kind)")
        )


def _migrate_printer_poll_interval_30(sync_conn) -> None:
    sync_conn.execute(
        text(
            "UPDATE printer_poll_config "
            "SET poll_interval_minutes = 30 "
            "WHERE poll_interval_minutes IS NULL OR poll_interval_minutes = 15"
        )
    )


def _migrate_diagrams(sync_conn) -> None:
    if "diagrams" in _table_names(sync_conn):
        return
    sync_conn.execute(
        text(
            """
            CREATE TABLE diagrams (
              id SERIAL PRIMARY KEY,
              title VARCHAR(255) DEFAULT 'Схема',
              source_filename VARCHAR(255) DEFAULT '',
              source_mime VARCHAR(128) DEFAULT '',
              source_bytes BYTEA NOT NULL,
              svg_text TEXT DEFAULT '',
              created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
              updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
            """
        )
    )
    sync_conn.execute(text("CREATE INDEX IF NOT EXISTS ix_diagrams_title ON diagrams (title)"))
    sync_conn.execute(
        text(
            """
            CREATE TABLE diagram_bindings (
              id SERIAL PRIMARY KEY,
              diagram_id INTEGER NOT NULL REFERENCES diagrams(id) ON DELETE CASCADE,
              shape_id VARCHAR(255) NOT NULL,
              object_type VARCHAR(32) NOT NULL,
              object_id INTEGER NOT NULL,
              label VARCHAR(255),
              created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
            """
        )
    )
    sync_conn.execute(text("CREATE INDEX IF NOT EXISTS ix_diagram_bindings_diagram_id ON diagram_bindings (diagram_id)"))
    sync_conn.execute(text("CREATE INDEX IF NOT EXISTS ix_diagram_bindings_shape_id ON diagram_bindings (shape_id)"))
    sync_conn.execute(text("CREATE INDEX IF NOT EXISTS ix_diagram_bindings_object_type ON diagram_bindings (object_type)"))
    sync_conn.execute(text("CREATE INDEX IF NOT EXISTS ix_diagram_bindings_object_id ON diagram_bindings (object_id)"))


def _migrate_diagrams_floor_plan(sync_conn) -> None:
    cols = _column_names(sync_conn, "diagrams")
    if "sort_order" not in cols:
        sync_conn.execute(text("ALTER TABLE diagrams ADD COLUMN sort_order INTEGER DEFAULT 0"))
    if "floor_layout_json" not in cols:
        sync_conn.execute(text("ALTER TABLE diagrams ADD COLUMN floor_layout_json TEXT DEFAULT '{}'"))
    sync_conn.execute(text("CREATE INDEX IF NOT EXISTS ix_diagrams_sort_order ON diagrams (sort_order)"))


def _migrate_ldap_users_default_observer(sync_conn) -> None:
    """Импорт LDAP не должен давать права редактора по умолчанию."""
    sync_conn.execute(
        text(
            "UPDATE users SET role = 'observer' "
            "WHERE is_ldap = TRUE AND is_superuser = FALSE "
            "AND lower(COALESCE(role, '')) IN ('', 'editor')"
        )
    )


def _migrate_ldap_users_directory_only(sync_conn) -> None:
    """LDAP и импорт — только справочник заявок, без входа в панель."""
    sync_conn.execute(
        text(
            "UPDATE users SET role = 'directory', is_superuser = FALSE "
            "WHERE is_ldap = TRUE"
        )
    )


def _migrate_restore_bootstrap_admin_after_ldap_collision(sync_conn) -> None:
    """
    Старый LDAP sync превращал локальную панель-учётку в directory stub при
    совпадении логина с AD (часто bootstrap admin). Хеш пароля не трогался —
    достаточно вернуть флаги панели.
    """
    if "users" not in _table_names(sync_conn):
        return
    cols = _column_names(sync_conn, "users")
    if "is_ldap" not in cols:
        return
    from app.config import settings

    uname = (settings.bootstrap_admin_username or "admin").strip()
    if not uname:
        return
    sync_conn.execute(
        text(
            "UPDATE users SET is_ldap = FALSE, role = 'editor', is_superuser = TRUE, "
            "is_active = TRUE "
            "WHERE lower(username) = lower(:u) AND is_ldap = TRUE"
        ),
        {"u": uname},
    )


def _migrate_purge_orphan_computer_children(sync_conn) -> None:
    """Удаляет ПО/периферию/диски без родительского ПК."""
    orphan_filter = "computer_id NOT IN (SELECT id FROM computers)"
    for table in ("installed_software", "peripherals", "disk_volumes", "computer_tags", "asset_change_logs"):
        sync_conn.execute(text(f"DELETE FROM {table} WHERE {orphan_filter}"))


def _migrate_search_index(sync_conn) -> None:
    """PostgreSQL-only search projection for deterministic catalog search."""
    if sync_conn.dialect.name != "postgresql":
        return
    sync_conn.execute(text("CREATE EXTENSION IF NOT EXISTS pg_trgm"))
    sync_conn.execute(
        text(
            """
            CREATE TABLE IF NOT EXISTS search_documents (
              id BIGSERIAL PRIMARY KEY,
              entity_type VARCHAR(32) NOT NULL,
              entity_id INTEGER NOT NULL,
              title TEXT NOT NULL,
              body TEXT NOT NULL DEFAULT '',
              identifiers TEXT NOT NULL DEFAULT '',
              metadata_json JSONB NOT NULL DEFAULT '{}'::jsonb,
              search_vector TSVECTOR NOT NULL DEFAULT ''::tsvector,
              updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
              CONSTRAINT uq_search_documents_entity UNIQUE (entity_type, entity_id)
            )
            """
        )
    )
    sync_conn.execute(
        text(
            "CREATE INDEX IF NOT EXISTS ix_search_documents_vector "
            "ON search_documents USING GIN (search_vector)"
        )
    )
    sync_conn.execute(
        text(
            "CREATE INDEX IF NOT EXISTS ix_search_documents_identifiers_trgm "
            "ON search_documents USING GIN (identifiers gin_trgm_ops)"
        )
    )
    sync_conn.execute(
        text(
            "CREATE INDEX IF NOT EXISTS ix_search_documents_title_trgm "
            "ON search_documents USING GIN (title gin_trgm_ops)"
        )
    )
    sync_conn.execute(
        text(
            "CREATE INDEX IF NOT EXISTS ix_search_documents_type_updated "
            "ON search_documents (entity_type, updated_at DESC)"
        )
    )
    for table, column, index_name in (
        ("computers", "hostname", "ix_computers_hostname_trgm"),
        ("computers", "serial_number", "ix_computers_serial_number_trgm"),
        ("computers", "ip_address", "ix_computers_ip_address_trgm"),
        ("installed_software", "name", "ix_installed_software_name_trgm"),
    ):
        sync_conn.execute(
            text(
                f"CREATE INDEX IF NOT EXISTS {index_name} "
                f"ON {table} USING GIN ({column} gin_trgm_ops)"
            )
            )


def _migrate_ticket_handler_tables(sync_conn) -> None:
    names = _table_names(sync_conn)
    is_sqlite = sync_conn.dialect.name == "sqlite"
    if "ticket_handler_config" not in names:
        if is_sqlite:
            ddl = """
                CREATE TABLE ticket_handler_config (
                  id INTEGER PRIMARY KEY AUTOINCREMENT,
                  enabled BOOLEAN NOT NULL DEFAULT 1,
                  processor_mode VARCHAR(16) NOT NULL DEFAULT 'local',
                  remote_base_url VARCHAR(512) NOT NULL DEFAULT '',
                  client_secret VARCHAR(255) NOT NULL DEFAULT '',
                  llm_provider VARCHAR(32) NOT NULL DEFAULT 'ollama',
                  llm_base_url VARCHAR(512) NOT NULL DEFAULT 'http://127.0.0.1:11434/v1',
                  llm_model VARCHAR(255) NOT NULL DEFAULT '',
                  include_corax_knowledge BOOLEAN NOT NULL DEFAULT 1,
                  include_wiki_docs BOOLEAN NOT NULL DEFAULT 1,
                  auto_create_ticket BOOLEAN NOT NULL DEFAULT 1,
                  default_priority VARCHAR(32) NOT NULL DEFAULT 'normal',
                  default_category VARCHAR(255) NOT NULL DEFAULT '',
                  default_status VARCHAR(64) NOT NULL DEFAULT 'new',
                  system_prompt TEXT NOT NULL DEFAULT '',
                  pipeline_json TEXT NOT NULL DEFAULT '[]',
                  updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                )
                """
        else:
            ddl = """
                CREATE TABLE ticket_handler_config (
                  id SERIAL PRIMARY KEY,
                  enabled BOOLEAN NOT NULL DEFAULT TRUE,
                  processor_mode VARCHAR(16) NOT NULL DEFAULT 'local',
                  remote_base_url VARCHAR(512) NOT NULL DEFAULT '',
                  client_secret VARCHAR(255) NOT NULL DEFAULT '',
                  llm_provider VARCHAR(32) NOT NULL DEFAULT 'ollama',
                  llm_base_url VARCHAR(512) NOT NULL DEFAULT 'http://127.0.0.1:11434/v1',
                  llm_model VARCHAR(255) NOT NULL DEFAULT '',
                  include_corax_knowledge BOOLEAN NOT NULL DEFAULT TRUE,
                  include_wiki_docs BOOLEAN NOT NULL DEFAULT TRUE,
                  auto_create_ticket BOOLEAN NOT NULL DEFAULT TRUE,
                  default_priority VARCHAR(32) NOT NULL DEFAULT 'normal',
                  default_category VARCHAR(255) NOT NULL DEFAULT '',
                  default_status VARCHAR(64) NOT NULL DEFAULT 'new',
                  system_prompt TEXT NOT NULL DEFAULT '',
                  pipeline_json TEXT NOT NULL DEFAULT '[]',
                  updated_at TIMESTAMPTZ DEFAULT NOW()
                )
                """
        sync_conn.execute(text(ddl))

    if "ticket_handler_runs" not in _table_names(sync_conn):
        if is_sqlite:
            ddl = """
                CREATE TABLE ticket_handler_runs (
                  id INTEGER PRIMARY KEY AUTOINCREMENT,
                  created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                  status VARCHAR(32) NOT NULL DEFAULT 'ok',
                  latency_ms INTEGER,
                  hostname VARCHAR(255),
                  requester_name VARCHAR(255),
                  service_request_id INTEGER,
                  error_detail TEXT,
                  meta_json TEXT,
                  FOREIGN KEY(service_request_id) REFERENCES service_requests(id) ON DELETE SET NULL
                )
                """
        else:
            ddl = """
                CREATE TABLE ticket_handler_runs (
                  id SERIAL PRIMARY KEY,
                  created_at TIMESTAMPTZ DEFAULT NOW(),
                  status VARCHAR(32) NOT NULL DEFAULT 'ok',
                  latency_ms INTEGER,
                  hostname VARCHAR(255),
                  requester_name VARCHAR(255),
                  service_request_id INTEGER REFERENCES service_requests(id) ON DELETE SET NULL,
                  error_detail TEXT,
                  meta_json TEXT
                )
                """
        sync_conn.execute(text(ddl))
        sync_conn.execute(
            text("CREATE INDEX IF NOT EXISTS ix_ticket_handler_runs_created_at ON ticket_handler_runs (created_at)")
        )
        sync_conn.execute(
            text("CREATE INDEX IF NOT EXISTS ix_ticket_handler_runs_status ON ticket_handler_runs (status)")
        )


def _migrate_ticket_handler_employee_tabs(sync_conn) -> None:
    if "ticket_handler_config" not in _table_names(sync_conn):
        return
    cols = _column_names(sync_conn, "ticket_handler_config")
    if "employee_tabs_json" in cols:
        return
    is_sqlite = sync_conn.dialect.name == "sqlite"
    if is_sqlite:
        sync_conn.execute(text("ALTER TABLE ticket_handler_config ADD COLUMN employee_tabs_json TEXT NOT NULL DEFAULT '[]'"))
    else:
        sync_conn.execute(text("ALTER TABLE ticket_handler_config ADD COLUMN employee_tabs_json TEXT NOT NULL DEFAULT '[]'"))


def _migrate_ticket_handler_enable_by_default(sync_conn) -> None:
    """Enable /h intake. It shipped off, and the admin page was not routed in the panel."""
    if "ticket_handler_config" not in _table_names(sync_conn):
        return
    if sync_conn.dialect.name == "sqlite":
        sync_conn.execute(text("UPDATE ticket_handler_config SET enabled = 1 WHERE enabled = 0"))
    else:
        sync_conn.execute(text("UPDATE ticket_handler_config SET enabled = TRUE WHERE enabled IS NOT TRUE"))


def _migrate_service_request_ai_fields(sync_conn) -> None:
    cols = _column_names(sync_conn, "service_requests")
    patch_sql = {
        "ai_title_suggestion": "ALTER TABLE service_requests ADD COLUMN ai_title_suggestion VARCHAR(255)",
        "ai_enriched_at": "ALTER TABLE service_requests ADD COLUMN ai_enriched_at TIMESTAMP",
    }
    for key, sql in patch_sql.items():
        if key not in cols:
            sync_conn.execute(text(sql))


def _migrate_wiki_rag_semantic_index(sync_conn) -> None:
    """Чанки + статус индексации для семантического поиска WikiRAG."""
    tables = _table_names(sync_conn)
    is_sqlite = sync_conn.dialect.name == "sqlite"
    if "wiki_rag_documents" in tables:
        cols = _column_names(sync_conn, "wiki_rag_documents")
        patches = {
            "indexed_at": "ALTER TABLE wiki_rag_documents ADD COLUMN indexed_at TIMESTAMP",
            "index_status": "ALTER TABLE wiki_rag_documents ADD COLUMN index_status VARCHAR(16) DEFAULT 'pending'",
            "index_error": "ALTER TABLE wiki_rag_documents ADD COLUMN index_error TEXT",
            "chunk_count": "ALTER TABLE wiki_rag_documents ADD COLUMN chunk_count INTEGER DEFAULT 0",
        }
        for key, sql in patches.items():
            if key not in cols:
                sync_conn.execute(text(sql))
        sync_conn.execute(
            text(
                "UPDATE wiki_rag_documents SET index_status = 'pending' "
                "WHERE index_status IS NULL OR trim(index_status) = ''"
            )
        )

    if "wiki_rag_chunks" not in tables:
        if is_sqlite:
            ddl = """
                CREATE TABLE wiki_rag_chunks (
                  id INTEGER PRIMARY KEY AUTOINCREMENT,
                  document_id INTEGER NOT NULL REFERENCES wiki_rag_documents(id) ON DELETE CASCADE,
                  chunk_index INTEGER NOT NULL DEFAULT 0,
                  content TEXT NOT NULL,
                  embedding TEXT,
                  embedding_model VARCHAR(128),
                  char_start INTEGER NOT NULL DEFAULT 0,
                  char_end INTEGER NOT NULL DEFAULT 0,
                  created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                  CONSTRAINT uq_wiki_rag_chunks_doc_idx UNIQUE (document_id, chunk_index)
                )
                """
        else:
            ddl = """
                CREATE TABLE wiki_rag_chunks (
                  id SERIAL PRIMARY KEY,
                  document_id INTEGER NOT NULL REFERENCES wiki_rag_documents(id) ON DELETE CASCADE,
                  chunk_index INTEGER NOT NULL DEFAULT 0,
                  content TEXT NOT NULL,
                  embedding TEXT,
                  embedding_model VARCHAR(128),
                  char_start INTEGER NOT NULL DEFAULT 0,
                  char_end INTEGER NOT NULL DEFAULT 0,
                  created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                  CONSTRAINT uq_wiki_rag_chunks_doc_idx UNIQUE (document_id, chunk_index)
                )
                """
        sync_conn.execute(text(ddl))
    sync_conn.execute(
        text("CREATE INDEX IF NOT EXISTS ix_wiki_rag_chunks_document_id ON wiki_rag_chunks (document_id)")
    )


def _migrate_wiki_rag_chunks_embedding_schema(sync_conn) -> None:
    """
    Старая wiki_rag_chunks (search_text / embedding_json) → схема под WikiRagChunk.
    Чанки пустые или пересоздаются переиндексацией.
    """
    tables = _table_names(sync_conn)
    if "wiki_rag_chunks" not in tables:
        _migrate_wiki_rag_semantic_index(sync_conn)
        return

    cols = _column_names(sync_conn, "wiki_rag_chunks")
    needs_rebuild = ("embedding" not in cols) or ("char_start" not in cols) or ("search_text" in cols)
    if not needs_rebuild:
        return

    is_sqlite = sync_conn.dialect.name == "sqlite"
    sync_conn.execute(text("DROP TABLE IF EXISTS wiki_rag_chunks"))
    if is_sqlite:
        ddl = """
            CREATE TABLE wiki_rag_chunks (
              id INTEGER PRIMARY KEY AUTOINCREMENT,
              document_id INTEGER NOT NULL REFERENCES wiki_rag_documents(id) ON DELETE CASCADE,
              chunk_index INTEGER NOT NULL DEFAULT 0,
              content TEXT NOT NULL,
              embedding TEXT,
              embedding_model VARCHAR(128),
              char_start INTEGER NOT NULL DEFAULT 0,
              char_end INTEGER NOT NULL DEFAULT 0,
              created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
              CONSTRAINT uq_wiki_rag_chunks_doc_idx UNIQUE (document_id, chunk_index)
            )
            """
    else:
        ddl = """
            CREATE TABLE wiki_rag_chunks (
              id SERIAL PRIMARY KEY,
              document_id INTEGER NOT NULL REFERENCES wiki_rag_documents(id) ON DELETE CASCADE,
              chunk_index INTEGER NOT NULL DEFAULT 0,
              content TEXT NOT NULL,
              embedding TEXT,
              embedding_model VARCHAR(128),
              char_start INTEGER NOT NULL DEFAULT 0,
              char_end INTEGER NOT NULL DEFAULT 0,
              created_at TIMESTAMPTZ DEFAULT NOW(),
              CONSTRAINT uq_wiki_rag_chunks_doc_idx UNIQUE (document_id, chunk_index)
            )
            """
    sync_conn.execute(text(ddl))
    sync_conn.execute(
        text("CREATE INDEX IF NOT EXISTS ix_wiki_rag_chunks_document_id ON wiki_rag_chunks (document_id)")
    )
    if "wiki_rag_documents" in tables:
        doc_cols = _column_names(sync_conn, "wiki_rag_documents")
        if "index_status" in doc_cols:
            sync_conn.execute(
                text(
                    "UPDATE wiki_rag_documents SET index_status = 'pending', "
                    "index_error = NULL, chunk_count = 0, indexed_at = NULL"
                )
            )


def _migrate_wiki_rag_pgvector_metadata(sync_conn) -> None:
    """Метаданные чанков + pgvector (PostgreSQL). SQLite — только метаданные."""
    tables = _table_names(sync_conn)
    if "wiki_rag_chunks" not in tables:
        return
    cols = _column_names(sync_conn, "wiki_rag_chunks")
    meta_cols = {
        "source_kind": "ALTER TABLE wiki_rag_chunks ADD COLUMN source_kind VARCHAR(32)",
        "source_table": "ALTER TABLE wiki_rag_chunks ADD COLUMN source_table VARCHAR(64)",
        "hostname": "ALTER TABLE wiki_rag_chunks ADD COLUMN hostname VARCHAR(255)",
        "computer_id": "ALTER TABLE wiki_rag_chunks ADD COLUMN computer_id INTEGER",
        "snapshot_at": "ALTER TABLE wiki_rag_chunks ADD COLUMN snapshot_at TIMESTAMP",
        "meta_json": "ALTER TABLE wiki_rag_chunks ADD COLUMN meta_json TEXT",
    }
    for name, ddl in meta_cols.items():
        if name not in cols:
            sync_conn.execute(text(ddl))
    for ddl in (
        "CREATE INDEX IF NOT EXISTS ix_wiki_rag_chunks_source_kind ON wiki_rag_chunks (source_kind)",
        "CREATE INDEX IF NOT EXISTS ix_wiki_rag_chunks_source_table ON wiki_rag_chunks (source_table)",
        "CREATE INDEX IF NOT EXISTS ix_wiki_rag_chunks_hostname ON wiki_rag_chunks (hostname)",
        "CREATE INDEX IF NOT EXISTS ix_wiki_rag_chunks_computer_id ON wiki_rag_chunks (computer_id)",
    ):
        _pg_try_execute(sync_conn, ddl)

    if sync_conn.dialect.name != "postgresql":
        return
    # Without pgvector installed, CREATE EXTENSION fails and would otherwise abort
    # the whole migration transaction (InFailedSQLTransactionError on mark_applied).
    if not _pg_try_execute(sync_conn, "CREATE EXTENSION IF NOT EXISTS vector"):
        return
    cols = _column_names(sync_conn, "wiki_rag_chunks")
    if "embedding_vec" not in cols:
        if not _pg_try_execute(
            sync_conn, "ALTER TABLE wiki_rag_chunks ADD COLUMN embedding_vec vector(1024)"
        ):
            return
    if not _pg_try_execute(
        sync_conn,
        "CREATE INDEX IF NOT EXISTS ix_wiki_rag_chunks_embedding_vec_hnsw "
        "ON wiki_rag_chunks USING hnsw (embedding_vec vector_cosine_ops)",
    ):
        _pg_try_execute(
            sync_conn,
            "CREATE INDEX IF NOT EXISTS ix_wiki_rag_chunks_embedding_vec_ivfflat "
            "ON wiki_rag_chunks USING ivfflat (embedding_vec vector_cosine_ops) WITH (lists = 100)",
        )


def _migrate_wiki_rag_russian_fts(sync_conn) -> None:
    """Добавляет русскоязычный lexical-путь для hybrid WikiRAG retrieval."""
    if sync_conn.dialect.name != "postgresql" or "wiki_rag_chunks" not in _table_names(sync_conn):
        return
    cols = _column_names(sync_conn, "wiki_rag_chunks")
    if "search_vector" not in cols:
        sync_conn.execute(
            text("ALTER TABLE wiki_rag_chunks ADD COLUMN search_vector TSVECTOR NOT NULL DEFAULT ''::tsvector")
        )
    sync_conn.execute(
        text(
            "CREATE INDEX IF NOT EXISTS ix_wiki_rag_chunks_search_vector "
            "ON wiki_rag_chunks USING GIN (search_vector)"
        )
    )
    sync_conn.execute(
        text(
            "UPDATE wiki_rag_chunks "
            "SET search_vector = to_tsvector('russian', content) "
            "WHERE search_vector = ''::tsvector"
        )
    )


def _migrate_service_request_ops_indexes(sync_conn) -> None:
    if "service_requests" not in _table_names(sync_conn):
        return
    sync_conn.execute(
        text("CREATE INDEX IF NOT EXISTS ix_service_requests_status ON service_requests (status)")
    )
    dialect = sync_conn.dialect.name
    if dialect == "postgresql":
        sync_conn.execute(
            text(
                "CREATE INDEX IF NOT EXISTS ix_service_requests_closed_at "
                "ON service_requests (closed_at) WHERE closed_at IS NOT NULL"
            )
        )
        sync_conn.execute(
            text(
                "CREATE INDEX IF NOT EXISTS ix_service_requests_planned_close_at "
                "ON service_requests (planned_close_at) WHERE planned_close_at IS NOT NULL"
            )
        )
    else:
        sync_conn.execute(
            text(
                "CREATE INDEX IF NOT EXISTS ix_service_requests_closed_at "
                "ON service_requests (closed_at)"
            )
        )
        sync_conn.execute(
            text(
                "CREATE INDEX IF NOT EXISTS ix_service_requests_planned_close_at "
                "ON service_requests (planned_close_at)"
            )
        )


def _migrate_risk_snapshots_and_acks(sync_conn) -> None:
    names = _table_names(sync_conn)
    is_sqlite = sync_conn.dialect.name == "sqlite"
    if "risk_snapshots" not in names:
        if is_sqlite:
            ddl = """
                CREATE TABLE risk_snapshots (
                  id INTEGER PRIMARY KEY AUTOINCREMENT,
                  created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                  fleet_health_score INTEGER NOT NULL,
                  average_risk_score FLOAT NOT NULL DEFAULT 0,
                  computers_total INTEGER NOT NULL DEFAULT 0,
                  computers_critical INTEGER NOT NULL DEFAULT 0,
                  computers_high INTEGER NOT NULL DEFAULT 0,
                  computers_medium INTEGER NOT NULL DEFAULT 0,
                  computers_healthy INTEGER NOT NULL DEFAULT 0,
                  findings_open INTEGER NOT NULL DEFAULT 0
                )
                """
        else:
            ddl = """
                CREATE TABLE risk_snapshots (
                  id SERIAL PRIMARY KEY,
                  created_at TIMESTAMPTZ DEFAULT NOW(),
                  fleet_health_score INTEGER NOT NULL,
                  average_risk_score DOUBLE PRECISION NOT NULL DEFAULT 0,
                  computers_total INTEGER NOT NULL DEFAULT 0,
                  computers_critical INTEGER NOT NULL DEFAULT 0,
                  computers_high INTEGER NOT NULL DEFAULT 0,
                  computers_medium INTEGER NOT NULL DEFAULT 0,
                  computers_healthy INTEGER NOT NULL DEFAULT 0,
                  findings_open INTEGER NOT NULL DEFAULT 0
                )
                """
        sync_conn.execute(text(ddl))
    sync_conn.execute(
        text("CREATE INDEX IF NOT EXISTS ix_risk_snapshots_created_at ON risk_snapshots (created_at)")
    )

    if "risk_finding_acks" not in _table_names(sync_conn):
        if is_sqlite:
            ddl = """
                CREATE TABLE risk_finding_acks (
                  id INTEGER PRIMARY KEY AUTOINCREMENT,
                  finding_id VARCHAR(128) NOT NULL UNIQUE,
                  computer_id INTEGER NOT NULL,
                  status VARCHAR(16) NOT NULL DEFAULT 'acknowledged',
                  note VARCHAR(500),
                  user_id INTEGER,
                  created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                  updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                  FOREIGN KEY(computer_id) REFERENCES computers(id) ON DELETE CASCADE,
                  FOREIGN KEY(user_id) REFERENCES users(id) ON DELETE SET NULL
                )
                """
        else:
            ddl = """
                CREATE TABLE risk_finding_acks (
                  id SERIAL PRIMARY KEY,
                  finding_id VARCHAR(128) NOT NULL UNIQUE,
                  computer_id INTEGER NOT NULL REFERENCES computers(id) ON DELETE CASCADE,
                  status VARCHAR(16) NOT NULL DEFAULT 'acknowledged',
                  note VARCHAR(500),
                  user_id INTEGER REFERENCES users(id) ON DELETE SET NULL,
                  created_at TIMESTAMPTZ DEFAULT NOW(),
                  updated_at TIMESTAMPTZ DEFAULT NOW()
                )
                """
        sync_conn.execute(text(ddl))
    sync_conn.execute(
        text("CREATE INDEX IF NOT EXISTS ix_risk_finding_acks_finding_id ON risk_finding_acks (finding_id)")
    )
    sync_conn.execute(
        text("CREATE INDEX IF NOT EXISTS ix_risk_finding_acks_computer_id ON risk_finding_acks (computer_id)")
    )


def _migrate_perf_indexes_1_3(sync_conn) -> None:
    """Аддитивные индексы под горячие SELECT-ы (v1.3.x).

    Ничего не меняет в схеме, только `IF NOT EXISTS`. Через `_pg_try_execute`
    в PostgreSQL, чтобы даже неожиданная ошибка не сломала транзакцию
    выкладки (для sqlite — обычный execute).

    Что закрываем:
    - `installed_software (computer_id, name)` — компактный доступ по ПК с
      сортировкой (карточка ПК, установленные программы), для дашборд-
      классификации семейств тоже помогает индекс-only sort.
    - `installed_software (name)` — plain btree под GROUP BY name / DISTINCT
      name (сейчас есть только GIN-trgm под ILIKE-поиск, он для GROUP BY не
      используется планировщиком).
    - `computers (last_report_at DESC)` — "недавно репортили" виджеты.
    - `asset_change_logs (computer_id, created_at DESC)` — лента изменений
      карточки ПК (Feature list в канве).
    - `service_requests (created_by_id, created_at DESC)` и `(created_at DESC)`
      — список заявок по автору / хронологически.
    """
    tables = _table_names(sync_conn)
    is_pg = sync_conn.dialect.name == "postgresql"

    def _run(sql: str) -> None:
        if is_pg:
            _pg_try_execute(sync_conn, sql)
        else:
            try:
                sync_conn.execute(text(sql))
            except Exception:
                pass

    if "installed_software" in tables:
        _run(
            "CREATE INDEX IF NOT EXISTS ix_installed_software_computer_id_name "
            "ON installed_software (computer_id, name)"
        )
        _run(
            "CREATE INDEX IF NOT EXISTS ix_installed_software_name "
            "ON installed_software (name)"
        )

    if "computers" in tables:
        if is_pg:
            _run(
                "CREATE INDEX IF NOT EXISTS ix_computers_last_report_at "
                "ON computers (last_report_at DESC NULLS LAST)"
            )
        else:
            _run(
                "CREATE INDEX IF NOT EXISTS ix_computers_last_report_at "
                "ON computers (last_report_at)"
            )

    if "asset_change_logs" in tables:
        if is_pg:
            _run(
                "CREATE INDEX IF NOT EXISTS ix_asset_change_logs_computer_id_created_at "
                "ON asset_change_logs (computer_id, created_at DESC)"
            )
        else:
            _run(
                "CREATE INDEX IF NOT EXISTS ix_asset_change_logs_computer_id_created_at "
                "ON asset_change_logs (computer_id, created_at)"
            )

    if "service_requests" in tables:
        if is_pg:
            _run(
                "CREATE INDEX IF NOT EXISTS ix_service_requests_created_at "
                "ON service_requests (created_at DESC)"
            )
            _run(
                "CREATE INDEX IF NOT EXISTS ix_service_requests_created_by_id_created_at "
                "ON service_requests (created_by_id, created_at DESC)"
            )
        else:
            _run(
                "CREATE INDEX IF NOT EXISTS ix_service_requests_created_at "
                "ON service_requests (created_at)"
            )
            _run(
                "CREATE INDEX IF NOT EXISTS ix_service_requests_created_by_id_created_at "
                "ON service_requests (created_by_id, created_at)"
            )

def _migrate_warehouse_perf_indexes(sync_conn) -> None:
    """Индексы для истории движений склада (см. `_migrate_perf_indexes_1_3`)."""
    tables = _table_names(sync_conn)
    is_pg = sync_conn.dialect.name == "postgresql"

    def _run(sql: str) -> None:
        if is_pg:
            _pg_try_execute(sync_conn, sql)
        else:
            try:
                sync_conn.execute(text(sql))
            except Exception:
                pass

    if "stock_movements" in tables:
        if is_pg:
            _run(
                "CREATE INDEX IF NOT EXISTS ix_stock_movements_item_id_created_at "
                "ON stock_movements (item_id, created_at DESC)"
            )
        else:
            _run(
                "CREATE INDEX IF NOT EXISTS ix_stock_movements_item_id_created_at "
                "ON stock_movements (item_id, created_at)"
            )


def _migrate_risk_rule_acks(sync_conn) -> None:
    """Allow fleet-wide ignore of a problem type (finding_id = rule:…)."""
    if "risk_finding_acks" not in _table_names(sync_conn):
        return
    computer_col = next(
        (col for col in inspect(sync_conn).get_columns("risk_finding_acks") if col["name"] == "computer_id"),
        None,
    )
    if computer_col is None or computer_col.get("nullable"):
        return
    dialect = sync_conn.dialect.name
    if dialect == "postgresql":
        sync_conn.execute(text("ALTER TABLE risk_finding_acks ALTER COLUMN computer_id DROP NOT NULL"))
        return
    sync_conn.execute(
        text(
            """
            CREATE TABLE risk_finding_acks_rule (
              id INTEGER PRIMARY KEY AUTOINCREMENT,
              finding_id VARCHAR(128) NOT NULL UNIQUE,
              computer_id INTEGER,
              status VARCHAR(16) NOT NULL DEFAULT 'acknowledged',
              note VARCHAR(500),
              user_id INTEGER,
              created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
              updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
              FOREIGN KEY(computer_id) REFERENCES computers(id) ON DELETE CASCADE,
              FOREIGN KEY(user_id) REFERENCES users(id) ON DELETE SET NULL
            )
            """
        )
    )
    sync_conn.execute(text("INSERT INTO risk_finding_acks_rule SELECT * FROM risk_finding_acks"))
    sync_conn.execute(text("DROP TABLE risk_finding_acks"))
    sync_conn.execute(text("ALTER TABLE risk_finding_acks_rule RENAME TO risk_finding_acks"))
    sync_conn.execute(
        text("CREATE INDEX IF NOT EXISTS ix_risk_finding_acks_finding_id ON risk_finding_acks (finding_id)")
    )
    sync_conn.execute(
        text("CREATE INDEX IF NOT EXISTS ix_risk_finding_acks_computer_id ON risk_finding_acks (computer_id)")
    )


def _migrate_agent_collect_policy(sync_conn) -> None:
    if "agent_collect_policy" not in _table_names(sync_conn):
        sync_conn.execute(
            text(
                """
                CREATE TABLE agent_collect_policy (
                  id INTEGER PRIMARY KEY,
                  mode VARCHAR(16) DEFAULT 'on_demand',
                  time_hhmm VARCHAR(8) DEFAULT '09:00',
                  weekday INTEGER DEFAULT 0,
                  timezone VARCHAR(64) DEFAULT 'Europe/Moscow',
                  generation INTEGER DEFAULT 0,
                  last_slot VARCHAR(64) DEFAULT '',
                  last_reason VARCHAR(32) DEFAULT 'idle',
                  poll_minutes INTEGER DEFAULT 5
                )
                """
            )
        )
    if "agent_collect_requests" not in _table_names(sync_conn):
        sync_conn.execute(
            text(
                """
                CREATE TABLE agent_collect_requests (
                  id INTEGER PRIMARY KEY,
                  hostname VARCHAR(255) NOT NULL,
                  created_at TIMESTAMP
                )
                """
            )
        )
        sync_conn.execute(
            text("CREATE INDEX IF NOT EXISTS ix_agent_collect_requests_hostname ON agent_collect_requests (hostname)")
        )


def _migrate_server_audit(sync_conn) -> None:
    """Linux server-audit hosts and time-series samples."""
    tables = _table_names(sync_conn)
    if "server_audit_hosts" not in tables:
        sync_conn.execute(
            text(
                """
                CREATE TABLE server_audit_hosts (
                  id INTEGER PRIMARY KEY,
                  hostname VARCHAR(255) NOT NULL,
                  label VARCHAR(255),
                  notes TEXT,
                  enabled BOOLEAN DEFAULT TRUE,
                  interval_minutes INTEGER DEFAULT 15,
                  collect_requested BOOLEAN DEFAULT FALSE,
                  computer_id INTEGER,
                  os_summary VARCHAR(255),
                  latest_cpu_temp_c FLOAT,
                  latest_cpu_percent FLOAT,
                  latest_mem_percent FLOAT,
                  latest_disk_percent FLOAT,
                  latest_load_1 FLOAT,
                  last_sample_at TIMESTAMP,
                  created_at TIMESTAMP
                )
                """
            )
        )
    if "server_audit_samples" not in tables:
        sync_conn.execute(
            text(
                """
                CREATE TABLE server_audit_samples (
                  id INTEGER PRIMARY KEY,
                  host_id INTEGER NOT NULL,
                  collected_at TIMESTAMP NOT NULL,
                  cpu_temp_c FLOAT,
                  cpu_used_percent FLOAT,
                  load_1 FLOAT,
                  mem_used_percent FLOAT,
                  swap_used_percent FLOAT,
                  disk_used_percent FLOAT,
                  net_rx_bps FLOAT,
                  net_tx_bps FLOAT,
                  uptime_sec INTEGER,
                  payload_json TEXT
                )
                """
            )
        )
    sync_conn.execute(
        text(
            "CREATE UNIQUE INDEX IF NOT EXISTS ux_server_audit_hosts_hostname_lower "
            "ON server_audit_hosts (lower(hostname))"
        )
    )
    sync_conn.execute(
        text(
            "CREATE INDEX IF NOT EXISTS ix_server_audit_hosts_hostname ON server_audit_hosts (hostname)"
        )
    )
    sync_conn.execute(
        text(
            "CREATE INDEX IF NOT EXISTS ix_server_audit_samples_host_time "
            "ON server_audit_samples (host_id, collected_at)"
        )
    )


def _migrate_server_audit_journal(sync_conn) -> None:
    if "server_audit_hosts" not in _table_names(sync_conn):
        return
    cols = _column_names(sync_conn, "server_audit_hosts")
    if "journal_mode" not in cols:
        sync_conn.execute(
            text("ALTER TABLE server_audit_hosts ADD COLUMN journal_mode VARCHAR(16) DEFAULT 'errors'")
        )
    if "journal_lines" not in cols:
        sync_conn.execute(
            text("ALTER TABLE server_audit_hosts ADD COLUMN journal_lines INTEGER DEFAULT 20")
        )
    if "retain_days" not in cols:
        sync_conn.execute(
            text("ALTER TABLE server_audit_hosts ADD COLUMN retain_days INTEGER DEFAULT 14")
        )


def _migrate_server_audit_interval_seconds(sync_conn) -> None:
    """Sub-minute collection. Existing minute values become seconds."""
    if "server_audit_hosts" not in _table_names(sync_conn):
        return
    cols = _column_names(sync_conn, "server_audit_hosts")
    if "interval_seconds" not in cols:
        sync_conn.execute(text("ALTER TABLE server_audit_hosts ADD COLUMN interval_seconds INTEGER"))
    sync_conn.execute(
        text(
            "UPDATE server_audit_hosts SET interval_seconds = interval_minutes * 60 "
            "WHERE interval_seconds IS NULL AND interval_minutes IS NOT NULL"
        )
    )


def _migrate_server_audit_jobs(sync_conn) -> None:
    if "server_audit_hosts" not in _table_names(sync_conn):
        return
    if "server_audit_jobs" in _table_names(sync_conn):
        return
    sync_conn.execute(
        text(
            """
            CREATE TABLE server_audit_jobs (
              id INTEGER PRIMARY KEY,
              host_id INTEGER NOT NULL,
              requested_by_id INTEGER,
              action VARCHAR(16) NOT NULL,
              target VARCHAR(255) NOT NULL,
              body TEXT,
              status VARCHAR(16) DEFAULT 'pending',
              exit_code INTEGER,
              output TEXT,
              created_at TIMESTAMP,
              leased_at TIMESTAMP,
              finished_at TIMESTAMP
            )
            """
        )
    )
    sync_conn.execute(
        text("CREATE INDEX IF NOT EXISTS ix_server_audit_jobs_host ON server_audit_jobs (host_id, id)")
    )
    sync_conn.execute(
        text("CREATE INDEX IF NOT EXISTS ix_server_audit_jobs_status ON server_audit_jobs (host_id, status)")
    )


def _migrate_llm_cluster(sync_conn) -> None:
    """llama.cpp metrics, per-GPU samples, and the control audit log."""
    if "server_audit_hosts" not in _table_names(sync_conn):
        return
    if "llm_cluster_nodes" not in _table_names(sync_conn):
        sync_conn.execute(
            text(
                """
                CREATE TABLE llm_cluster_nodes (
                  id INTEGER PRIMARY KEY,
                  host_id INTEGER NOT NULL,
                  role VARCHAR(16) DEFAULT 'worker',
                  metrics_url VARCHAR(300),
                  chat_base_url VARCHAR(300),
                  rpc_ports VARCHAR(128) DEFAULT '50052,50053',
                  model_dir VARCHAR(255) DEFAULT '/models',
                  latest_model VARCHAR(512),
                  latest_layers_json TEXT,
                  latest_rpc_json TEXT,
                  agent_llm_json TEXT,
                  latest_models_json TEXT,
                  latest_apply_json TEXT,
                  latest_metrics_at TIMESTAMP,
                  latest_metrics_ok BOOLEAN DEFAULT FALSE,
                  created_at TIMESTAMP
                )
                """
            )
        )
    if "llm_metric_samples" not in _table_names(sync_conn):
        sync_conn.execute(
            text(
                """
                CREATE TABLE llm_metric_samples (
                  id INTEGER PRIMARY KEY,
                  node_id INTEGER NOT NULL,
                  collected_at TIMESTAMP,
                  prompt_tokens_seconds FLOAT,
                  predicted_tokens_seconds FLOAT,
                  tokens_predicted_total FLOAT,
                  prompt_tokens_total FLOAT
                )
                """
            )
        )
    if "llm_gpu_samples" not in _table_names(sync_conn):
        sync_conn.execute(
            text(
                """
                CREATE TABLE llm_gpu_samples (
                  id INTEGER PRIMARY KEY,
                  host_id INTEGER NOT NULL,
                  collected_at TIMESTAMP,
                  gpu_index INTEGER DEFAULT 0,
                  name VARCHAR(80) DEFAULT '',
                  util_percent FLOAT,
                  mem_used_mb FLOAT,
                  mem_total_mb FLOAT,
                  temp_c FLOAT,
                  power_w FLOAT
                )
                """
            )
        )
    if "llm_control_audit" not in _table_names(sync_conn):
        sync_conn.execute(
            text(
                """
                CREATE TABLE llm_control_audit (
                  id INTEGER PRIMARY KEY,
                  user_id INTEGER,
                  username VARCHAR(64) DEFAULT '',
                  host_id INTEGER,
                  node_id INTEGER,
                  action VARCHAR(32) NOT NULL,
                  target VARCHAR(255) DEFAULT '',
                  params_json TEXT,
                  job_id INTEGER,
                  created_at TIMESTAMP
                )
                """
            )
        )
    for sql in (
        "CREATE UNIQUE INDEX IF NOT EXISTS ux_llm_cluster_nodes_host ON llm_cluster_nodes (host_id)",
        "CREATE INDEX IF NOT EXISTS ix_llm_metric_samples_node_time ON llm_metric_samples (node_id, collected_at)",
        "CREATE INDEX IF NOT EXISTS ix_llm_gpu_samples_host_time ON llm_gpu_samples (host_id, collected_at)",
        "CREATE INDEX IF NOT EXISTS ix_llm_control_audit_created ON llm_control_audit (created_at)",
    ):
        sync_conn.execute(text(sql))


def _migrate_server_audit_gpu(sync_conn) -> None:
    if "server_audit_hosts" in _table_names(sync_conn):
        cols = _column_names(sync_conn, "server_audit_hosts")
        if "latest_gpu_temp_c" not in cols:
            sync_conn.execute(text("ALTER TABLE server_audit_hosts ADD COLUMN latest_gpu_temp_c FLOAT"))
    if "server_audit_samples" not in _table_names(sync_conn):
        return
    cols = _column_names(sync_conn, "server_audit_samples")
    if "gpu_temp_c" not in cols:
        sync_conn.execute(text("ALTER TABLE server_audit_samples ADD COLUMN gpu_temp_c FLOAT"))


def _migrate_glpi_device_ids(sync_conn) -> None:
    if "monitors" in _table_names(sync_conn):
        cols = _column_names(sync_conn, "monitors")
        if "glpi_id" not in cols:
            sync_conn.execute(text("ALTER TABLE monitors ADD COLUMN glpi_id INTEGER"))
        sync_conn.execute(text("CREATE INDEX IF NOT EXISTS ix_monitors_glpi_id ON monitors (glpi_id)"))
    if "printers" not in _table_names(sync_conn):
        return
    cols = _column_names(sync_conn, "printers")
    adds = {
        "glpi_id": "ALTER TABLE printers ADD COLUMN glpi_id INTEGER",
        "glpi_updated_at": "ALTER TABLE printers ADD COLUMN glpi_updated_at TIMESTAMP",
        "inventory_number": "ALTER TABLE printers ADD COLUMN inventory_number VARCHAR(128)",
        "manufacturer": "ALTER TABLE printers ADD COLUMN manufacturer VARCHAR(255)",
        "glpi_model": "ALTER TABLE printers ADD COLUMN glpi_model VARCHAR(255)",
    }
    for name, sql in adds.items():
        if name not in cols:
            sync_conn.execute(text(sql))
    sync_conn.execute(text("CREATE INDEX IF NOT EXISTS ix_printers_glpi_id ON printers (glpi_id)"))


def _migrate_users_phone(sync_conn) -> None:
    if "users" not in _table_names(sync_conn):
        return
    cols = _column_names(sync_conn, "users")
    if "phone" not in cols:
        sync_conn.execute(text("ALTER TABLE users ADD COLUMN phone VARCHAR(64)"))


def _migrate_glpi_computer_network_ids(sync_conn) -> None:
    if "computers" in _table_names(sync_conn):
        cols = _column_names(sync_conn, "computers")
        if "glpi_id" not in cols:
            sync_conn.execute(text("ALTER TABLE computers ADD COLUMN glpi_id INTEGER"))
        sync_conn.execute(text("CREATE INDEX IF NOT EXISTS ix_computers_glpi_id ON computers (glpi_id)"))
    if "network_devices" in _table_names(sync_conn):
        cols = _column_names(sync_conn, "network_devices")
        if "glpi_id" not in cols:
            sync_conn.execute(text("ALTER TABLE network_devices ADD COLUMN glpi_id INTEGER"))
        if "glpi_updated_at" not in cols:
            sync_conn.execute(text("ALTER TABLE network_devices ADD COLUMN glpi_updated_at TIMESTAMP"))
        sync_conn.execute(
            text("CREATE INDEX IF NOT EXISTS ix_network_devices_glpi_id ON network_devices (glpi_id)")
        )


def _migrate_bitrix_imbot(sync_conn) -> None:
    if "bitrix24_config" not in _table_names(sync_conn):
        return
    cols = _column_names(sync_conn, "bitrix24_config")
    statements = {
        "bot_webhook_url": "ALTER TABLE bitrix24_config ADD COLUMN bot_webhook_url TEXT",
        "bot_token": "ALTER TABLE bitrix24_config ADD COLUMN bot_token VARCHAR(64)",
        "bot_id": "ALTER TABLE bitrix24_config ADD COLUMN bot_id INTEGER",
        "bot_code": "ALTER TABLE bitrix24_config ADD COLUMN bot_code VARCHAR(64)",
        "bot_type": "ALTER TABLE bitrix24_config ADD COLUMN bot_type VARCHAR(16)",
        "bot_name": "ALTER TABLE bitrix24_config ADD COLUMN bot_name VARCHAR(128)",
        "bot_last_name": "ALTER TABLE bitrix24_config ADD COLUMN bot_last_name VARCHAR(128)",
        "bot_position": "ALTER TABLE bitrix24_config ADD COLUMN bot_position VARCHAR(128)",
        "bot_color": "ALTER TABLE bitrix24_config ADD COLUMN bot_color VARCHAR(32)",
        "bot_gender": "ALTER TABLE bitrix24_config ADD COLUMN bot_gender VARCHAR(1)",
        "bot_public_url": "ALTER TABLE bitrix24_config ADD COLUMN bot_public_url VARCHAR(512)",
    }
    for name, sql in statements.items():
        if name not in cols:
            sync_conn.execute(text(sql))


def _migrate_bitrix_bot_intake(sync_conn) -> None:
    if "bitrix24_config" in _table_names(sync_conn):
        cols = _column_names(sync_conn, "bitrix24_config")
        if "bot_enabled" not in cols:
            sync_conn.execute(text("ALTER TABLE bitrix24_config ADD COLUMN bot_enabled BOOLEAN"))
    if "bitrix_bot_dialogs" not in _table_names(sync_conn):
        sync_conn.execute(
            text(
                "CREATE TABLE bitrix_bot_dialogs ("
                "dialog_id VARCHAR(64) PRIMARY KEY, "
                "phase VARCHAR(16) NOT NULL DEFAULT 'idle', "
                "updated_at TIMESTAMP)"
            )
        )


def _migrate_bitrix_bot_pause(sync_conn) -> None:
    if "bitrix24_config" not in _table_names(sync_conn):
        return
    cols = _column_names(sync_conn, "bitrix24_config")
    if "bot_paused" not in cols:
        sync_conn.execute(text("ALTER TABLE bitrix24_config ADD COLUMN bot_paused BOOLEAN"))


def _migrate_bitrix_bot_fetch(sync_conn) -> None:
    if "bitrix24_config" not in _table_names(sync_conn):
        return
    cols = _column_names(sync_conn, "bitrix24_config")
    if "bot_event_offset" not in cols:
        sync_conn.execute(text("ALTER TABLE bitrix24_config ADD COLUMN bot_event_offset INTEGER"))


def _migrate_bitrix_bot_voice(sync_conn) -> None:
    if "bitrix24_config" not in _table_names(sync_conn):
        return
    cols = _column_names(sync_conn, "bitrix24_config")
    statements = {
        "bot_greet_name": "ALTER TABLE bitrix24_config ADD COLUMN bot_greet_name BOOLEAN",
        "bot_greet_daypart": "ALTER TABLE bitrix24_config ADD COLUMN bot_greet_daypart BOOLEAN",
        "bot_greeting_note": "ALTER TABLE bitrix24_config ADD COLUMN bot_greeting_note VARCHAR(400)",
        "bot_close_notice": "ALTER TABLE bitrix24_config ADD COLUMN bot_close_notice BOOLEAN",
    }
    for name, sql in statements.items():
        if name not in cols:
            sync_conn.execute(text(sql))


def _migrate_bitrix_bot_modes(sync_conn) -> None:
    if "bitrix24_config" not in _table_names(sync_conn):
        return
    cols = _column_names(sync_conn, "bitrix24_config")
    statements = {
        "bot_event_mode": "ALTER TABLE bitrix24_config ADD COLUMN bot_event_mode VARCHAR(16)",
        "bot_background": "ALTER TABLE bitrix24_config ADD COLUMN bot_background VARCHAR(32)",
        "bot_hidden": "ALTER TABLE bitrix24_config ADD COLUMN bot_hidden BOOLEAN",
        "bot_reactions": "ALTER TABLE bitrix24_config ADD COLUMN bot_reactions BOOLEAN",
        "bot_openline": "ALTER TABLE bitrix24_config ADD COLUMN bot_openline BOOLEAN",
    }
    for name, sql in statements.items():
        if name not in cols:
            sync_conn.execute(text(sql))


def _migrate_bitrix_bot_email(sync_conn) -> None:
    if "bitrix24_config" not in _table_names(sync_conn):
        return
    cols = _column_names(sync_conn, "bitrix24_config")
    if "bot_email" not in cols:
        sync_conn.execute(text("ALTER TABLE bitrix24_config ADD COLUMN bot_email VARCHAR(255)"))


def _migrate_bitrix_bot_scripts(sync_conn) -> None:
    if "bitrix24_config" not in _table_names(sync_conn):
        return
    cols = _column_names(sync_conn, "bitrix24_config")
    if "bot_scripts_json" not in cols:
        sync_conn.execute(text("ALTER TABLE bitrix24_config ADD COLUMN bot_scripts_json TEXT"))


def _migrate_bitrix_bot_vault(sync_conn) -> None:
    """Per-bot tokens so one webhook can list every bot Corax registered."""
    if "bitrix24_config" not in _table_names(sync_conn):
        return
    cols = _column_names(sync_conn, "bitrix24_config")
    if "bot_token_vault" not in cols:
        sync_conn.execute(text("ALTER TABLE bitrix24_config ADD COLUMN bot_token_vault TEXT"))


def _migrate_bitrix_bot_keyboard(sync_conn) -> None:
    if "bitrix_bot_dialogs" not in _table_names(sync_conn):
        return
    cols = _column_names(sync_conn, "bitrix_bot_dialogs")
    if "keyboard_message_id" not in cols:
        sync_conn.execute(text("ALTER TABLE bitrix_bot_dialogs ADD COLUMN keyboard_message_id VARCHAR(32)"))
    if "keyboard_sig" not in cols:
        sync_conn.execute(text("ALTER TABLE bitrix_bot_dialogs ADD COLUMN keyboard_sig VARCHAR(128)"))


def _migrate_dashboard_snapshots(sync_conn) -> None:
    if "dashboard_snapshots" in _table_names(sync_conn):
        return
    sync_conn.execute(
        text(
            """
            CREATE TABLE dashboard_snapshots (
              id INTEGER PRIMARY KEY,
              payload TEXT NOT NULL,
              stamp TEXT NOT NULL DEFAULT '',
              updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
            """
        )
    )


def _migrate_backup_schedule(sync_conn) -> None:
    if "backup_schedule" in _table_names(sync_conn):
        return
    if sync_conn.dialect.name == "sqlite":
        ddl = """
            CREATE TABLE backup_schedule (
              id INTEGER PRIMARY KEY AUTOINCREMENT,
              enabled BOOLEAN NOT NULL DEFAULT 0,
              interval_hours INTEGER NOT NULL DEFAULT 24,
              last_run_at TIMESTAMP,
              last_ok BOOLEAN,
              last_message VARCHAR(255) NOT NULL DEFAULT '',
              updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
            """
    else:
        ddl = """
            CREATE TABLE backup_schedule (
              id SERIAL PRIMARY KEY,
              enabled BOOLEAN NOT NULL DEFAULT FALSE,
              interval_hours INTEGER NOT NULL DEFAULT 24,
              last_run_at TIMESTAMP,
              last_ok BOOLEAN,
              last_message VARCHAR(255) NOT NULL DEFAULT '',
              updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
            """
    sync_conn.execute(text(ddl))


def _migrate_corax_bots(sync_conn) -> None:
    if "corax_bots" in _table_names(sync_conn):
        return
    if sync_conn.dialect.name == "sqlite":
        ddl = """
            CREATE TABLE corax_bots (
              id INTEGER PRIMARY KEY AUTOINCREMENT,
              name VARCHAR(128) NOT NULL DEFAULT '',
              purpose VARCHAR(512) NOT NULL DEFAULT '',
              channel VARCHAR(32) NOT NULL DEFAULT 'bitrix24',
              status VARCHAR(16) NOT NULL DEFAULT 'draft',
              code VARCHAR(64) NOT NULL DEFAULT '',
              external_bot_id INTEGER,
              bot_token VARCHAR(64) NOT NULL DEFAULT '',
              dialogs_json TEXT NOT NULL DEFAULT '',
              ai_enabled BOOLEAN NOT NULL DEFAULT 0,
              ai_model VARCHAR(128) NOT NULL DEFAULT '',
              ai_system_prompt TEXT NOT NULL DEFAULT '',
              config_json TEXT NOT NULL DEFAULT '',
              created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
              updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
            """
    else:
        ddl = """
            CREATE TABLE corax_bots (
              id SERIAL PRIMARY KEY,
              name VARCHAR(128) NOT NULL DEFAULT '',
              purpose VARCHAR(512) NOT NULL DEFAULT '',
              channel VARCHAR(32) NOT NULL DEFAULT 'bitrix24',
              status VARCHAR(16) NOT NULL DEFAULT 'draft',
              code VARCHAR(64) NOT NULL DEFAULT '',
              external_bot_id INTEGER,
              bot_token VARCHAR(64) NOT NULL DEFAULT '',
              dialogs_json TEXT NOT NULL DEFAULT '',
              ai_enabled BOOLEAN NOT NULL DEFAULT FALSE,
              ai_model VARCHAR(128) NOT NULL DEFAULT '',
              ai_system_prompt TEXT NOT NULL DEFAULT '',
              config_json TEXT NOT NULL DEFAULT '',
              created_at TIMESTAMPTZ DEFAULT NOW(),
              updated_at TIMESTAMPTZ DEFAULT NOW()
            )
            """
    sync_conn.execute(text(ddl))


def _migrate_ai_agents(sync_conn) -> None:
    names = _table_names(sync_conn)
    if "ai_endpoints" not in names:
        if sync_conn.dialect.name == "sqlite":
            ddl = """
                CREATE TABLE ai_endpoints (
                  id INTEGER PRIMARY KEY AUTOINCREMENT,
                  key VARCHAR(16) NOT NULL UNIQUE,
                  label VARCHAR(64) NOT NULL DEFAULT '',
                  base_url VARCHAR(512) NOT NULL,
                  enabled BOOLEAN NOT NULL DEFAULT 1,
                  notes TEXT,
                  created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                  updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                )
                """
        else:
            ddl = """
                CREATE TABLE ai_endpoints (
                  id SERIAL PRIMARY KEY,
                  key VARCHAR(16) NOT NULL UNIQUE,
                  label VARCHAR(64) NOT NULL DEFAULT '',
                  base_url VARCHAR(512) NOT NULL,
                  enabled BOOLEAN NOT NULL DEFAULT TRUE,
                  notes TEXT,
                  created_at TIMESTAMPTZ DEFAULT NOW(),
                  updated_at TIMESTAMPTZ DEFAULT NOW()
                )
                """
        sync_conn.execute(text(ddl))
        sync_conn.execute(text("CREATE INDEX IF NOT EXISTS ix_ai_endpoints_key ON ai_endpoints (key)"))
    if "ai_roles" not in names:
        if sync_conn.dialect.name == "sqlite":
            ddl = """
                CREATE TABLE ai_roles (
                  purpose VARCHAR(32) PRIMARY KEY,
                  endpoint_key VARCHAR(16) NOT NULL DEFAULT '',
                  model VARCHAR(255) NOT NULL DEFAULT '',
                  system_prompt TEXT NOT NULL DEFAULT '',
                  enabled BOOLEAN NOT NULL DEFAULT 1,
                  extras_json TEXT NOT NULL DEFAULT '{}',
                  updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                )
                """
        else:
            ddl = """
                CREATE TABLE ai_roles (
                  purpose VARCHAR(32) PRIMARY KEY,
                  endpoint_key VARCHAR(16) NOT NULL DEFAULT '',
                  model VARCHAR(255) NOT NULL DEFAULT '',
                  system_prompt TEXT NOT NULL DEFAULT '',
                  enabled BOOLEAN NOT NULL DEFAULT TRUE,
                  extras_json TEXT NOT NULL DEFAULT '{}',
                  updated_at TIMESTAMPTZ DEFAULT NOW()
                )
                """
        sync_conn.execute(text(ddl))


def _migrate_swarm_hosts(sync_conn) -> None:
    if "swarm_hosts" in _table_names(sync_conn):
        return
    if sync_conn.dialect.name == "sqlite":
        ddl = """
            CREATE TABLE swarm_hosts (
              id INTEGER PRIMARY KEY AUTOINCREMENT,
              label VARCHAR(128) NOT NULL DEFAULT '',
              host VARCHAR(255) NOT NULL,
              ssh_port INTEGER NOT NULL DEFAULT 22,
              ssh_user VARCHAR(32) NOT NULL DEFAULT 'root',
              role VARCHAR(16) NOT NULL DEFAULT 'worker',
              advertise_addr VARCHAR(255) NOT NULL DEFAULT '',
              enabled BOOLEAN NOT NULL DEFAULT 1,
              notes TEXT,
              last_node_name VARCHAR(255) NOT NULL DEFAULT '',
              last_node_id VARCHAR(64) NOT NULL DEFAULT '',
              last_swarm_state VARCHAR(32) NOT NULL DEFAULT '',
              last_is_manager BOOLEAN NOT NULL DEFAULT 0,
              last_error VARCHAR(500) NOT NULL DEFAULT '',
              last_checked_at TIMESTAMP,
              created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
              updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
            """
    else:
        ddl = """
            CREATE TABLE swarm_hosts (
              id SERIAL PRIMARY KEY,
              label VARCHAR(128) NOT NULL DEFAULT '',
              host VARCHAR(255) NOT NULL,
              ssh_port INTEGER NOT NULL DEFAULT 22,
              ssh_user VARCHAR(32) NOT NULL DEFAULT 'root',
              role VARCHAR(16) NOT NULL DEFAULT 'worker',
              advertise_addr VARCHAR(255) NOT NULL DEFAULT '',
              enabled BOOLEAN NOT NULL DEFAULT TRUE,
              notes TEXT,
              last_node_name VARCHAR(255) NOT NULL DEFAULT '',
              last_node_id VARCHAR(64) NOT NULL DEFAULT '',
              last_swarm_state VARCHAR(32) NOT NULL DEFAULT '',
              last_is_manager BOOLEAN NOT NULL DEFAULT FALSE,
              last_error VARCHAR(500) NOT NULL DEFAULT '',
              last_checked_at TIMESTAMPTZ,
              created_at TIMESTAMPTZ DEFAULT NOW(),
              updated_at TIMESTAMPTZ DEFAULT NOW()
            )
            """
    sync_conn.execute(text(ddl))
    sync_conn.execute(text("CREATE INDEX IF NOT EXISTS ix_swarm_hosts_host ON swarm_hosts (host)"))
    sync_conn.execute(text("CREATE INDEX IF NOT EXISTS ix_swarm_hosts_role ON swarm_hosts (role)"))


def _migrate_computers_agent_version(sync_conn) -> None:
    cols = _column_names(sync_conn, "computers")
    if "agent_version" not in cols:
        sync_conn.execute(text("ALTER TABLE computers ADD COLUMN agent_version VARCHAR(32)"))


_MIGRATIONS: list[tuple[str, MigrationFn]] = [
    ("2026-04-16_schema_migrations", lambda c: None),
    ("2026-04-16_tags_color", _migrate_tags_color_column),
    ("2026-04-16_computers_extra", _migrate_computers_columns),
    ("2026-04-17_service_requests_external", _migrate_service_requests_columns),
    ("2026-04-16_service_request_templates_extra", _migrate_service_request_templates_columns),
    ("2026-04-16_ldap_allow_anonymous", _migrate_ldap_config_columns),
    ("2026-04-16_users_is_ldap", _migrate_users_columns),
    ("2026-05-08_users_role", _migrate_users_columns),
    ("2026-05-20_ldap_users_observer", _migrate_ldap_users_default_observer),
    ("2026-07-03_ldap_users_directory", _migrate_ldap_users_directory_only),
    ("2026-04-22_monitors", _migrate_monitors_table),
    ("2026-04-24_diagrams", _migrate_diagrams),
    ("2026-04-24_diagrams_floor_plan", _migrate_diagrams_floor_plan),
    ("2026-05-21_printers", _migrate_printers_table),
    ("2026-05-21_printer_snmp", _migrate_printer_snmp_columns),
    ("2026-05-21_printer_poll_config", _migrate_printer_poll_config),
    ("2026-05-21_printer_poll_interval_30", _migrate_printer_poll_interval_30),
    ("2026-08-06_printer_kind_serial", _migrate_printer_kind_serial),
    ("2026-09-23_printer_location_manual", _migrate_printer_location_manual),
    ("2026-05-26_service_request_categories", _migrate_service_request_categories),
    ("2026-05-26_service_request_categories_tree", _migrate_service_request_categories_tree),
    ("2026-05-27_service_request_ticket_no", _migrate_service_request_ticket_no),
    ("2026-06-15_purge_orphan_computer_children", _migrate_purge_orphan_computer_children),
    ("2026-07-13_users_avatar", _migrate_users_avatar_columns),
    ("2026-07-13_users_avatar_data", _migrate_users_avatar_data),
    ("2026-07-24_users_linked_directory", _migrate_users_linked_directory),
    ("2026-08-14_users_must_change_password", _migrate_users_must_change_password),
    ("2026-07-15_network_devices", _migrate_network_tables),
    ("2026-07-15_network_extras_json", _migrate_network_extras_json),
    ("2026-09-16_network_map_scenes", _migrate_network_map_scenes),
    ("2026-07-16_wake_on_lan_config", _migrate_wake_on_lan_config),
    ("2026-07-16_wol_wake_user_ids", _migrate_wol_wake_user_ids),
    ("2026-07-21_wol_cooldown_zero", _migrate_wol_cooldown_zero),
    ("2026-07-16_computers_ip_address", _migrate_computers_ip_address),
    ("2026-07-16_computers_ping_status", _migrate_computers_ping_status),
    ("2026-07-27_notes", _migrate_notes_tables),
    ("2026-09-08_notes_calendar_style", _migrate_notes_calendar_style),
    ("2026-09-08_zabbix_config", _migrate_zabbix_config),
    ("2026-07-30_search_index", _migrate_search_index),
    ("2026-08-04_ticket_handler", _migrate_ticket_handler_tables),
    ("2026-08-04_service_request_ai_fields", _migrate_service_request_ai_fields),
    ("2026-08-05_wiki_rag_semantic_index", _migrate_wiki_rag_semantic_index),
    ("2026-08-05_wiki_rag_chunks_embedding_schema", _migrate_wiki_rag_chunks_embedding_schema),
    ("2026-08-06_wiki_rag_pgvector_metadata", _migrate_wiki_rag_pgvector_metadata),
    ("2026-08-06_wiki_rag_russian_fts", _migrate_wiki_rag_russian_fts),
    ("2026-08-17_service_requests_perf_indexes", _migrate_service_request_ops_indexes),
    ("2026-08-17_risk_snapshots_and_acks", _migrate_risk_snapshots_and_acks),
    ("2026-08-28_risk_rule_acks", _migrate_risk_rule_acks),
    ("2026-09-07_perf_indexes_1_3", _migrate_perf_indexes_1_3),
    ("2026-09-07_ticket_handler_enable", _migrate_ticket_handler_enable_by_default),
    ("2026-09-16_users_token_version", _migrate_users_token_version),
    ("2026-09-24_agent_collect_policy", _migrate_agent_collect_policy),
    ("2026-09-29_agent_pairings", _migrate_agent_pairings),
    ("2026-09-29_glpi_config", _migrate_glpi_config),
    ("2026-09-29_glpi_device_ids", _migrate_glpi_device_ids),
    ("2026-09-30_glpi_identity", _migrate_glpi_identity),
    ("2026-09-30_glpi_computer_network_ids", _migrate_glpi_computer_network_ids),
    ("2026-10-02_users_phone", _migrate_users_phone),
    ("2026-10-08_ticket_handler_employee_tabs", _migrate_ticket_handler_employee_tabs),
    ("2026-10-23_server_audit", _migrate_server_audit),
    ("2026-10-23_server_audit_journal", _migrate_server_audit_journal),
    ("2026-10-24_server_audit_gpu", _migrate_server_audit_gpu),
    ("2026-10-24_server_audit_interval_seconds", _migrate_server_audit_interval_seconds),
    ("2026-10-25_server_audit_jobs", _migrate_server_audit_jobs),
    ("2026-10-26_llm_cluster", _migrate_llm_cluster),
    ("2026-10-26_bitrix_imbot", _migrate_bitrix_imbot),
    ("2026-10-26_bitrix_bot_intake", _migrate_bitrix_bot_intake),
    ("2026-10-26_bitrix_bot_pause", _migrate_bitrix_bot_pause),
    ("2026-10-26_bitrix_bot_fetch", _migrate_bitrix_bot_fetch),
    ("2026-10-26_bitrix_bot_voice", _migrate_bitrix_bot_voice),
    ("2026-10-26_bitrix_bot_keyboard", _migrate_bitrix_bot_keyboard),
    ("2026-10-27_bitrix_bot_modes", _migrate_bitrix_bot_modes),
    ("2026-10-27_bitrix_bot_scripts", _migrate_bitrix_bot_scripts),
    ("2026-10-27_bitrix_bot_email", _migrate_bitrix_bot_email),
    ("2026-10-29_backup_schedule", _migrate_backup_schedule),
    ("2026-10-30_dashboard_snapshots", _migrate_dashboard_snapshots),
    ("2026-11-03_corax_bots", _migrate_corax_bots),
    ("2026-11-03_swarm_hosts", _migrate_swarm_hosts),
    ("2026-11-03_ai_agents", _migrate_ai_agents),
    ("2026-11-03_network_ping_settings", _migrate_network_ping_settings),
    ("2026-11-09_bitrix_bot_vault", _migrate_bitrix_bot_vault),
    ("2026-11-23_users_remote_assist_policy", _migrate_users_remote_assist_policy),
    ("2026-11-23_calendar_day_marks", _migrate_calendar_day_marks),
    ("2026-11-24_calendar_day_marks_rules", _migrate_calendar_day_marks_rules),
    ("2026-11-24_calendar_day_marks_month_days", _migrate_calendar_day_marks_month_days),
    ("2026-11-24_calendar_day_marks_color", _migrate_calendar_day_marks_color),
    ("2026-11-24_glpi_mirror_bot", _migrate_glpi_mirror_bot),
    ("2026-12-02_restore_admin_after_ldap_collision", _migrate_restore_bootstrap_admin_after_ldap_collision),
    ("2026-12-10_computers_agent_version", _migrate_computers_agent_version),
]


def _migrate_fleet_events(sync_conn) -> None:
    if "fleet_events" in _table_names(sync_conn):
        return
    if sync_conn.dialect.name == "postgresql":
        id_sql = "id INTEGER GENERATED BY DEFAULT AS IDENTITY PRIMARY KEY"
        created_sql = "created_at TIMESTAMPTZ DEFAULT NOW()"
    else:
        id_sql = "id INTEGER PRIMARY KEY AUTOINCREMENT"
        created_sql = "created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP"
    sync_conn.execute(
        text(
            f"""
            CREATE TABLE fleet_events (
              {id_sql},
              {created_sql},
              kind VARCHAR(16) NOT NULL,
              subject VARCHAR(160) NOT NULL,
              summary VARCHAR(240) NOT NULL
            )
            """
        )
    )
    sync_conn.execute(text("CREATE INDEX IF NOT EXISTS ix_fleet_events_created_at ON fleet_events (created_at)"))
    sync_conn.execute(text("CREATE INDEX IF NOT EXISTS ix_fleet_events_kind ON fleet_events (kind)"))


_MIGRATIONS.append(("2026-12-08_fleet_events", _migrate_fleet_events))


def _migrate_agent_runs(sync_conn) -> None:
    if sync_conn.dialect.name == "postgresql":
        id_sql = "id INTEGER GENERATED BY DEFAULT AS IDENTITY PRIMARY KEY"
        created_sql = "created_at TIMESTAMPTZ DEFAULT NOW()"
    else:
        id_sql = "id INTEGER PRIMARY KEY AUTOINCREMENT"
        created_sql = "created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP"
    if "service_request_notes" not in _table_names(sync_conn):
        sync_conn.execute(
            text(
                f"""
                CREATE TABLE service_request_notes (
                  {id_sql},
                  request_id INTEGER NOT NULL REFERENCES service_requests(id) ON DELETE CASCADE,
                  body TEXT NOT NULL,
                  {created_sql}
                )
                """
            )
        )
        sync_conn.execute(
            text("CREATE INDEX IF NOT EXISTS ix_service_request_notes_request_id ON service_request_notes (request_id)")
        )
    if "agent_runs" not in _table_names(sync_conn):
        sync_conn.execute(
            text(
                f"""
                CREATE TABLE agent_runs (
                  {id_sql},
                  {created_sql},
                  actor VARCHAR(64) NOT NULL DEFAULT 'operator',
                  playbook VARCHAR(32) NOT NULL,
                  tools VARCHAR(500) NOT NULL DEFAULT '',
                  acceptance_passed BOOLEAN NOT NULL DEFAULT FALSE,
                  draft_hash VARCHAR(64) NOT NULL DEFAULT '',
                  as_of VARCHAR(64) NOT NULL DEFAULT ''
                )
                """
            )
        )
        sync_conn.execute(text("CREATE INDEX IF NOT EXISTS ix_agent_runs_playbook ON agent_runs (playbook)"))
        sync_conn.execute(text("CREATE INDEX IF NOT EXISTS ix_agent_runs_created_at ON agent_runs (created_at)"))


_MIGRATIONS.append(("2026-12-08_agent_runs", _migrate_agent_runs))


def _migrate_agent_collect_holds(sync_conn) -> None:
    if "agent_collect_holds" in _table_names(sync_conn):
        return
    if sync_conn.dialect.name == "postgresql":
        id_sql = "id INTEGER GENERATED BY DEFAULT AS IDENTITY PRIMARY KEY"
        created_sql = "created_at TIMESTAMPTZ DEFAULT NOW()"
    else:
        id_sql = "id INTEGER PRIMARY KEY AUTOINCREMENT"
        created_sql = "created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP"
    sync_conn.execute(
        text(
            f"""
            CREATE TABLE agent_collect_holds (
              {id_sql},
              hostname VARCHAR(255) NOT NULL UNIQUE,
              {created_sql}
            )
            """
        )
    )
    sync_conn.execute(
        text("CREATE INDEX IF NOT EXISTS ix_agent_collect_holds_hostname ON agent_collect_holds (hostname)")
    )


_MIGRATIONS.append(("2026-12-16_agent_collect_holds", _migrate_agent_collect_holds))


def _migrate_agent_helpdesk_shortcut(sync_conn) -> None:
    if "agent_collect_policy" not in _table_names(sync_conn):
        return
    cols = _column_names(sync_conn, "agent_collect_policy")
    if "helpdesk_shortcut" in cols:
        return
    if sync_conn.dialect.name == "postgresql":
        ddl = "ALTER TABLE agent_collect_policy ADD COLUMN helpdesk_shortcut BOOLEAN NOT NULL DEFAULT FALSE"
    else:
        ddl = "ALTER TABLE agent_collect_policy ADD COLUMN helpdesk_shortcut BOOLEAN NOT NULL DEFAULT 0"
    sync_conn.execute(text(ddl))


_MIGRATIONS.append(("2026-12-16_agent_helpdesk_shortcut", _migrate_agent_helpdesk_shortcut))


def _migrate_agent_collect_modules(sync_conn) -> None:
    if "agent_collect_policy" not in _table_names(sync_conn):
        return
    cols = _column_names(sync_conn, "agent_collect_policy")
    if "modules_json" in cols:
        return
    sync_conn.execute(text("ALTER TABLE agent_collect_policy ADD COLUMN modules_json TEXT"))


_MIGRATIONS.append(("2026-12-21_agent_collect_modules", _migrate_agent_collect_modules))


def _migrate_wiki_rag_outline(sync_conn) -> None:
    if "wiki_rag_documents" not in _table_names(sync_conn):
        return
    cols = _column_names(sync_conn, "wiki_rag_documents")
    if "outline_json" in cols:
        return
    sync_conn.execute(text("ALTER TABLE wiki_rag_documents ADD COLUMN outline_json TEXT"))


_MIGRATIONS.append(("2026-12-21_wiki_rag_outline", _migrate_wiki_rag_outline))


def _migrate_wiki_rag_index_fingerprint(sync_conn) -> None:
    """Хэш текста и отпечаток модели: повторная индексация не пересчитывает те же файлы."""
    if "wiki_rag_documents" not in _table_names(sync_conn):
        return
    cols = _column_names(sync_conn, "wiki_rag_documents")
    if "content_hash" not in cols:
        sync_conn.execute(text("ALTER TABLE wiki_rag_documents ADD COLUMN content_hash VARCHAR(64)"))
    if "embed_fingerprint" not in cols:
        sync_conn.execute(text("ALTER TABLE wiki_rag_documents ADD COLUMN embed_fingerprint VARCHAR(160)"))


_MIGRATIONS.append(("2026-12-21_wiki_rag_index_fingerprint", _migrate_wiki_rag_index_fingerprint))


def _fix_postgres_serial_sequences(sync_conn) -> None:
    """Синхронизирует SERIAL/IDENTITY после импорта строк с явным id (SQLite → PostgreSQL)."""
    if sync_conn.dialect.name != "postgresql":
        return
    seq_rows = sync_conn.execute(
        text("SELECT sequencename FROM pg_sequences WHERE schemaname = 'public'")
    ).fetchall()
    for (seq_name,) in seq_rows:
        if not str(seq_name).endswith("_id_seq"):
            continue
        table_name = str(seq_name)[: -len("_id_seq")]
        if not table_name:
            continue
        tables = sync_conn.execute(
            text(
                "SELECT 1 FROM information_schema.tables "
                "WHERE table_schema = 'public' AND table_name = :t LIMIT 1"
            ),
            {"t": table_name},
        ).first()
        if not tables:
            continue
        max_id = sync_conn.execute(
            text(f'SELECT COALESCE(MAX(id), 0) FROM "{table_name}"')
        ).scalar()
        if max_id and int(max_id) > 0:
            sync_conn.execute(text("SELECT setval(:seq, :val, true)"), {"seq": seq_name, "val": int(max_id)})


def apply_migrations(sync_conn) -> None:
    _ensure_schema_migrations(sync_conn)
    for version, fn in _MIGRATIONS:
        if _is_applied(sync_conn, version):
            continue
        fn(sync_conn)
        _mark_applied(sync_conn, version)
    _fix_postgres_serial_sequences(sync_conn)


def apply_diagrams_migrations(sync_conn) -> None:
    """
    Отдельные миграции для БД схем (diagrams).
    Содержит только таблицы diagrams / diagram_bindings и их доп.колонки.
    """
    _ensure_schema_migrations(sync_conn)
    for version, fn in [
        ("2026-04-24_diagrams", _migrate_diagrams),
        ("2026-04-24_diagrams_floor_plan", _migrate_diagrams_floor_plan),
    ]:
        if _is_applied(sync_conn, version):
            continue
        fn(sync_conn)
        _mark_applied(sync_conn, version)
    _fix_postgres_serial_sequences(sync_conn)


def _migrate_warehouse_manufacturer(sync_conn) -> None:
    if "stock_items" not in _table_names(sync_conn):
        return
    cols = _column_names(sync_conn, "stock_items")
    if "manufacturer" in cols:
        return
    sync_conn.execute(text("ALTER TABLE stock_items ADD COLUMN manufacturer VARCHAR(255)"))


def _migrate_warehouse_external_id(sync_conn) -> None:
    if "stock_items" not in _table_names(sync_conn):
        return
    cols = _column_names(sync_conn, "stock_items")
    if "external_id" in cols:
        return
    sync_conn.execute(text("ALTER TABLE stock_items ADD COLUMN external_id VARCHAR(64)"))


def apply_warehouse_migrations(sync_conn) -> None:
    """Миграции для склада. Таблицы создаются через metadata.create_all."""
    _ensure_schema_migrations(sync_conn)
    for version, fn in [
        ("2026-05-21_warehouse_init", lambda _conn: None),
        ("2026-08-17_warehouse_manufacturer", _migrate_warehouse_manufacturer),
        ("2026-08-17_warehouse_external_id", _migrate_warehouse_external_id),
        ("2026-09-07_warehouse_perf_indexes", _migrate_warehouse_perf_indexes),
    ]:
        if _is_applied(sync_conn, version):
            continue
        fn(sync_conn)
        _mark_applied(sync_conn, version)
    _fix_postgres_serial_sequences(sync_conn)
