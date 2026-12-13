import sqlite3
import os

DATABASE = os.path.join(os.path.dirname(__file__), "database.db")


def get_connection():
    connection = sqlite3.connect(DATABASE)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA foreign_keys = ON")
    return connection


def create_database():
    connection = get_connection()
    schema_path = os.path.join(os.path.dirname(__file__), "schema.sql")
    with open(schema_path, encoding="utf-8") as file:
        connection.executescript(file.read())

    connection.close()


def initialize_database(database_path=DATABASE):
    connection = sqlite3.connect(database_path)
    connection.execute("PRAGMA foreign_keys = ON")
    schema_path = os.path.join(os.path.dirname(__file__), "schema.sql")

    with open(schema_path, encoding="utf-8") as file:
        connection.executescript(file.read())

    for table, column in (
        ("users", "registered_at"),
        ("posts", "publication_date")
    ):
        columns = connection.execute(
            "PRAGMA table_info({})".format(table)
        ).fetchall()
        if column not in [row[1] for row in columns]:
            connection.execute(
                "ALTER TABLE {} ADD COLUMN {} TEXT".format(table, column)
            )

        if table == "users":
            connection.execute(
                """
                UPDATE users
                SET registered_at = CURRENT_TIMESTAMP
                WHERE registered_at IS NULL OR registered_at = ''
                """
            )

    post_columns = connection.execute("PRAGMA table_info(posts)").fetchall()
    if "created_at" in [row[1] for row in post_columns]:
        connection.execute("ALTER TABLE posts DROP COLUMN created_at")

    connection.commit()
    connection.close()


if __name__ == "__main__":
    initialize_database()
