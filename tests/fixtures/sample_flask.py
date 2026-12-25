from flask import Flask

app = Flask(__name__)


@app.route("/login", methods=["POST"])
def login():
    """Log in a user."""
    return {"ok": True}


@app.route("/users/<int:user_id>")
def get_user(user_id):
    """Get a user by ID."""
    return {"id": user_id}
