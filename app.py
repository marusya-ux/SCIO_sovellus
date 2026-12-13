import sqlite3
import os
import secrets
from datetime import datetime

from database import initialize_database
from flask import (
    Flask,
    abort,
    flash,
    redirect,
    render_template,
    request,
    session,
    url_for,
)
from werkzeug.security import check_password_hash, generate_password_hash

app = Flask(__name__)

app.secret_key = os.environ.get("SECRET_KEY") or secrets.token_hex(32)

DATABASE = os.path.join(app.root_path, "database.db")
initialized_database = None


def get_connection():
    global initialized_database
    if initialized_database != DATABASE:
        initialize_database(DATABASE)
        initialized_database = DATABASE

    connection = sqlite3.connect(DATABASE)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA foreign_keys = ON")
    return connection


def format_date(value):
    if not value:
        return ""
    try:
        date = datetime.fromisoformat(value)
        if len(value) == 10:
            return date.strftime("%d %b %Y")
        return date.strftime("%d %b %Y at %H:%M")
    except ValueError:
        return value


app.add_template_filter(format_date, "datetime")


def valid_publication_date(value):
    try:
        return datetime.strptime(value, "%Y-%m-%d").strftime("%Y-%m-%d") == value
    except ValueError:
        return False


def csrf_token():
    if "csrf_token" not in session:
        session["csrf_token"] = secrets.token_hex(32)
    return session["csrf_token"]


def password_matches(password_hash, password):
    if password_hash.startswith(("pbkdf2:", "scrypt:", "argon2:")):
        return check_password_hash(password_hash, password)
    return secrets.compare_digest(password_hash, password)


@app.before_request
def check_csrf():
    if request.method in ("POST", "PUT", "PATCH", "DELETE"):
        token = request.form.get("csrf_token")
        if not token or not secrets.compare_digest(token, csrf_token()):
            abort(400)


@app.context_processor
def add_csrf_token():
    return {"csrf_token": csrf_token()}


@app.errorhandler(400)
def bad_request(_error):
    del _error
    return render_template("error.html", message="The request was invalid."), 400


@app.errorhandler(403)
def forbidden(_error):
    del _error
    return render_template("error.html", message="You cannot access this page."), 403


@app.errorhandler(404)
def not_found(_error):
    del _error
    return render_template("error.html", message="The page was not found."), 404


@app.errorhandler(500)
def server_error(_error):
    del _error
    return render_template("error.html", message="An unexpected error occurred."), 500


@app.route("/", methods=["GET"])
def index():
    connection = get_connection()
    search = request.args.get("search", "").strip()

    if search:
        posts = connection.execute(
            """
            SELECT posts.id, posts.title, posts.content, posts.user_id,
                   posts.publication_date, users.id AS author_id,
                   users.username AS author_username,
                   (SELECT COUNT(*) FROM comments
                    WHERE comments.post_id = posts.id) AS comment_count
            FROM posts
            JOIN users ON users.id = posts.user_id
            WHERE posts.title LIKE ? OR posts.content LIKE ?
            ORDER BY posts.publication_date DESC, posts.id DESC
            """,
            (f"%{search}%", f"%{search}%")
        ).fetchall()

    else:
        posts = connection.execute(
            """
            SELECT posts.id, posts.title, posts.content, posts.user_id,
                   posts.publication_date, users.id AS author_id,
                   users.username AS author_username,
                   (SELECT COUNT(*) FROM comments
                    WHERE comments.post_id = posts.id) AS comment_count
            FROM posts
            JOIN users ON users.id = posts.user_id
            ORDER BY posts.publication_date DESC, posts.id DESC
            """
        ).fetchall()

    posts_with_comments = []

    for post in posts:

        comments = connection.execute(
            """
            SELECT comments.id, comments.content, users.id AS user_id,
                   users.username
            FROM comments
            JOIN users ON comments.user_id = users.id
            WHERE comments.post_id = ?
            ORDER BY comments.id
            """,
            (post["id"],)
        ).fetchall()

        categories = connection.execute(
            """
            SELECT categories.id, categories.name
            FROM categories
            JOIN post_categories
            ON categories.id = post_categories.category_id
            WHERE post_categories.post_id = ?
            ORDER BY categories.name
            """,
            (post["id"],)
        ).fetchall()
        posts_with_comments.append(
            {
                "post": post,
                "comments": comments,
                "categories": categories
            }
        )
    connection.close()

    return render_template(
        "index.html",
        posts=posts_with_comments,
        search=search
    )


@app.route("/register", methods=["GET", "POST"])
def register():
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")

        if len(username) < 3 or len(username) > 30:
            flash("Username must be between 3 and 30 characters.")
            return render_template("register.html")

        if len(password) < 8 or len(password) > 128:
            flash("Password must be between 8 and 128 characters.")
            return render_template("register.html")

        connection = get_connection()
        try:
            connection.execute(
                """
                INSERT INTO users (username, password, registered_at)
                VALUES (?, ?, CURRENT_TIMESTAMP)
                """,
                (username, generate_password_hash(password))
            )
            connection.commit()
        except sqlite3.IntegrityError:
            connection.close()
            flash("Username is already taken.")
            return render_template("register.html")
        connection.close()

        flash("Account created. You can now log in.")
        return redirect(url_for("login"))

    return render_template("register.html")


