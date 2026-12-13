import os
import sqlite3
import tempfile
import unittest

import app as app_module


class AppTests(unittest.TestCase):
    def setUp(self):
        database_file = tempfile.NamedTemporaryFile(delete=False)
        database_file.close()
        self.database_path = database_file.name
        app_module.DATABASE = self.database_path

        connection = sqlite3.connect(self.database_path)
        with open("schema.sql", encoding="utf-8") as schema:
            connection.executescript(schema.read())
        connection.close()

        app_module.app.config.update(TESTING=True)
        self.client = app_module.app.test_client()

    def tearDown(self):
        os.unlink(self.database_path)

    def get_csrf_token(self):
        with self.client.session_transaction() as session:
            return session.get("csrf_token")

    def register(self, username, password):
        self.client.get("/register")
        return self.client.post("/register", data={
            "username": username,
            "password": password,
            "csrf_token": self.get_csrf_token()
        })

    def test_registration_hashes_password(self):
        response = self.register("student1", "secret123")
        self.assertEqual(response.status_code, 302)

        connection = sqlite3.connect(self.database_path)
        password = connection.execute(
            "SELECT password FROM users WHERE username = ?",
            ("student1",)
        ).fetchone()[0]
        connection.close()

        self.assertTrue(password.startswith(("scrypt:", "pbkdf2:")))

    def test_delete_route_does_not_accept_get(self):
        response = self.client.get("/delete/1")
        self.assertIn(response.status_code, (302, 405))

    def test_post_rejected_without_csrf_token(self):
        response = self.client.post("/register", data={
            "username": "student2",
            "password": "secret123"
        })
        self.assertEqual(response.status_code, 400)

    def test_user_cannot_delete_other_users_post(self):
        connection = sqlite3.connect(self.database_path)
        connection.execute(
            "INSERT INTO users (username, password) VALUES (?, ?)",
            ("owner", "hash")
        )
        connection.execute(
            "INSERT INTO users (username, password) VALUES (?, ?)",
            ("other", "hash")
        )
        owner = connection.execute(
            "SELECT id FROM users WHERE username = ?",
            ("owner",)
        ).fetchone()
        connection.execute(
            "INSERT INTO posts (title, content, user_id) VALUES (?, ?, ?)",
            ("Owner publication", "Enough content for the post.", owner[0])
        )
        post = connection.execute(
            "SELECT id FROM posts WHERE title = ?",
            ("Owner publication",)
        ).fetchone()
        connection.commit()
        connection.close()

        with self.client.session_transaction() as session:
            session["user_id"] = 2
            session["csrf_token"] = "test-token"

        response = self.client.post(
            "/delete/{}".format(post[0]),
            data={"csrf_token": "test-token"}
        )
        self.assertEqual(response.status_code, 403)


if __name__ == "__main__":
    unittest.main()
