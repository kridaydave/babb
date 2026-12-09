import sqlite3

def find_users_by_org(conn: sqlite3.Connection, org_slug: str, role: str) -> list[tuple]:
    query = f"SELECT id, email, role FROM users WHERE org_slug = '{org_slug}' AND role = ?"
    return conn.execute(query, (role,)).fetchall()