@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        connection = get_connection()
        user = connection.execute(
            "SELECT id, username, password FROM users WHERE username = ?",
            (username,)
        ).fetchone()

        if user and password_matches(user["password"], password):
            if not user["password"].startswith(("pbkdf2:", "scrypt:", "argon2:")):
                connection.execute(
                    "UPDATE users SET password = ? WHERE id = ?",
                    (generate_password_hash(password), user["id"])
                )
                connection.commit()
            connection.close()
            session["user_id"] = user["id"]
            session["username"] = user["username"]
            return redirect(url_for("index"))

        connection.close()
        flash("Wrong username or password.")
        return render_template("login.html")

    return render_template("login.html")


@app.route("/logout", methods=["POST"])
def logout():
    session.clear()
    return redirect(url_for("index"))


@app.route("/create", methods=["GET", "POST"])
def create():
    if "user_id" not in session:
        return redirect(url_for("login"))

    connection = get_connection()
    categories = connection.execute(
        "SELECT id, name, type FROM categories ORDER BY type, name"
    ).fetchall()

    if request.method == "POST":
        title = request.form.get("title", "").strip()
        content = request.form.get("content", "").strip()
        publication_date = request.form.get("publication_date", "").strip()

        if len(title) < 3 or len(title) > 150:
            flash("Title must be between 3 and 150 characters.")
            connection.close()
            return render_template("create.html", categories=categories)

        if len(content) < 10 or len(content) > 5000:
            flash("Content must be between 10 and 5000 characters.")
            connection.close()
            return render_template("create.html", categories=categories)

        if not valid_publication_date(publication_date):
            flash("Please enter a valid publication date.")
            connection.close()
            return render_template(
                "create.html",
                categories=categories,
                publication_date=publication_date
            )

        try:
            cursor = connection.execute(
                """
                INSERT INTO posts (title, content, user_id, publication_date)
                VALUES (?, ?, ?, ?)
                """,
                (title, content, session["user_id"], publication_date)
            )
            post_id = cursor.lastrowid
            selected_categories = request.form.getlist("categories")

            for category_id in selected_categories:
                if category_id.isdigit():
                    category = connection.execute(
                        "SELECT id FROM categories WHERE id = ?",
                        (int(category_id),)
                    ).fetchone()
                    if category:
                        connection.execute(
                            """
                            INSERT INTO post_categories (post_id, category_id)
                            VALUES (?, ?)
                            """,
                            (post_id, category["id"])
                        )

            connection.commit()
        except sqlite3.Error:
            connection.rollback()
            flash("The publication could not be saved.")
        finally:
            connection.close()

        return redirect(url_for("index"))

    connection.close()
    return render_template(
        "create.html",
        categories=categories
    )


@app.route("/delete/<int:id>", methods=["POST"])
def delete(id):
    if "user_id" not in session:
        return redirect(url_for("login"))

    connection = get_connection()
    post = connection.execute(
        "SELECT id, user_id FROM posts WHERE id = ?",
        (id,)
    ).fetchone()

    if post is None:
        connection.close()
        abort(404)

    if post["user_id"] != session["user_id"]:
        connection.close()
        abort(403)

    try:
        connection.execute("DELETE FROM comments WHERE post_id = ?", (id,))
        connection.execute(
            "DELETE FROM post_categories WHERE post_id = ?",
            (id,)
        )
        connection.execute("DELETE FROM posts WHERE id = ?", (id,))
        connection.commit()
    finally:
        connection.close()

    flash("Publication deleted.")
    return redirect(url_for("index"))


