import os

from backend.api.app import create_app, parse_bool_env

app = create_app()

if __name__ == "__main__":
    app.run(
        debug=parse_bool_env("FLASK_DEBUG", False),
        port=int(os.environ.get("PORT", "5050")),
        host=os.environ.get("HOST", "0.0.0.0"),
    )