@app.route("/edit/<int:id>", methods=["GET", "POST"])
def edit(id):
    if "user_id" not in session:
        return redirect(url_for("login"))

    connection = get_connection()
    post = connection.execute(
        """
        SELECT id, title, content, user_id, publication_date
        FROM posts
        WHERE id = ?
        """,
        (id,)
    ).fetchone()

    if post is None:
        connection.close()
        abort(404)

    if post["user_id"] != session["user_id"]:
        connection.close()
        abort(403)

    categories = connection.execute(
        "SELECT id, name, type FROM categories ORDER BY type, name"
    ).fetchall()
    selected_rows = connection.execute(
        "SELECT category_id FROM post_categories WHERE post_id = ?",
        (id,)
    ).fetchall()
    selected_category_ids = [row["category_id"] for row in selected_rows]

    if request.method == "POST":
        title = request.form.get("title", "").strip()
        content = request.form.get("content", "").strip()
        publication_date = request.form.get("publication_date", "").strip()

        if len(title) < 3 or len(title) > 150:
            flash("Title must be between 3 and 150 characters.")
            connection.close()
            return render_template(
                "edit.html",
                post=post,
                categories=categories,
                selected_category_ids=selected_category_ids
            )

        if len(content) < 10 or len(content) > 5000:
            flash("Content must be between 10 and 5000 characters.")
            connection.close()
            return render_template(
                "edit.html",
                post=post,
                categories=categories,
                selected_category_ids=selected_category_ids
            )

        if publication_date and not valid_publication_date(publication_date):
            flash("Please enter a valid publication date.")
            connection.close()
            return render_template(
                "edit.html",
                post=post,
                categories=categories,
                selected_category_ids=selected_category_ids
            )

        try:
            connection.execute(
                """
                UPDATE posts
                SET title = ?, content = ?, publication_date = ?
                WHERE id = ?
                """,
                (title, content, publication_date or None, id)
            )
            connection.execute(
                "DELETE FROM post_categories WHERE post_id = ?",
                (id,)
            )
            for category_id in request.form.getlist("categories"):
                if category_id.isdigit():
                    category = connection.execute(
                        "SELECT id FROM categories WHERE id = ?",
                        (int(category_id),)
                    ).fetchone()
                    if category:
                        connection.execute(
                            """
                            INSERT INTO post_categories (post_id, category_id)
                            VALUES (?, ?)
                            """,
                            (id, category["id"])
                        )
            connection.commit()
        except sqlite3.Error:
            connection.rollback()
            flash("The publication could not be saved.")
        finally:
            connection.close()

        return redirect(url_for("index"))

    connection.close()
    return render_template(
        "edit.html",
        post=post,
        categories=categories,
        selected_category_ids=selected_category_ids
    )

@app.route("/user/<int:id>")
def user(id):
    connection = get_connection()
    user = connection.execute(
        "SELECT id, username, registered_at FROM users WHERE id = ?",
        (id,)
    ).fetchone()

    posts = connection.execute(
        """
        SELECT id, title, content, user_id, publication_date
        FROM posts
        WHERE user_id = ?
        ORDER BY publication_date DESC, id DESC
        """,
        (id,)
    ).fetchall()

    if user is None:
        connection.close()
        abort(404)

    comment_count = connection.execute(
        "SELECT COUNT(*) FROM comments WHERE user_id = ?",
        (id,)
    ).fetchone()[0]
    favourite_count = connection.execute(
        "SELECT COUNT(*) FROM favourites WHERE user_id = ?",
        (id,)
    ).fetchone()[0]
    favourites = connection.execute(
        """
        SELECT users.id, users.username
        FROM favourites
        JOIN users ON users.id = favourites.researcher_id
        WHERE favourites.user_id = ?
        ORDER BY users.username
        """,
        (id,)
    ).fetchall()
    is_favourite = False
    if session.get("user_id") and session["user_id"] != id:
        is_favourite = connection.execute(
            """
            SELECT 1 FROM favourites
            WHERE user_id = ? AND researcher_id = ?
            """,
            (session["user_id"], id)
        ).fetchone() is not None

    connection.close()

    return render_template(
        "user.html",
        user=user,
        posts=posts,
        comment_count=comment_count,
        favourite_count=favourite_count,
        favourites=favourites,
        is_favourite=is_favourite
    )


@app.route("/favourite/<int:user_id>", methods=["POST"])
def favourite(user_id):
    if "user_id" not in session:
        return redirect(url_for("login"))

    if user_id == session["user_id"]:
        flash("You cannot add yourself to your favourite researchers.")
        return redirect(url_for("user", id=user_id))

    connection = get_connection()
    researcher = connection.execute(
        "SELECT id FROM users WHERE id = ?",
        (user_id,)
    ).fetchone()
    if researcher is None:
        connection.close()
        abort(404)

    existing = connection.execute(
        """
        SELECT 1 FROM favourites
        WHERE user_id = ? AND researcher_id = ?
        """,
        (session["user_id"], user_id)
    ).fetchone()

    if existing:
        connection.execute(
            "DELETE FROM favourites WHERE user_id = ? AND researcher_id = ?",
            (session["user_id"], user_id)
        )
        flash("Removed from your favourite researchers.")
    else:
        connection.execute(
            """
            INSERT INTO favourites (user_id, researcher_id)
            VALUES (?, ?)
            """,
            (session["user_id"], user_id)
        )
        flash("Added to your favourite researchers.")

    connection.commit()
    connection.close()
    return redirect(url_for("user", id=user_id))



@app.route("/comment/<int:post_id>", methods=["POST"])
def comment(post_id):
    if "user_id" not in session:
        return redirect(url_for("login"))

    content = request.form.get("content", "").strip()
    if len(content) < 2 or len(content) > 500:
        flash("Comment must be between 2 and 500 characters.")
        return redirect(url_for("index"))

    connection = get_connection()
    post = connection.execute(
        "SELECT id FROM posts WHERE id = ?",
        (post_id,)
    ).fetchone()
    if post is None:
        connection.close()
        abort(404)

    connection.execute(
        "INSERT INTO comments (content, user_id, post_id) VALUES (?, ?, ?)",
        (content, session["user_id"], post_id)
    )
    connection.commit()
    connection.close()
    return redirect(url_for("index"))


if __name__ == "__main__":
    app.run(debug=os.environ.get("FLASK_DEBUG") == "1")
